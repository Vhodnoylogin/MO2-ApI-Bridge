#include "plugin_actions.h"
#include "order_documents.h"
#include "request_values.h"
#include "plugin_graph.h"
#include <imoinfo.h>
#include <iplugingame.h>
#include <ipluginlist.h>
#include <game_features/gameplugins.h>
#include <game_features/igamefeatures.h>

namespace bridge::order {
namespace {
using Organizer = MOBase::IOrganizer;
using Future = QFuture<QJsonObject>;
Future done(const QJsonObject& data) { return QtFuture::makeReadyValueFuture(data); }
QJsonObject undo(const QString& route, const QString& field, const QJsonValue& value) {
    return {{"route", route}, {"body", QJsonObject{{field, value}, {"apply", true}}}};
}

struct Proposed {
    QStringList names;
    QJsonObject report;
    Proposed(Organizer& org, const QJsonObject& args, const Catalog& messages, int limit) {
        QSet<QString> keys;
        const auto inputRows = args.value("order").toArray();
        if (inputRows.isEmpty()) input::invalid(messages("err.needOrder"));
        for (const auto& row : inputRows) {
            const auto name = row.toString();
            if (name.trimmed().isEmpty()) input::invalid(messages("err.needOrder"));
            if (keys.contains(name.toLower())) input::invalid(messages("err.orderDuplicates"));
            keys.insert(name.toLower());
            names.append(name);
        }
        const auto plugins = org.pluginList()->pluginNames();
        const QSet<QString> current(plugins.begin(), plugins.end()), desired(names.begin(), names.end());
        const auto absent = current - desired, extra = desired - current;
        auto sample = [limit](const QSet<QString>& list) {
            auto values = list.values();
            std::sort(values.begin(), values.end(), unicodeLess);
            return QJsonArray::fromStringList(values.mid(0, limit));
        };
        report = {{"count", names.size()}, {"applied", false}, {"notListed", sample(absent)}, {"unknown", sample(extra)}};
        if (!absent.isEmpty() || !extra.isEmpty()) {
            report.insert("error", messages("err.orderIncomplete", {{"missing", QString::number(absent.size())}, {"extra", QString::number(extra.size())}}));
            return;
        }
        const auto before = QJsonArray::fromStringList(capture(org).names);
        report.insert("before", before);
        report.insert("undo", undo("/plugins/order", "order", before));
    }
};

struct Cycle {
    Organizer& org;
    Change change;
    std::function<bool()> idle;
    QString root, phase = "prepare";
    bool touched = false;
    QJsonObject result;
    Sample desired;

