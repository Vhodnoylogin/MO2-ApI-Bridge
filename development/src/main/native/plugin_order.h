#pragma once
#include "assets.h"

namespace research::compat {
using Plugins = Ordered<QString, const Plugin*>;
using Active = Ordered<QString, QJsonObject>;

struct LoadOrder {
    bool vr;
    Active active;
    QSet<QString> base, unknown;
    Plugins plugins;
    qsizetype disabled = 0, shadowed = 0, selected = 0, edges = 0;
    LoadOrder(Assets&, const QJsonObject& record, bool vr);
private:
    void order(const QJsonObject&, Findings&);
    void inspect(Assets&);
    void dependencies(Findings&);
};
}
