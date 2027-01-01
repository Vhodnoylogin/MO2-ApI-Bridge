#include "forms.h"
#include <QRegularExpression>
#include <QStringDecoder>
#include <map>
#include <set>

namespace research::compat {
namespace {
QStringList diagnostics(Bytes bytes) {
    static const QRegularExpression expr(
        R"(^\[critical\]\s+([a-zA-Z0-9 ._()+-]{1,191}\.es[pml]) is not (?:installed or )?enabled\b)",
        QRegularExpression::CaseInsensitiveOption);
    QSet<QString> plugins;
    for (qsizetype i = bytes.indexOf('['); i >= 0; i = bytes.indexOf('[', i + 1)) {
        const auto tail = bytes.sliced(i);
        if (tail.size() < 11 || tail.first(10).compare("[critical]", Qt::CaseInsensitive)) continue;
        qsizetype start = 10;
        while (start < tail.size() && (tail.at(start) == ' ' || (tail.at(start) >= 9 && tail.at(start) <= 13))) ++start;
        const auto hit = expr.match(QString::fromLatin1(tail.first(qMin(tail.size(), start + 230))));
        if (hit.hasMatch()) plugins.insert(folded(hit.captured(1).trimmed()));
    }
    return sorted(plugins);
}

struct Assignment {
    int line;
    QString name, id;
};
QList<Assignment> distributions(Bytes bytes) {
    static const QRegularExpression formId(
        R"(((?:0x)?[0-9a-f]+)\s*~\s*([^|,~;/\\]+?\.es[plm])(?=\s*[,|+\-]|$))",
        QRegularExpression::CaseInsensitiveOption | QRegularExpression::UseUnicodePropertiesOption);
    const bool wide = bytes.startsWith("\xff\xfe") || bytes.startsWith("\xfe\xff");
    QStringDecoder decoder(wide ? QStringDecoder::Utf16 : QStringDecoder::Utf8, QStringDecoder::Flag::Stateless);
    const QString input = decoder.decode(bytes);
    if (decoder.hasError()) fail("invalid distribution encoding");
    const auto lines = input.split(QRegularExpression("\\r\\n|[\\r\\n]"));
    QList<Assignment> result;
    int number = 0;
    for (const auto& raw : lines) {
        ++number;
        const auto line = raw.section(';', 0, 0).trimmed();
        const auto equal = line.indexOf('=');
        if (line.isEmpty() || line.at(0) == '#' || equal < 0) continue;
        const auto target = line.mid(equal + 1).section('|', 0, 0);
        auto matches = formId.globalMatch(target);
        while (matches.hasNext()) {
            const auto m = matches.next();
            const auto prefix = target.left(m.capturedStart()).trimmed();
            if (prefix.endsWith('-') || prefix.endsWith('!')) continue;
            auto id = m.captured(1).toUpper();
            if (id.startsWith("0X")) id = id.mid(2);
            qsizetype i = 0;
            while (i + 1 < id.size() && id.at(i) == '0') ++i;
            result.append({number, folded(m.captured(2).trimmed()), id.mid(i)});
        }
    }
    return result;
}

struct Target {
    int line;
    QString id;
    bool operator<(const Target& other) const {
        if (line != other.line) return line < other.line;
        if (id.size() != other.id.size()) return id.size() < other.id.size();
        return id < other.id;
    }
};
}

void distributionIssues(const Forms& forms, Assets& assets, QJsonObject& observed) {
    const auto& active = forms.order.active;
    auto& out = assets.findings;
    for (const auto& path : std::as_const(assets.dlls)) {
        const auto& winner = assets.winner(path);
        if (const auto plugins = assets.read("diagnostics", winner, diagnostics))
            for (const auto& plugin : *plugins)
                if (!active.contains(plugin))
                    out.add("risk", "disabled_dll_companion", path, {{"plugin", plugin}, {"provider", assets.source(winner)}});
    }
    QMap<std::pair<QString, QString>, QMap<QString, std::set<Target>>> groups;
    qsizetype count = 0;
    for (const auto& path : std::as_const(assets.distributions)) {
        const auto& row = assets.winner(path);
        if (row.file->size > 8 << 20) { out.add("gap", "oversized_distribution", path); continue; }
        ++count;
        const auto entries = assets.read("distribution", row, distributions);
        if (!entries) continue;
        for (const auto& [line, name, id] : *entries) {
            const auto plugin = forms.order.plugins.get(name);
            QString rule;
            if (!active.contains(name)) rule = "distribution_inactive";
            else if (plugin && (*plugin)->light && id.size() > 3) rule = "distribution_light_range";
            else {
                const auto status = id.size() > 8 ? QString(plugin ? "missing" : "unresolved") :
                                    forms.status({name, id.toUInt(nullptr, 16)});
                if (status != "missing" && status != "deleted") continue;
                rule = "distribution_missing_target";
            }
            groups[{rule, name}][path].insert({line, id});
        }
    }
    for (auto group = groups.cbegin(); group != groups.cend(); ++group) {
        const auto& [rule, name] = group.key();
        qsizetype total = 0;
        QJsonArray examples;
        for (auto i = group->cbegin(); i != group->cend(); ++i) {
            total += i->size();
            int n = 0;
            for (const auto& [line, id] : i.value()) {
                if (++n > 3 || examples.size() >= 5) break;
                examples.append(QJsonObject{{"path", i.key()}, {"line", line}, {"form", id}});
            }
        }
        out.add(rule == "distribution_inactive" ? "review" : "risk", rule, name,
                {{"plugin", name}, {"count", total}, {"files", strings(group->keys())}, {"examples", examples}});
    }
    observed.insert("spid", count);
}
}