    Cycle(Organizer& host, const Change& write, std::function<bool()> check, const Proposed& order)
        : org(host), change(write), idle(std::move(check)), root(research::localPath(org.profilePath())), result(order.report) {
        desired.names = order.names;
    }
    void stage(const QString& step) {
        phase = step;
        change.record->stage(step);
    }
    void require(bool ok, const QString& token = "[REDACTED_SECRET]") const {
        if (!ok) throw std::runtime_error(change.messages(token).toStdString());
    }
    void target() const {
        change.requireProfile(org.profileName());
        require(pathKey(org.profilePath()) == pathKey(root), "err.orderTarget");
    }
    void guard() const { target(); require(idle()); }
    void disk() {
        auto files = durable(root, desired, org.managedGame()->primaryPlugins());
        result.insert("filesAfter", files);
        result.insert("persisted", files.value("verified"));
    }
    void observe(bool final, bool diagnostic = false) {
        target();
        const auto after = capture(org, !diagnostic);
        result.insert("after", QJsonArray::fromStringList(after.names));
        result.insert("statesAfter", after.states);
        bool match = after.names == desired.names && after.states == desired.states;
        if (!diagnostic) {
            result.insert("loadOrdersAfter", after.indexes);
            for (int i = 0; i < after.names.size(); ++i)
                match &= after.priorities.value(after.names.at(i)) == i;
        }
        result.insert("memoryApplied", match);
        disk();
        if (diagnostic) return;
        if (final) {
            int index = 0;
            for (const auto& name : after.names) {
                const auto expected = after.states.value(name).toBool() ? index++ : -1;
                match &= after.indexes.value(name) == expected;
            }
        }
        require(match && result.value("persisted") == true);
    }
    QJsonObject error(const std::exception& problem) {
        result.insert("failed", true);
        result.insert("partial", touched);
        result.insert("reconciliationRequired", true);
        result.insert("phase", phase);
        result.insert("error", QString::fromUtf8(problem.what()));
        if (touched && phase != "refresh-wait") {
            try { observe(false, true); }
            catch (const std::exception& e) { result.insert("readbackError", QString::fromUtf8(e.what())); }
        }
        return result;
    }
    void start(const RefreshClock& refresh) {
        guard();
        const auto before = capture(org);
        require(result.value("before") == QJsonArray::fromStringList(before.names), "err.orderTarget");
        desired.states = before.states;
        result.insert("statesBefore", before.states);
        for (const auto& key : {"memoryApplied","persisted","nativeRoundtripVerified","refreshRequested","refreshed"})
            result.insert(key, false);
        result.insert("undoState", undo("/plugins/state", "set", before.states));
        const auto* features = org.gameFeatures();
        const auto writer = features ? features->gameFeature<MOBase::GamePlugins>() : nullptr;
        require(writer && refresh.available(), "err.orderCapability");
        stage("file-preflight");
        const research::LocalFolder anchor(root);
        QList<Document> inputs;
        for (const auto* key : {"loadorder.txt", "plugins.txt"}) {
            const auto path = research::childPath(root, key);
            try {
                inputs.append(Document(path));
                inputs.last().replaceable();
            } catch (const std::exception& e) {
                input::invalid(change.messages("err.orderFileUnavailable", {{"path", path}, {"reason", QString::fromUtf8(e.what())}}));
            }
        }
        stage("snapshot");
        QJsonObject previous;
        for (const auto& file : std::as_const(inputs)) {
            auto facts = fileEvidence(file.path, file.raw);
            facts.insert("recovery", file.recovery(false).value("path"));
            previous.insert(file.path.section('\\', -1), facts);
            result.insert("filesBefore", previous);
        }
        guard();
        stage("set-order");
        touched = true;
        org.pluginList()->setLoadOrder(desired.names);
        auto current = capture(org);
        require(current.names == desired.names && current.states == desired.states);
        result.insert("memoryApplied", true);
        stage("native-write");
        guard();
        for (const auto& file : std::as_const(inputs)) file.replaceable();
        writer->writePluginLists(org.pluginList());
        target();
        stage("disk-readback");
        disk();
        require(result.value("persisted") == true);
        stage("native-readback");
        guard();
        writer->readPluginLists(org.pluginList());
        observe(false);
        result.insert("nativeRoundtripVerified", true);
        stage("refresh");
        guard();
        result.insert("refreshRequested", true);
    }
    QJsonObject complete(const QString& state) {
        try {
            require(state != "timeout", "err.orderRefreshTimeout");
            require(state == "observed");
            stage("refresh-readback");
            result.insert("refreshed", true);
            observe(true);
            result.insert("applied", true);
            return result;
        } catch (const std::exception& problem) { return error(problem); }
    }
};
}

QJsonObject previewOrder(Organizer& org, const QJsonObject& args, const Catalog& messages, int limit) {
    return Proposed(org, args, messages, limit).report;
}

Future applyOrder(Organizer& org, const Change& change, const QJsonObject& settings,
                  const RefreshClock& refresh, QObject* owner, std::function<bool()> idle) {
    if (!input::flag(change.args, "apply", change.messages)) input::invalid("Missing order confirmation");
    Proposed desired(org, change.args, change.messages, settings.value("orderReportLimit").toInt(20));
    if (!desired.report.contains("before")) return done(desired.report);
    const auto timeout = settings.value("timeouts").toObject().value("pluginOrderRefresh").toInt(30);
    auto cycle = std::make_shared<Cycle>(org, change, std::move(idle), desired);
    try {
        cycle->start(refresh);
        auto pending = refresh.begin(org, owner, timeout);
        cycle->stage("refresh-wait");
        return pending.then(owner, [cycle](const QString& state) { return cycle->complete(state); });
    } catch (const std::exception& problem) { return done(cycle->error(problem)); }
}
}
