#include "mod_actions.h"
#include "mod_observation.h"
#include "order_evidence.h"
#include "organizer_lists.h"
#include "local_input.h"
#include "plugin_graph.h"
#include "request_values.h"
#include "text.h"
#include <imodinterface.h>
#include <imodlist.h>
#include <imoinfo.h>
#include <QDir>
#include <QSet>

namespace bridge::mods {
namespace {
using input::invalid;
using MOBase::IModList;
const QJsonValue none(QJsonValue::Null);
QJsonValue nullable(const QJsonValue& value) { return value.isUndefined() ? none : value; }

struct Toggle {
    QStringList names;
    bool enabled, batch;
    QJsonObject expected;

    Toggle(const QJsonObject& args, const Catalog& messages, int limit)
        : batch(args.contains("mods")), expected(args.value("expectedStates").toObject()) {
        const auto list = batch ? args.value("mods").toArray() : QJsonArray{args.value("mod")};
        if (list.isEmpty() || (batch && list.size() > limit) || !args.contains("active") || args.value("active").isNull())
            invalid(messages("err.needMod"));
        QSet<QString> keys;
        for (const auto& row : list) {
            const auto name = row.toString();
            if (name.trimmed().isEmpty()) invalid(messages("err.needMod"));
            names.append(name);
            keys.insert(research::folded(name));
        }
        if (keys.size() != list.size() || (batch && args.contains("mod")))
            invalid("Use mod or a list of distinct mods");
        if (args.contains("expectedStates") &&
            (expected.size() != names.size() || std::any_of(names.cbegin(), names.cend(),
                [&](const QString& name) { return !expected.value(name).isBool(); })))
            invalid("Expected a boolean state for each target mod");
        enabled = input::flag(args, "active", messages);
    }
};

QJsonObject savedStates(const QString& root, const QSet<QString>& names) {
    QJsonObject result;
    try {
        const auto data = research::readRequired(research::childPath(research::localPath(root), "modlist.txt"));
        const auto text = research::utf8(data);
        if (!text) return {};
        for (const auto& row : QString(*text).replace('\r', '\n').split('\n', Qt::SkipEmptyParts)) {
            if (!row.startsWith('+') && !row.startsWith('-')) continue;
            const auto name = row.mid(1);
            if (names.contains(name)) result.insert(name, result.contains(name) ? none : QJsonValue(row.startsWith('+')));
        }
    } catch (const std::exception&) { return {}; }
    return result;
}

bool same(MOBase::IOrganizer& org, const Change& change, const QString& root) {
    try { return org.profileName() == change.profile && order::pathKey(org.profilePath()) == root; }
    catch (...) { return false; }
}

QJsonValue active(IModList& mods, const QString& name) {
    try {
        const auto state = mods.state(name);
        if (state.testFlag(IModList::STATE_EXISTS) && !state.testFlag(IModList::STATE_ESSENTIAL))
            return state.testFlag(IModList::STATE_ACTIVE);
    } catch (...) {}
    return none;
}

QJsonObject plugins(MOBase::IOrganizer& org) {
    try { return order::preservation(org); }
    catch (...) { return {}; }
}

QJsonObject toggle(MOBase::IOrganizer& org, const Change& change, int limit) {
    const auto& messages = change.messages;
    const Toggle request(change.args, messages, limit);
    const bool want = request.enabled;
    const auto root = order::pathKey(org.profilePath());
    auto& ml = *org.modList();
    QJsonObject before;
    QHash<QString, QString> canonical;
    QStringList pending;
    for (const auto& name : request.names) {
        const auto* mod = inventory::requireMod(org, name, messages, request.batch);
        canonical.insert(name, mod->name());
        const auto state = ml.state(name);
        if (!state.testFlag(IModList::STATE_EXISTS)) invalid(messages("err.noSuchMod", {{"mod", name}}));
        if (state.testFlag(IModList::STATE_ESSENTIAL)) {
            return {{"applied", false}, {"mod", name}, {"requestedActive", want}, {"active", none},
                {"was", none}, {"changed", false}, {"nativeAccepted", none}, {"persisted", none},
                {"persistedActive", none}, {"profileStillCurrent", true}, {"profile", change.profile},
                {"undo", none}, {"reason", "modNotToggleable"}, {"error", messages("err.modNotToggleable", {{"mod", name}})}};
        }
        const bool enabled = state.testFlag(IModList::STATE_ACTIVE);
        before.insert(name, enabled);
        if (want != enabled) pending.append(name);
    }
    if (!request.expected.isEmpty() && request.expected != before)
        return {{"applied", false}, {"reason", "modStateChanged"}, {"before", before}, {"profile", change.profile}};
    QJsonValue accepted = none, count = none;
    QJsonObject oldPlugins, newPlugins;
    QString failure;
    if (!pending.isEmpty()) {
        if (request.batch) oldPlugins = plugins(org);
        change.check();
        if (!same(org, change, root)) invalid("Profile changed before toggle");
        try {
            if (request.batch) {
                count = ml.setActive(pending, want);
                accepted = count.toInt() == pending.size();
            } else accepted = ml.setActive(pending.first(), want);
        } catch (const std::exception& e) { failure = QString::fromUtf8(e.what()); }
        catch (...) { failure = "Native activation failed"; }
    }
    bool current = same(org, change, root);
    auto states = before;
    if (current && !pending.isEmpty()) {
        for (const auto& name : request.names) states.insert(name, active(ml, name));
        if (!oldPlugins.isEmpty()) newPlugins = plugins(org);
        current = same(org, change, root);
    }
    const auto values = canonical.values();
    const auto saved = current ? savedStates(root, QSet<QString>(values.begin(), values.end())) : QJsonObject{};
    QJsonArray rows;
    QStringList changed;
    bool observed = true, applied = pending.isEmpty() || accepted == true, savedMoved = false;
    for (const auto& name : request.names) {
        const auto was = before.value(name), now = current ? states.value(name) : none;
        const auto state = nullable(saved.value(canonical.value(name)));
        if (!now.isNull() && was != now) changed.append(name);
        observed &= !now.isNull();
        applied &= now == want;
        savedMoved |= state != was;
        rows.append(QJsonObject{{"mod", name}, {"active", now}, {"was", was},
            {"changed", now.isNull() ? none : QJsonValue(was != now)},
            {"persisted", state.isNull() ? none : QJsonValue(state == want)}, {"persistedActive", state}});
    }
    QJsonValue undo = none;
    if (!changed.isEmpty() || (!request.batch && applied)) {
        QJsonObject inverse;
        if (request.batch) {
            QJsonObject expected;
            for (const auto& name : std::as_const(changed)) expected.insert(name, want);
            inverse = {{"mods", QJsonArray::fromStringList(changed)}, {"active", !want}, {"expectedStates", expected}};
        } else inverse = {{"mod", request.names.first()}, {"active", before.value(request.names.first())}};
        if (!changed.isEmpty()) {
            inverse.insert("expectedProfile", change.profile);
            inverse.insert("expectedInstance", change.instance);
        }
        undo = QJsonObject{{"route", "/toggle"}, {"body", inverse}};
    }
    QJsonObject result{{"applied", applied}, {"requestedActive", want}, {"nativeAccepted", accepted},
        {"profileStillCurrent", current}, {"profile", change.profile}, {"undo", undo}};
    if (request.batch) {
        result.insert("mods", rows);
        result.insert("nativeCount", count);
        result.insert("atomic", false);
        result.insert("changed", QJsonArray::fromStringList(changed));
        result.insert("pluginEffects", current && !newPlugins.isEmpty()
            ? QJsonValue(order::differences(oldPlugins, newPlugins)) : none);
    } else {
        const auto row = rows.first().toObject();
        for (auto it = row.begin(); it != row.end(); ++it) result.insert(it.key(), it.value());
    }
    if (!applied) {
        result.insert("failed", true);
        result.insert("reason", accepted == false ? "nativeToggleRefused" :
                      (accepted == true && observed ? "nativeToggleMismatch" : "nativeToggleUnconfirmed"));
        result.insert("partial", observed ? QJsonValue(!changed.isEmpty()) : none);
        result.insert("error", messages("err.modActivationUnconfirmed", {{"mod", request.names.join(", ")}}));
        result.insert("reconciliationRequired", !changed.isEmpty() || !observed || savedMoved);
        if (!failure.isEmpty()) result.insert("nativeError", failure);
    }
    return result;
}

QJsonObject priority(MOBase::IOrganizer& org, const Change& change) {
    const auto& args = change.args;
    const auto name = args.value("mod").toString();
    const auto value = args.value("priority");
    if (name.isEmpty() || value.isNull() || value.isUndefined()) invalid(change.messages("err.needMod"));
    if (!value.isString()) change.requireInteger("priority");
    bool valid;
    const int requested = value.toVariant().toString().toInt(&valid);
    if (!valid) invalid("Expected an integer priority");
    inventory::requireMod(org, name, change.messages, false);
    auto& ml = *org.modList();
    const int was = ml.priority(name);
    if (args.contains("expectedOrder") && args.value("expectedOrder") != QJsonArray::fromStringList(ml.allModsByProfilePriority()))
        invalid("Mod order changed");
    if (auto blocked = change.danger(); !blocked.isEmpty()) {
        blocked.insert("mod", name);
        blocked.insert("from", was);
        blocked.insert("to", requested);
        return blocked;
    }
    const auto root = order::pathKey(org.profilePath());
    change.requireProfile(org.profileName());
    const bool ok = was == requested || ml.setPriority(name, requested);
    if (same(org, change, root) && ml.priority(name) != was) org.refresh(true);
    const bool current = same(org, change, root);
    const auto now = current ? QJsonValue(ml.priority(name)) : none;
    const bool applied = ok && current && now == requested;
    QJsonObject result{{"applied", applied}, {"mod", name}, {"from", was}, {"to", now}, {"requestedPriority", requested}};
    if (!applied) {
        result.insert("reason", current ? "priorityMismatch" : "profileChanged");
        result.insert("reconciliationRequired", !current || now != was);
    }
    if (current && now != was) result.insert("undo", QJsonObject{{"route", "/mods/priority"},
        {"body", QJsonObject{{"mod", name}, {"priority", was}, {"expectedProfile", change.profile},
            {"expectedInstance", change.instance}, {"expectedOrder", QJsonArray::fromStringList(ml.allModsByProfilePriority())}}}});
    return result;
}

QJsonObject rename(MOBase::IOrganizer& org, const Change& change) {
    const auto name = change.args.value("mod").toString();
    const auto next = change.args.value("newName").toString();
    if (name.isEmpty() || next.isEmpty()) invalid(change.messages("err.needMod"));
    folderName(next, change.messages);
    auto* original = inventory::requireMod(org, name, change.messages, false);
    const auto path = original->absolutePath();
    auto result = change.danger();
    const bool blocked = !result.isEmpty();
    result.insert("mod", name);
    result.insert("newName", next);
    result.insert("fromPath", path);
    result.insert("nexusId", original->nexusId());
    if (blocked) return result;
    auto& ml = *org.modList();
    change.requireProfile(org.profileName());
    const auto accepted = ml.renameMod(original, next) != nullptr;
    org.refresh(true);
    const auto* now = ml.getMod(next);
    const bool applied = accepted && now && now->name() == next;
    result.insert("applied", applied);
    result.insert("toPath", now ? now->absolutePath() : "");
    result.insert("undo", applied ? QJsonValue(QJsonObject{{"route", "/mods/rename"},
                  {"body", QJsonObject{{"mod", next}, {"newName", name}}}}) : none);
    return result;
}

QFuture<QJsonObject> refresh(MOBase::IOrganizer& org, const Change& change, const QJsonObject& config,
                             RefreshClock& clock, QObject* owner) {
    const auto path = order::pathKey(org.profilePath());
    QJsonObject result{{"profile", change.profile}, {"profilePath", path}, {"refreshRequested", false},
                       {"refreshed", false}, {"applied", false}};
    if (!clock.available() || !clock.idle(org)) {
        result.insert("reason", clock.available() ? "refreshInProgress" : "refreshUnavailable");
        result.insert("refreshCompletion", clock.available() ? "in-progress" : "unavailable");
        return QtFuture::makeReadyValueFuture(result);
    }
    change.requireProfile(org.profileName());
    result.insert("refreshRequested", true);
    const auto timeout = config.value("timeouts").toObject().value("pluginOrderRefresh").toInt(30);
    return clock.begin(org, owner, timeout).then(owner, [change, path, &org, result](QString status) mutable {
        if (status == "observed" && !same(org, change, path)) status = "profile-changed";
        result.insert("refreshCompletion", status);
        if (status == "observed") {
            result.insert("applied", true);
            result.insert("refreshed", true);
        } else {
            result.insert("failed", true);
            result.insert("reconciliationRequired", true);
        }
        return result;
    });
}
}

QString folderName(const QString& name, const Catalog& messages) {
    if (name.trimmed().isEmpty()) invalid(messages("err.needName"));
    if (name != name.trimmed() || !research::validPart(name)) invalid(messages("err.badName", {{"name", name}}));
    return name;
}

QFuture<QJsonObject> apply(MOBase::IOrganizer& org, const Change& change, const QJsonObject& config,
                           RefreshClock& clock, QObject* owner) {
    if (change.op == "refresh") return refresh(org, change, config, clock, owner);
    if (change.op == "priority") return QtFuture::makeReadyValueFuture(priority(org, change));
    if (change.op == "rename") return QtFuture::makeReadyValueFuture(rename(org, change));
    if (change.op == "toggle") return QtFuture::makeReadyValueFuture(toggle(org, change, config.value("listLimit").toInt(200)));
    invalid("Unknown mod action");
}

QJsonObject preview(MOBase::IOrganizer& org, const QJsonObject& args, const Catalog& messages,
                    const QJsonValue& busy, int limit) {
    if ((args.contains("action") && args.value("action") != "toggle") || args.contains("withArchive"))
        invalid("Expected toggle");
    const Toggle request(args, messages, limit);
    QJsonObject initial;
    QJsonArray essential, changed;
    QSet<QString> disabled;
    for (const auto& name : request.names) {
        inventory::requireMod(org, name, messages);
        const auto state = org.modList()->state(name);
        if (state.testFlag(IModList::STATE_ESSENTIAL)) essential.append(name);
        const bool active = state.testFlag(IModList::STATE_ACTIVE);
        initial.insert(name, active);
        if (active != request.enabled) {
            changed.append(name);
            if (active) disabled.insert(name);
        }
    }
    QJsonObject result{{"profile", org.profileName()}, {"before", initial}, {"applied", false},
        {"requestedActive", request.enabled}, {"changedTargets", changed}, {"essential", essential},
        {"blocked", refusal(busy, "op.toggle", messages)}, {"activationUncertain", request.enabled && !changed.isEmpty()}};
    if (!request.expected.isEmpty() && initial != request.expected) result.insert("reason", "modStateChanged");
    QHash<QString, QJsonObject> files;
    const auto origins = [&](const QString& path) {
        if (!files.contains(path)) files.insert(path, inventory::origins(org, path));
        return files.value(path);
    };
    if (!disabled.isEmpty()) {
        const auto rows = inventory::plugins(org, {"active", "masters", "origin"});
        QJsonArray providers;
        for (const auto& item : rows) {
            const auto row = item.toObject();
            if (disabled.contains(row.value("origin").toString())) providers.append(origins(row.value("plugin").toString()));
        }
        result.insert("impact", affectedPlugins(rows, disabled, providers));
    }
    if (args.contains("paths")) {
        QJsonArray selected;
        for (const auto& item : args.value("paths").toArray()) {
            auto row = origins(item.toString().replace('\\', '/'));
            QJsonValue remaining = none;
            if (row.value("origins").isArray() && !request.enabled) {
                QJsonArray filtered;
                for (const auto& name : row.value("origins").toArray()) if (!disabled.contains(name.toString())) filtered.append(name);
                remaining = filtered;
            }
            row.insert("remainingOrigins", remaining);
            selected.append(row);
        }
        result.insert("count", selected.size());
        result.insert("files", selected);
    }
    return result;
}
}
