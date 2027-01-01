#include "update_policy.h"
#include <QDateTime>
#include <QTimeZone>
#include <QMap>
#include <QRegularExpression>
#include <algorithm>

namespace bridge::updates {
namespace {
using Rx = QRegularExpression;
constexpr qint64 Day = 86400;
using Words = QSet<QString>;

QString role(const QString& name) {
    static const Rx version(R"(\bv?\d+[\d._-]*[a-z]?\b)",Rx::UseUnicodePropertiesOption);
    static const Rx size(R"(^\d+k$)",Rx::UseUnicodePropertiesOption);
    static const Rx punctuation("[^a-z0-9Ѐ-ӿ ]+");
    static const Rx noise(R"(\b(main|file|files|version|ver|final|the|of|and|for)\b)",Rx::UseUnicodePropertiesOption);
    auto value = name.toLower();
    auto it = version.globalMatch(value);
    while (it.hasNext()) {
        const auto match = it.next();
        if (!size.match(match.captured()).hasMatch())
            value.replace(match.capturedStart(),match.capturedLength(),QString(match.capturedLength(),' '));
    }
    auto tokens = value.replace(punctuation," ").replace(noise," ").split(' ',Qt::SkipEmptyParts);
    tokens.removeDuplicates();
    tokens.sort();
    return tokens.join(' ');
}
Words words(const QString& name) {
    const auto all = name.split(' ',Qt::SkipEmptyParts);
    return Words(all.begin(),all.end());
}

bool siblings(const Words& a, const Words& b) {
    static const Words variants = words("gog epic steam gamepass ms cbbe unp unpb uunp bhunp 3ba 3bbb himbo sos tng sam");
    static const Words editions = words("se sse ae vr le oldrim special anniversary edition");
    const auto different = (a-b) | (b-a);
    return different.intersects(variants) && (different-variants-editions).isEmpty();
}

struct File {
    QJsonObject data;
    QString name, version, category, group;
    qint64 time;
    bool held;
    File(const QJsonObject& item, const Downloads& got)
        : data(item), name(item.value("name").toString()), version(item.value("version").toString()),
          category(item.value("category").toString()), group(role(name)), time(item.value("time").toInteger()),
          held(got.ids.contains(item.value("fileId").toInteger()) || got.names.contains(item.value("fileName").toString())) {
        data.insert("date",stamp(time));
    }
    bool main() const { return category == "main" || category == "update"; }
    bool live() const { return main() || category == "optional" || category == "miscellaneous"; }
};
using Group = QList<const File*>;
QJsonArray brief(const Group& rows, int limit) {
    QJsonArray out;
    for (auto* row : rows) {
        if (out.size() >= limit) break;
        out.append(row->data);
    }
    return out;
}
}

QString stamp(qint64 seconds) {
    return seconds > 0 && seconds <= 253402300799LL ?
        QDateTime::fromSecsSinceEpoch(seconds,QTimeZone::UTC).date().toString(Qt::ISODate) : QString{};
}
qint64 uploadTime(const QString& name) {
    static const Rx epoch(R"(-(\d{10})\.[0-9a-z]+$)",Rx::CaseInsensitiveOption);
    static const Rx iso(R"(\b(20\d\d-\d\d-\d\dT\d\d-\d\dZ)\b)",Rx::UseUnicodePropertiesOption);
    const auto suffix = epoch.match(name);
    if (suffix.hasMatch()) return suffix.captured(1).toLongLong();
    const auto match = iso.match(name);
    if (!match.hasMatch()) return 0;
    QString text = match.captured(1);
    text[13] = ':';
    const auto date = QDateTime::fromString(text,Qt::ISODate);
    return date.isValid() ? date.toSecsSinceEpoch() : 0;
}

QJsonObject decide(const QJsonArray& files, const Downloads& downloaded, qint64 installed, int limit, qint64 disk) {
    QList<File> parsed;
    parsed.reserve(files.size());
    for (const auto& item : files) parsed.emplaceBack(item.toObject(),downloaded);
    // Compute each role once. Keep original order when two uploads have the same timestamp.
    QMap<QString,const File*> held;
    QHash<QString,Group> replacements;
    QHash<QString,qint64> versions;
    Group main;
    qint64 newestHeld = 0;
    for (const auto& item : std::as_const(parsed)) {
        if (item.main()) main.append(&item);
        if (item.held) {
            newestHeld = std::max(newestHeld,item.time);
            auto& previous = held[item.group];
            if (!previous || previous->time < item.time) previous = &item;
            auto& latest = versions[item.version];
            latest = std::max(latest,item.time);
        } else if (item.live()) replacements[item.group].append(&item);
    }
    const auto recent = [](auto* a, auto* b) { return a->time > b->time; };
    std::stable_sort(main.begin(),main.end(),recent);
    const auto newest = main.isEmpty() ? 0 : main.first()->time;
    QJsonArray items, extra;
    auto result = [&](const QString& verdict, const QString& why, qint64 mine=0) {
        QJsonObject args;
        if (mine) args = {{"mine",stamp(mine)},{"theirs",stamp(newest)}};
        return QJsonObject{{"items",items},{"extra",extra},{"newest",main.isEmpty() ? QJsonValue::Null : QJsonValue(main.first()->data)},
                           {"verdict",verdict},{"why","upd."+why},{"whyArgs",args}};
    };
    if (held.isEmpty()) {
        extra = brief(main,4);
        if (disk && newest-disk > Day) return result("REUPLOADED","replaced",disk);
        return result("CANNOT-MATCH","unmarked");
    }

    bool update = false, retired = false, allOld = true;
    QSet<QPair<QString,qint64>> listed;
    QList<Words> heldWords;
    for (auto it = held.cbegin(); it != held.cend(); ++it) {
        const auto* mine = it.value();
        heldWords.append(words(it.key()));
        auto group = replacements.value(it.key());
        group.removeIf([mine](const File* candidate) {
            if (candidate->time <= mine->time) return true;
            return !candidate->version.isEmpty() && candidate->version == mine->version &&
                candidate->time-mine->time < Day;
        });
        std::stable_sort(group.begin(),group.end(),recent);
        QString state = "UP-TO-DATE";
        if (!group.isEmpty()) {
            state = "UPDATE-AVAILABLE";
            update = true;
        } else if (mine->category == "old") {
            state = "CANNOT-MATCH";
            retired = true;
            group = main;
        }
        allOld &= mine->category == "old";
        const auto newer = brief(group,limit);
        for (const auto& candidate : newer) {
            auto row = candidate.toObject();
            listed.insert({row.value("name").toString(),row.value("time").toInteger()});
        }
        items.append(QJsonObject{{"role",it.key()},{"mine",mine->data},{"state",state},{"newer",newer}});
    }
    bool hotfix = false, haveTop = false;
    Group top;
    for (const auto* file : std::as_const(main)) {
        if (file->time == newest) {
            top.append(file);
            haveTop |= file->held;
        }
        if (file->held || file->time <= newestHeld || listed.contains({file->name,file->time})) continue;
        if (!file->version.isEmpty() && versions.contains(file->version) && file->time-versions.value(file->version) < Day)
            continue;
        const auto tokens = words(file->group);
        if (std::any_of(heldWords.cbegin(),heldWords.cend(),[&](const auto& held) { return siblings(held,tokens); })) continue;
        extra.append(file->data);
        hotfix |= file->category == "update";
    }
    if (update) return result("UPDATE-AVAILABLE","newer");
    if (haveTop) {
        items = {};
        if (installed && newest-installed > Day) {
            extra = brief(top,INT_MAX);
            return result("DOWNLOADED-NOT-INSTALLED","downloadedNotInstalled",installed);
        }
        if (!hotfix) extra = {};
    }
    if (hotfix) return result("UPDATE-AVAILABLE","hotfix");
    if (!haveTop && retired) {
        if (allOld && newest-newestHeld > Day) return result("UPDATE-AVAILABLE","renamed");
        return result("CANNOT-MATCH","retired");
    }
    if (!extra.isEmpty()) return result("CANNOT-MATCH","otherRole");
    return result("UP-TO-DATE","current");
}
}
