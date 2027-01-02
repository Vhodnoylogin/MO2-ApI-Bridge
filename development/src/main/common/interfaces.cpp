#include "forms.h"
#include <map>

namespace research::compat {
namespace {
struct Metadata {
    QString version;
    bool literal;
};
Metadata metadata(Bytes data) {
    static const auto key = QByteArray::fromHex("bd04effe00000100");
    Metadata info{{}, data.contains(Bytes("GetActivePlugins\0", 17))};
    const auto at = data.indexOf(key);
    if (at >= 0 && at + 52 <= data.size() && data.indexOf(key, at + 1) < 0) {
        Cursor bytes(data.sliced(at + 8), "incomplete version");
        const auto minor = bytes.u16(), major = bytes.u16(), revision = bytes.u16(), patch = bytes.u16();
        info.version = QString("%1.%2.%3.%4").arg(major).arg(minor).arg(patch).arg(revision);
    }
    return info;
}

QJsonObject versions(Assets& assets, Scripts& scripts, const QJsonObject& packages, bool vr) {
    QJsonObject result;
    for (const QString filename : {"po3_papyrusextender.dll", "skee64.dll", "skeevr.dll"}) {
        QJsonArray rows;
        for (auto file : assets.files.chains.value("skse/plugins/" + filename)) {
            const auto info = assets.read("library_metadata", file, metadata);
            if (!info) continue;
            QJsonObject row{{"source", assets.source(file)}, {"fixedFileVersion", nullable(info->version)}};
            if (filename.startsWith("po3_")) row.insert("literalGetActivePlugins", info->literal);
            rows.append(row);
        }
        if (!rows.isEmpty()) result.insert(filename, rows);
    }
    if (vr && result.contains("skee64.dll"))
        assets.findings.add("review", "parallel_edition_library", "skee64.dll",
                            {{"se", result.value("skee64.dll")}, {"vr", result.value("skeevr.dll").toArray()}});
    const auto ext = result.value("po3_papyrusextender.dll").toArray();
    if (!ext.isEmpty()) {
        const auto info = scripts.load("po3_sksefunctions");
        const QString path = "scripts/po3_sksefunctions.pex";
        const auto file = assets.files.first(path);
        const auto source = file ? assets.source(*file) : QString();
        const auto version = packages.value(source).toObject().value("version").toString();
        const auto function = info ? QJsonValue(info->functions.contains("getactiveplugins")) : QJsonValue();
        const auto top = ext.first().toObject();
        const auto native = top.value("fixedFileVersion").toString();
        if ((top.value("literalGetActivePlugins").toBool() && function.isBool() && !function.toBool()) ||
            (!version.isEmpty() && !native.isEmpty() && version.section('.', 0, 2) != native.section('.', 0, 2)))
            assets.findings.add("risk", "native_script_version", path,
                {{"scriptSource", nullable(source)}, {"providerPackageVersion", nullable(version)},
                 {"native", ext}, {"declaredGetActivePlugins", function}});
        result.insert(path, QJsonObject{{"source", nullable(source)}, {"providerPackageVersion", nullable(version)},
                                      {"declaredGetActivePlugins", function}});
    }
    return result;
}
}

QJsonObject scriptInterfaces(Assets& assets, Scripts& scripts, const QJsonObject& packages, bool vr) {
    QJsonObject result{{"versions", versions(assets, scripts, packages, vr)}};
    using Key = std::tuple<QString, QString, QString>;
    std::map<Key, QList<std::pair<QString, QString>>> classes;
    QHash<QString, QStringList> providers;
    for (const auto& key : std::as_const(assets.dlls)) providers[assets.source(assets.winner(key))].append(key);
    auto paths = assets.scripts;
    std::sort(paths.begin(), paths.end());
    for (const auto& path : std::as_const(paths)) {
        const auto [source, archive] = assets.modSource(path);
        if (source.isNull()) continue;
        if (archive.isNull() && providers.contains(source)) {
            for (const auto& lower : assets.files.chains.value(path).mid(1)) {
                const auto& name = assets.source(lower);
                if (name != source) classes[{"native_script_overlay", source, name}].append({path, ""});
            }
        }
        const auto info = scripts.load(path.mid(8, path.size() - 12));
        if (!info) { increment(result, "unparsed"); continue; }
        increment(result, "checked");
        if (!info->parent.isEmpty() && !assets.contains("scripts/" + info->parent + ".pex"))
            classes[{"pex_parent_unresolved", source, info->parent}].append({path, "extends"});
        for (const auto& [target, method] : info->calls) {
            increment(result, "staticCallTargets");
            if (!assets.contains("scripts/" + target + ".pex"))
                classes[{"pex_call_unresolved", source, target}].append({path, method});
            else if (target != info->name) {
                const auto other = scripts.load(target);
                if (other && !other->functions.contains(method)) {
                    const auto tree = scripts.hierarchy(target);
                    if (tree.limit.isEmpty() && !tree.functions.contains(method))
                        classes[{"pex_method_unresolved", source, target}].append({path, method});
                }
            }
        }
    }
    for (auto& [key, pairs] : classes) {
        const auto& [rule, source, target] = key;
        std::sort(pairs.begin(), pairs.end());
        QStringList affected;
        QJsonArray examples;
        for (const auto& [file, method] : std::as_const(pairs)) {
            if (affected.isEmpty() || affected.last() != file) affected.append(file);
            if (examples.size() < 8) examples.append(QJsonObject{{"file", file}, {"method", method}});
        }
        assets.findings.add("review", rule, source, {{"target", target}, {"dlls", strings(providers.value(source))},
            {"count", pairs.size()}, {"paths", strings(affected)}, {"examples", examples}});
    }
    return result;
}
}
