#include "order_evidence.h"
#include "local_input.h"
#include "plugin_graph.h"
#include "request_values.h"
#include "text.h"
#include <imoinfo.h>
#include <iplugingame.h>
#include <ipluginlist.h>
#include <QDir>
#include <QFileInfo>
#include <QTextStream>
#include <algorithm>

namespace bridge::order {
QString pathKey(const QString& path) {
    const auto actual = QFileInfo(path).canonicalFilePath();
    return QDir::toNativeSeparators(actual.isEmpty() ? QDir::cleanPath(path) : actual).toLower();
}

QJsonObject Sample::memory(bool withIndexes) const {
    QJsonObject row{{"order", QJsonArray::fromStringList(names)}, {"priorities", priorities}, {"states", states}};
    if (withIndexes) row.insert("loadOrders", indexes);
    return row;
}

Sample capture(MOBase::IOrganizer& org, bool withIndexes) {
    Sample result;
    auto& plugins = *org.pluginList();
    result.names = plugins.pluginNames();
    QHash<QString, int> ranks;
    for (const auto& name : std::as_const(result.names)) {
        const auto pos = plugins.priority(name);
        ranks.insert(name, pos);
        result.priorities.insert(name, pos);
        result.states.insert(name, plugins.state(name).testFlag(MOBase::IPluginList::STATE_ACTIVE));
        if (withIndexes) result.indexes.insert(name, plugins.loadOrder(name));
    }
    std::stable_sort(result.names.begin(), result.names.end(), [&](const auto& a, const auto& b) {
        return ranks.value(a) < ranks.value(b);
    });
    return result;
}

QJsonObject fileEvidence(const QString& path, QByteArrayView bytes) {
    return {{"path", path}, {"sha256", research::sha256(bytes)}, {"bytes", bytes.size()}};
}

QStringList orderLines(const QByteArray& raw, bool system) {
    QString text;
    if (system) {
        QTextStream stream(raw);
        stream.setEncoding(QStringConverter::System);
        text = stream.readAll();
    } else {
        const auto decoded = research::utf8(raw);
        if (!decoded) input::invalid("Invalid UTF-8 in loadorder.txt");
        text = *decoded;
    }
    QStringList lines;
    for (const auto& line : text.replace('\r', '\n').split('\n', Qt::SkipEmptyParts)) {
        const auto name = line.trimmed();
        if (!name.isEmpty() && !name.startsWith('#')) lines.append(name);
    }
    return lines;
}

QJsonObject check(const QStringList& order, const QJsonObject& states, const QStringList& primary,
                  const QStringList& diskOrder, const QStringList& plugins) {
    QHash<QString, QString> names;
    QSet<QString> masters, optional, enabled, listedSet;
    QStringList observed, listed, projected;
    for (const auto& master : primary) masters.insert(master.toLower());
    for (const auto& name : order) {
        const auto key = name.toLower();
        if (names.contains(key)) input::invalid("Ambiguous plugin name");
        names.insert(key, name);
        if (masters.contains(key)) continue;
        optional.insert(name);
        if (states.value(name).toBool()) enabled.insert(name);
    }
    const auto readName = [&](const QString& line) {
        const auto name = names.value(line.toLower());
        if (name.isEmpty()) input::invalid(input::repr(line.toLower()));
        return name;
    };
    for (const auto& line : diskOrder) observed.append(readName(line));
    bool starred = false, statesMatch = true, allActive = true;
    for (const auto& line : plugins) {
        qsizetype skip = 0;
        while (skip < line.size() && line.at(skip) == '*') ++skip;
        const bool active = skip > 0;
        const auto name = readName(line.mid(skip));
        starred |= active;
        statesMatch &= states.value(name) == active;
        allActive &= states.value(name).toBool();
        listedSet.insert(name);
        listed.append(name);
    }
    for (const auto& name : order) if (listedSet.contains(name)) projected.append(name);
    bool members = listedSet.contains(optional);
    QString format = "starred";
    if (!starred && enabled.isEmpty() && members) {
        format = "starred-inactive";
        statesMatch = true;
    } else if (!starred) {
        format = "plain";
        members = (listedSet & optional) == enabled;
        statesMatch = allActive;
    }
    const bool verified = observed == order && listed.size() == listedSet.size() &&
                          listed == projected && members && statesMatch;
    return {{"verified", verified}, {"order", QJsonArray::fromStringList(observed)},
            {"plugins", QJsonArray::fromStringList(listed)}, {"format", format}, {"statesVerified", statesMatch}};
}

QJsonObject durable(const QString& root, const Sample& sample, const QStringList& primary) {
    QJsonObject files;
    QJsonObject out{{"verified", false}};
    try {
        const auto folder = research::localPath(root);
        const auto read = [&](const QString& file, bool system) {
            const auto path = research::childPath(folder, file);
            const auto data = research::readRequired(path);
            files.insert(file, fileEvidence(path, data));
            return orderLines(data, system);
        };
        const auto names = read("loadorder.txt", false);
        const auto plugins = read("plugins.txt", true);
        out = check(sample.names, sample.states, primary, names, plugins);
    } catch (const std::exception& e) { out.insert("error", QString::fromUtf8(e.what())); }
    out.insert("files", files);
    return out;
}

QJsonObject preservation(MOBase::IOrganizer& org) {
    const auto sample = capture(org);
    const auto disk = sample.names.isEmpty() ? QJsonObject{{"verified", true}, {"files", QJsonObject{}}}
        : durable(org.profilePath(), sample, org.managedGame()->primaryPlugins());
    return {{"order", QJsonArray::fromStringList(sample.names)}, {"states", sample.states},
            {"persisted", disk.value("verified")}, {"files", disk.value("files")}};
}

QJsonObject differences(const QJsonObject& before, const QJsonObject& after) {
    const auto a = before.value("states").toObject(), b = after.value("states").toObject();
    auto names = a.keys();
    for (const auto& name : b.keys()) if (!a.contains(name)) names.append(name);
    std::sort(names.begin(), names.end(), unicodeLess);
    QJsonArray changes;
    for (const auto& name : names) {
        if (a.value(name) == b.value(name)) continue;
        changes.append(QJsonObject{{"plugin", name}, {"before", a.contains(name) ? a.value(name) : QJsonValue::Null},
            {"after", b.contains(name) ? b.value(name) : QJsonValue::Null}});
    }
    return {{"changes", changes}, {"orderChanged", before.value("order") != after.value("order")},
            {"filesBefore", before.value("files")}, {"filesAfter", after.value("files")},
            {"persistedBefore", before.value("persisted")}, {"persistedAfter", after.value("persisted")}};
}
}
