#include "update_policy.h"
#include <QCoreApplication>
#include <QFile>
#include <QJsonDocument>

int main(int argc, char* argv[]) {
    QCoreApplication app(argc,argv);
    QFile in, out;
    if (!in.open(stdin,QIODevice::ReadOnly) || !out.open(stdout,QIODevice::WriteOnly)) return 2;
    for (;;) {
        const auto line = in.readLine();
        if (line.isEmpty()) break;
        const auto data = QJsonDocument::fromJson(line);
        if (!data.isObject()) return 3;
        const auto row = data.object();
        bridge::updates::Downloads got;
        for (const auto& id : row.value("ids").toArray()) got.ids.insert(id.toInteger());
        for (const auto& name : row.value("names").toArray()) got.names.insert(name.toString());
        auto result = bridge::updates::decide(row.value("files").toArray(),got,row.value("installed").toInteger(),
            row.value("limit").toInt(3),row.value("disk").toInteger());
        result.insert("arc",bridge::updates::uploadTime(row.value("archive").toString()));
        out.write(QJsonDocument(result).toJson(QJsonDocument::Compact)+'\n');
    }
    return 0;
}
