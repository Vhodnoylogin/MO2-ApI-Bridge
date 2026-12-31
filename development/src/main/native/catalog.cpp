#include "catalog.h"
#include <QDir>
#include <QFile>
#include <QJsonDocument>
#include <QJsonObject>
#include <QRegularExpression>

namespace bridge {
Catalog::Catalog(const QString& localeDirectory, const QString& language) {
    const auto chosen = language.section('_', 0, 0).section('-', 0, 0).toLower();
    QStringList codes{"en"};
    if (chosen != "en" && QRegularExpression("^[a-z]{2,3}$").match(chosen).hasMatch())
        codes.append(chosen);
    for (const auto& code : std::as_const(codes)) {
        const QDir folder(QDir(localeDirectory).filePath(code));
        for (const auto& file : folder.entryInfoList({"*.json"}, QDir::Files | QDir::NoSymLinks, QDir::Name)) {
            QFile stream(file.absoluteFilePath());
            if (!stream.open(QIODevice::ReadOnly) || stream.size() > (1 << 20)) continue;
            const auto entries = QJsonDocument::fromJson(stream.read(1 << 20)).object();
            for (auto i = entries.begin(); i != entries.end(); ++i)
                if (!i.key().startsWith('#') && i.value().isString()) texts.insert(i.key(), i.value().toString());
        }
    }
}

QString Catalog::operator()(const QString& key, const QMap<QString, QString>& args) const {
    const auto text = texts.value(key, key);
    if (args.isEmpty()) return text;
    static const QRegularExpression slot(R"(%\((\w+)\)(?:[sdr]|\.0f)|%%)");
    QString output;
    qsizetype offset = 0;
    for (const auto& match : slot.globalMatch(text)) {
        const auto name = match.captured(1);
        if (!name.isEmpty() && !args.contains(name)) return text;
        output += QStringView(text).sliced(offset, match.capturedStart() - offset);
        output += name.isEmpty() ? "%" : args.value(name);
        offset = match.capturedEnd();
    }
    return output + text.mid(offset);
}
}
