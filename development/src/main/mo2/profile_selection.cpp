#include "profile_selection.h"
#include "environment_input.h"
#include "mod_observation.h"
#include "saved_document.h"
#include "text.h"
#include <QJsonArray>

namespace bridge::environment {
namespace {
using namespace research;

QSet<QString> names(const QJsonValue& input, bool plugins, int limit = 256) {
    const auto array = input.toArray();
    require(!array.isEmpty() && array.size() <= limit, "Empty or oversized name list");
    QSet<QString> result, seen;
    for (const auto& item : array) {
        const auto value = item.toString();
        const auto id = folded(value);
        require(validOrderName(value, plugins) && validPart(value) && !seen.contains(id),
                "Invalid or duplicate selection name");
        seen.insert(id);
        result.insert(value);
    }
    return result;
}

bool pluginName(const QString& value) {
    if (!validOrderName(value, true) || !validPart(value)) return false;
    for (const auto c : value.toUcs4())
        if (!QChar::isPrint(c) || (c != ' ' && QChar::isSpace(c))) return false;
    return true;
}

template<class Visit>
void rows(const QString& file, const QByteArray& bytes, Visit visit) {
    const auto text = utf8(bytes);
    require(text.has_value(), "Expected UTF-8 profile order");
    visitOrder(file, *text, [&](OrderLine row) {
        require(row.valid && (row.ending.isEmpty() || row.ending == u"\n" ||
                row.ending == u"\r" || row.ending == u"\r\n"), "Ambiguous source row in " + file);
        visit(row);
    });
}
}

Selection Selection::parse(const QJsonValue& policy) {
    const auto object = policy.toObject();
    const auto reason = object.value("reason").toString();
    require(object.size() == 3 && !reason.trimmed().isEmpty() && reason.toUcs4().size() <= 4096 &&
            !reason.contains(QChar::Null), "Expected an explicit copied-profile selection and reason");
    return {names(object.value("enabledMods"), false), names(object.value("enabledPlugins"), true)};
}

void Activation::readPlugins(const QJsonArray& rows) {
    QMap<int, QString> ordered;
    QSet<QString> identities;
    for (const auto& item : rows) {
        const auto row = item.toArray();
        const auto name = row.at(0).toString();
        const auto id = research::folded(name);
        require(!name.isEmpty() && !identities.contains(id), "Ambiguous plugin identity");
        identities.insert(id);
        registeredPlugins.insert(name);
        const auto index = row.at(3).toInt(-2);
        require(row.size() == 4 && row.at(1).isBool() && row.at(2).toInt(-2) >= -1 && index >= -1,
                "Invalid plugin roster row");
        if (!row.at(1).toBool()) continue;
        require(index >= 0 && !ordered.contains(index), "Ambiguous active plugin order");
        ordered.insert(index, name);
    }
    plugins = ordered.values();
    pluginOrderSha256 = inventory::orderDigest(rows);
}

Requirements Requirements::parse(const QJsonObject& body) {
    Requirements result;
    if (body.contains("requiredMods")) {
        names(body.value("requiredMods"), false, 4096);
        result.request.insert("requiredMods", body.value("requiredMods"));
    }
    if (!body.contains("pluginOrder")) return result;
    const auto policy = body.value("pluginOrder").toObject();
    for (const auto& field : policy.keys())
        require(field == "active" || field == "inactive" || field == "lastActive", "Unknown plugin order requirement");
    const auto active = policy.value("active").toArray();
    const auto inactive = policy.value("inactive").toArray();
    require(!active.isEmpty() && active.size() <= 256 && inactive.size() <= 256 &&
            (!policy.contains("inactive") || policy.value("inactive").isArray()), "Invalid plugin order assertion");
    QSet<QString> seen;
    for (const auto& group : {active, inactive}) {
        for (const auto& item : group) {
            const auto name = item.toString();
            const auto id = research::folded(name);
            require(pluginName(name) && !seen.contains(id), "Invalid or repeated required plugin");
            seen.insert(id);
        }
    }
    if (policy.contains("lastActive")) {
        const auto last = policy.value("lastActive").toString();
        require(pluginName(last) && research::folded(last) == research::folded(active.last().toString()),
                "lastActive must be the last requested active plugin");
    }
    result.request.insert("pluginOrder", policy);
    return result;
}

void Requirements::check(const Activation& state, const QJsonObject& order) const {
    if (request.isEmpty()) return;
    require(order.value("modOrderSha256").toString().size() == 64 &&
            order.value("pluginOrderSha256").toString().size() == 64, "Live order evidence unavailable");
    if (request.contains("requiredMods")) {
        const QSet<QString> mods(state.mods.begin(), state.mods.end());
        for (const auto& name : request.value("requiredMods").toArray())
            require(mods.contains(name.toString()), "Required mod is missing or disabled: " + name.toString());
    }
    if (!needsPlugins()) return;
    require(state.registeredPlugins.size() <= 4096 && !state.registeredPlugins.isEmpty() &&
            order.value("pluginOrderSha256") == state.pluginOrderSha256, "Plugin roster unavailable or changed");
    QSet<QString> registered;
    for (const auto& name : state.registeredPlugins) {
        require(pluginName(name), "Invalid plugin name in live roster");
        registered.insert(research::folded(name));
    }
    QHash<QString, qsizetype> positions;
    for (const auto& name : state.plugins) positions.insert(research::folded(name), positions.size());
    const auto policy = request.value("pluginOrder").toObject();
    qsizetype previous = -1;
    for (const auto& name : policy.value("active").toArray()) {
        const auto index = positions.value(research::folded(name.toString()), -1);
        require(index >= 0, "Required active plugin missing or disabled: " + name.toString());
        require(index > previous, "Required plugins are out of load order: " + name.toString());
        previous = index;
    }
    if (policy.contains("lastActive"))
        require(previous == positions.size() - 1, "Last required plugin is not last in active load order");
    for (const auto& name : policy.value("inactive").toArray()) {
        const auto id = research::folded(name.toString());
        require(registered.contains(id) && !positions.contains(id), "Expected registered inactive plugin: " + name.toString());
    }
}

void Requirements::describe(QJsonObject& evidence, const QJsonObject& order) const {
    if (request.isEmpty()) return;
    auto receipt = request;
    receipt.insert("verified", true);
    for (const auto* key : {"modOrderSha256", "pluginOrderSha256"}) receipt.insert(key, order.value(key));
    evidence.insert("requirements", receipt);
}

Reduction Reduction::apply(QMap<QString,QByteArray>& documents, const Selection& selection,
                           const QJsonObject& hashes, const QStringList& primaryPlugins) {
    Reduction result;
    result.sourceHashes = hashes;
    result.primary = primaryPlugins;
    auto& mandatory = result.primaryNames;
    for (const auto& name : primaryPlugins) {
        const auto key = research::folded(name);
        require(research::validOrderName(name, true) && !mandatory.contains(key), "Invalid primary plugin list");
        mandatory.insert(key, name);
    }
    QMap<QString,QString> listed;
    QSet<QString> starred;
    for (const auto* leaf : {"modlist.txt", "plugins.txt", "loadorder.txt"}) {
        const QString file = leaf;
        const auto source = documents.value(file);
        require(hashes.value(file) == research::sha256(source), "Source order pin mismatch");
        QByteArray output;
        output.reserve(source.size());
        if (source.startsWith("\xef\xbb\xbf")) output += "\xef\xbb\xbf";
        rows(file, source, [&](research::OrderLine row) {
            const auto name = row.name.toString();
            const auto key = research::folded(name);
            if (!name.isEmpty() && file == "modlist.txt" && row.marker != u"*" && !key.endsWith("_separator")) {
                if (selection.mods.contains(name)) {
                    require(row.marker == u"+", "Requested mod is not enabled in the source");
                    result.mods.append(name);
                } else {
                    output += '-' + row.name.toUtf8() + row.ending.toUtf8();
                    return;
                }
            } else if (!name.isEmpty() && file == "plugins.txt") {
                listed.insert(key, name);
                if (row.marker == u"*") starred.insert(name);
                if (!selection.plugins.contains(name)) return;
            } else if (!name.isEmpty() && file == "loadorder.txt") {
                if (mandatory.contains(key)) result.required.append(name);
                if (!selection.plugins.contains(name)) return;
                require(starred.contains(name) || (!listed.contains(key) && mandatory.contains(key)),
                        "Requested plugin is disabled or absent in the source");
                result.plugins.append(name);
            }
            output += row.text.toUtf8() + row.ending.toUtf8();
        });
        result.projectedHashes.insert(file, research::sha256(output));
        documents[file] = std::move(output);
    }
    require(result.mods.size() == selection.mods.size() && result.plugins.size() == selection.plugins.size(),
            "Requested mods or plugins are absent from the source order");
    return result;
}

void Reduction::confirm(const Activation& active, const QStringList& primaryPlugins) {
    require(primary == primaryPlugins && active.mods == mods, "Primary plugins or managed mod activation changed");
    if (observed) {
        require(*observed == active, "Selected profile activation or load order changed");
        return;
    }
    QStringList selected, additional;
    for (const auto& name : active.plugins) {
        require(active.registeredPlugins.contains(name), "Unregistered active plugin");
        if (plugins.contains(name)) selected.append(name);
        else {
            // Skyrim SE reports e.g. "update.esm" through primaryPlugins()
            // and "Update.esm" in the live load order. Keep the adapter's
            // spelling in the receipt and the exact live list for rechecks.
            const auto canonical = primaryNames.value(research::folded(name));
            require(!canonical.isEmpty() && canonical.compare(name, Qt::CaseInsensitive) == 0,
                    "Unexpected active plugin: " + name);
            additional.append(canonical);
        }
    }
    require(selected == plugins, "Requested plugin is inactive or reordered");
    for (const auto& name : required)
        require(active.plugins.contains(name, Qt::CaseInsensitive), "Primary plugin lost during profile selection: " + name);
    extra = additional;
    observed = active;
}

void Reduction::checkRewrite(const QString& file, const QByteArray& raw) const {
    // MO2 can insert primary and inactive registered rows. Never use those
    // rows as proof of activation. Compare with the independent live sample.
    require(observed && (file == "plugins.txt" || file == "loadorder.txt"), "Unverified profile rewrite");
    QStringList selected;
    rows(file, raw, [&](research::OrderLine row) {
        if (row.name.isEmpty()) return;
        const auto name = row.name.toString();
        require(observed->registeredPlugins.contains(name), "Unregistered plugin added to test profile");
        const bool on = observed->plugins.contains(name);
        if (file == "plugins.txt")
            require((row.marker == u"*") == on, "Plugin marker disagrees with the organizer");
        if (on && !extra.contains(name, Qt::CaseInsensitive)) selected.append(name);
    });
    auto expected = plugins;
    if (file == "plugins.txt") {
        for (const auto& name : plugins)
            if (primary.contains(name, Qt::CaseInsensitive) && !selected.contains(name)) expected.removeAll(name);
    }
    require(selected == expected, "Rewritten order lost or moved a selected plugin");
}

void Reduction::describe(QJsonObject& receipt) const {
    if (!observed) return;
    receipt.insert("activationVerified", true);
    receipt.insert("additionalPrimaryPlugins", QJsonArray::fromStringList(extra));
    receipt.insert("copiedProfileMods", QJsonObject{{"sourceHashes", sourceHashes},
        {"projectedHashes", projectedHashes}, {"enabledMods", QJsonArray::fromStringList(mods)},
        {"enabledPlugins", QJsonArray::fromStringList(plugins)}});
}
}
