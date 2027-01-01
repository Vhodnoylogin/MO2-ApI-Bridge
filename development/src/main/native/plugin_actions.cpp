#include "plugin_actions.h"
#include "order_documents.h"
#include "organizer_lists.h"
#include "plugin_markers.h"
#include "plugin_transitions.h"
#include "request_values.h"
#include "text.h"
#include <imoinfo.h>
#include <ipluginlist.h>
#include <QDir>

namespace bridge::order {
namespace {
using List = MOBase::IPluginList;
using research::folded;
const QJsonValue nil = QJsonValue::Null;
QString profileRoot(MOBase::IOrganizer& org) { return research::localPath(org.profilePath()); }
bool sameTarget(MOBase::IOrganizer& org, const Change& change, const QString& target) {
    try {
        change.requireProfile(org.profileName());
        return pathKey(profileRoot(org)) == target;
    } catch (...) { return false; }
}

struct Observed {
    QJsonObject states, peers, inverse, expected;
    QJsonArray mismatches;
    Active active;
    bool complete = false, same = false, matches = false;
    QJsonValue conflicts = nil, changed = nil;
};

Observed sample(MOBase::IOrganizer& org, const Change& change, const QString& target,
                const Dependencies& graph, const Projection& plan) {
    Observed result;
    QJsonObject current;
    auto& list = *org.pluginList();
    if (sameTarget(org, change, target)) {
        try {
            const auto names = list.pluginNames();
            result.complete = names.size() == graph.names.size();
            for (const auto& name : names) {
                if (!graph.states.contains(name) || current.contains(name)) result.complete = false;
                try { current.insert(name, inventory::active(list, name)); }
                catch (...) { result.complete = false; }
            }
            result.same = sameTarget(org, change, target);
        } catch (...) { result.complete = false; }
    }
    if (!result.same) { current = {}; result.complete = false; }
    for (const auto& name : plan.before.keys()) {
        const auto after = current.contains(name) ? current.value(name) : nil;
        result.states.insert(name, QJsonObject{{"before", plan.before.value(name)}, {"after", after}});
        if (!after.isBool()) { result.complete = false; continue; }
        if (after != plan.wanted.value(name)) result.mismatches.append(name);
        if (after != plan.before.value(name)) {
            result.inverse.insert(name, plan.before.value(name));
            result.expected.insert(name, after);
        }
    }
    for (auto it = current.begin(); it != current.end(); ++it) {
        const auto name = it.key();
        if (plan.wanted.contains(name) || graph.states.value(name) == it.value()) continue;
        result.peers.insert(name, QJsonObject{{"before", graph.states.value(name)}, {"after", it.value()}});
    }
    if (!result.inverse.isEmpty() || !result.peers.isEmpty()) result.changed = true;
    else if (result.complete) result.changed = false;
    if (result.complete) {
        result.active = graph.active(current);
        result.conflicts = graph.conflicts(plan.memory, result.active);
        result.matches = result.mismatches.isEmpty() && result.peers.isEmpty() &&
                         result.conflicts.toArray().isEmpty() && result.active == project(plan.memory, plan.wanted);
    }
    return result;
}

struct Steps {
    QString failed, stopped;
    bool unknown = false;
    bool ok() const { return !unknown && failed.isEmpty() && stopped.isEmpty(); }
};

Steps enact(MOBase::IOrganizer& org, const Change& change, const QString& target, const Dependencies& graph,
            const Projection& plan) {
    Steps result;
    auto& list = *org.pluginList();
    const auto steps = plan.result.value("changes").toArray();
    for (const auto& row : steps) {
        const auto step = row.toObject();
        const auto name = step.value("plugin").toString();
        const auto key = folded(name);
        const bool enabling = step.value("to").toBool();
        if (!sameTarget(org, change, target)) { result.unknown = true; break; }
        try {
            const auto links = enabling ? graph.required.value(key) : graph.users.value(key);
            bool allowed = true;
            for (const auto& item : links) {
                const auto other = graph.names.value(enabling ? folded(item) : item);
                if (other.isEmpty() || inventory::active(list, other) != enabling) { allowed = false; break; }
            }
            if (!allowed) {
                if (result.stopped.isEmpty()) result.stopped = name;
                continue;
            }
            if (!sameTarget(org, change, target)) { result.unknown = true; break; }
            try { list.setState(name, enabling ? List::STATE_ACTIVE : List::STATE_INACTIVE); }
            catch (...) { result.failed = name; break; }
            if (inventory::active(list, name) != enabling && result.stopped.isEmpty()) result.stopped = name;
        } catch (...) {
            if (result.stopped.isEmpty()) result.stopped = name;
            result.unknown = true;
        }
    }
    return result;
}

void inverse(QJsonObject& result, const Change& change, const QString& root, const Dependencies& graph,
             const Projection& plan, const Document& disk, const Observed& actual, const QJsonValue& post,
             const QByteArray& desired, bool forward) {
    result.insert("undo", nil);
    if (actual.inverse.isEmpty() && actual.peers.isEmpty() && actual.complete) {
        if (post.isString() && post != disk.sha) result.insert("undoUnavailable", "nativeSavedPreimageMismatch");
        return;
    }
    const auto image = forward ? desired : disk.raw;
    const auto saved = forward ? project(plan.disk, plan.wanted) : plan.disk;
    const auto restored = Markers(image).update(keyed(actual.inverse));
    if (!actual.complete) result.insert("undoUnavailable", "nativeStateUnconfirmed");
    else if (!actual.same || !actual.peers.isEmpty() || post != research::sha256(image) ||
             project(actual.active, actual.inverse) != plan.memory || project(saved, actual.inverse) != plan.disk ||
             !restored.missing.isEmpty() || restored.bytes != disk.raw)
        result.insert("undoUnavailable", "exactPreimageUnconfirmed");
    else if (!graph.conflicts(actual.active, plan.memory).isEmpty() || !graph.conflicts(saved, plan.disk).isEmpty())
        result.insert("undoUnavailable", "pluginDependencyConflict");
    else result.insert("undo", QJsonObject{{"route", "/plugins/state"}, {"body", QJsonObject{
        {"set", actual.inverse}, {"apply", true}, {"expectedStates", actual.expected},
        {"expectedProfilePath", root}, {"expectedResultSha256", disk.sha}, {"expectedPluginsSha256", post},
        {"expectedProfile", change.profile}, {"expectedInstance", change.instance}}}});
}

QJsonObject commit(MOBase::IOrganizer& org, const Change& change, const QString& folder,
                   const Dependencies& graph, const Projection& plan, const Document& disk, const Edit& edit) {
    auto result = plan.result;
    const auto& args = change.args;
    const auto root = pathKey(folder);
    const auto hash = research::sha256(edit.bytes);
    auto refuse = [&](const QString& reason) { result.insert("reason", reason); return result; };
    if ((args.contains("expectedProfilePath") && args.value("expectedProfilePath") != root) ||
        !sameTarget(org, change, root)) return refuse("staleProfile");
    if (args.contains("expectedResultSha256") && args.value("expectedResultSha256") != hash)
        return refuse("inverseUnrepresentable");
    QJsonObject recovery;
    if (!plan.result.value("changes").toArray().isEmpty() || disk.raw != edit.bytes) {
        change.record->stage("pluginsBackup");
        try {
            disk.replaceable();
            recovery = disk.recovery(true);
            result.insert("recovery", recovery);
        } catch (const std::exception& e) {
            result.insert("error", QString::fromUtf8(e.what()));
            result.insert("failed", true);
            result.insert("partial", false);
            return refuse("pluginFileUnconfirmed");
        }
    }
    if (!disk.current()) return refuse("stalePluginFile");
    change.record->stage("pluginsNative");
    const auto steps = enact(org, change, root, graph, plan);
    result.insert("profile", change.profile);
    result.insert("profilePath", folder);
    auto actual = sample(org, change, root, graph, plan);
    const bool forward = steps.ok() && actual.matches;
    if (forward) {
        change.record->stage("pluginsFile");
        const auto file = disk.publish(edit.bytes, edit.changed, recovery);
        result.insert("file", file);
        if (file.value("written") != true) {
            result.insert("reason", file.value("reason").toString("persistence"));
            result.insert("error", change.messages("err.pluginPersistence"));
        }
        actual = sample(org, change, root, graph, plan);
    } else {
        result.insert("nativeStates", actual.states);
        result.insert("nativeSetFailed", steps.failed.isEmpty() ? nil : steps.failed);
        result.insert("nativeMismatches", actual.mismatches);
        result.insert("profileStillCurrent", actual.same);
        if (!steps.stopped.isEmpty()) result.insert("nativeStoppedAt", steps.stopped);
    }
    QJsonValue post = nil;
    try { if (sameTarget(org, change, root)) post = Document(disk.path).sha; } catch (...) {}
    const bool persisted = forward && post == hash;
    const bool success = persisted && actual.matches && !result.contains("reason");
    result.insert("applied", success);
    result.insert("persisted", persisted);
    if (!success) {
        const bool unknown = !actual.complete || steps.unknown || !steps.failed.isEmpty();
        result.insert("failed", true);
        result.insert("partial", post.isNull() && actual.changed != true ? nil :
                      (post != disk.sha ? QJsonValue(true) : actual.changed));
        result.insert("memoryApplied", actual.changed);
        result.insert("reconciliationRequired", actual.changed != false || post != disk.sha || !actual.complete);
        if (!actual.peers.isEmpty()) result.insert("nativePeerChanges", actual.peers);
        if (actual.conflicts.isNull() || !actual.conflicts.toArray().isEmpty()) {
            result.insert("dependencySource", "memory");
            result.insert("dependencyConflicts", actual.conflicts);
        }
        if (!result.contains("reason")) {
            result.insert("reason", !actual.same ? "staleProfile" : unknown ? "nativeStateUnconfirmed" :
                !forward || !actual.matches ? "nativeStateMismatch" : post.isNull() ? "pluginFileUnconfirmed" : "stalePluginFile");
            result.insert("error", change.messages(unknown ? "err.pluginStateUnconfirmed" :
                !actual.peers.isEmpty() ? "err.pluginPeerChanged" : forward ? "err.pluginFinalState" : "err.pluginNativeState"));
        }
        if (!forward && post != disk.sha)
            result.insert("file", QJsonObject{{"path", disk.path}, {"written", false},
                           {"sha256Before", disk.sha}, {"sha256After", post}});
    }
    inverse(result, change, root, graph, plan, disk, actual, post, edit.bytes, forward);
    return result;
}
}

QJsonObject activation(MOBase::IOrganizer& org, const QJsonObject& args, const Catalog& messages, const Change* change) {
    const bool apply = input::flag(args, "apply", messages);
    const bool cascade = input::flag(args, "cascade", messages);
    if (apply != bool(change)) input::invalid("Plugin mutation authority required");
    const auto profile = org.profileName();
    const auto folder = profileRoot(org);
    research::LocalFolder anchor(folder);
    const Dependencies graph(inventory::plugins(org, {"active", "masters"}));
    std::optional<Document> disk;
    std::optional<Markers> markers;
    QJsonValue saved = QJsonValue::Undefined;
    if (apply || cascade) {
        try {
            disk.emplace(research::childPath(folder, "plugins.txt"));
            markers.emplace(disk->raw);
            saved = markers->activation(graph.states.keys());
        } catch (const std::exception&) { saved = QJsonValue::Undefined; }
    }
    const Projection plan(graph, args, messages, saved, disk ? disk->sha : QString{}, profile, folder);
    if (!plan.approved || !change || !markers || !disk) {
        auto result = plan.result;
        if (!cascade && result.value("reason") == "pluginFileMissingEntries") {
            result.insert("failed", true);
            result.insert("partial", false);
            result.insert("memoryApplied", false);
            result.insert("reconciliationRequired", false);
            result.insert("persisted", false);
            result.insert("undo", nil);
            result.insert("error", messages("err.pluginFileMissingEntries"));
        }
        return result;
    }
    return commit(org, *change, folder, graph, plan, *disk, markers->update(keyed(plan.wanted)));
}
}
