#include "profile_selection.h"
#include "environment_input.h"
#include "saved_document.h"
#include "text.h"
#include <QJsonArray>

namespace bridge::environment {
namespace {
using namespace research;

QSet<QString> names(const QJsonValue& input, bool plugins) {
    const auto array = input.toArray();
    require(!array.isEmpty() && array.size() <= 256, "Expected 1 to 256 names per selection");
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
