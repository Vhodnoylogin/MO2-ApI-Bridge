#pragma once
#include "plugin_order.h"
#include "pex.h"

namespace research::compat {
struct Version {
    const Plugin* plugin = nullptr;
    const Entry* entry = nullptr;
};
struct Hierarchy {
    QHash<QString, QString> properties;
    QSet<QString> functions;
    QString limit;
};
class Scripts {
    Assets& assets;
    QHash<QString, const Interface*> loaded;
    QHash<QString, Hierarchy> parents;
public:
    explicit Scripts(Assets& a) : assets(a) {}
    const Interface* load(const QString& name);
    Hierarchy hierarchy(const QString& name);
    qsizetype classesRead() const;
};
struct Forms {
    const LoadOrder& order;
    QHash<Form, quint32> overrides;
    Ordered<Form, Version> winners;
    Ordered<Form, QList<Version>> chains;
    Ordered<std::pair<Form, QString>, Version> lost;
    explicit Forms(const LoadOrder&);
    QString status(const Form&) const;
};
struct Content {
    QSet<QString> scripts;
    QJsonObject kinds;
    QHash<QString, QJsonObject> modelRefs;
    Content(const Forms&, Assets&);
};
QJsonObject bindings(const Forms&, Assets&, Scripts&);
void history(const Forms&, Findings&);
void distributionIssues(const Forms&, Assets&, QJsonObject& observed);
QJsonObject scriptInterfaces(Assets&, Scripts&, const QJsonObject& packages, bool vr);
}
