#pragma once
#include "binary.h"
#include <QHash>
#include <QList>
#include <QSet>
#include <QStringList>
#include <array>

namespace research::compat {
using Form = std::pair<QString, quint32>;
using Model = std::pair<QString, QString>;
using Object = std::pair<Form, qint16>;

inline QString hex(quint32 n, int digits = 8) {
    return QString::number(n, 16).toUpper().rightJustified(digits, '0');
}
inline QString form(const Form& id) { return id.first + ':' + hex(id.second, 6); }
inline bool empty(const Form& id) { return id.first.isEmpty() && id.second == 0; }

// Python reports sample rows in source order. Never sample from a randomized
// hash iteration or sort input that represents plugin load order.
template<class Key, class Value>
struct Ordered {
    QList<Key> keys;
    QHash<Key, Value> data;
    Value& operator[](const Key& key) {
        if (!data.contains(key)) keys.append(key);
        return data[key];
    }
    const Value* get(const Key& key) const {
        const auto it = data.constFind(key);
        return it == data.cend() ? nullptr : &it.value();
    }
    const Value& at(const Key& key) const {
        const auto item = get(key);
        if (!item) fail("missing indexed key");
        return *item;
    }
    qsizetype size() const { return keys.size(); }
    bool contains(const Key& key) const { return data.contains(key); }
};

struct Property {
    QString name;
    quint8 kind = 0;
    QList<Object> references;
    QList<QByteArray> values;
    bool operator==(const Property&) const = default;
};
struct Binding {
    QString scope, name;
    QList<Property> properties;
    QString function;
};
struct Npc {
    std::array<Form, 3> refs;
    std::optional<bool> traits;
};
struct Entry {
    QString kind;
    bool deleted = false, parsed = true;
    QSet<QString> attachments;
    QList<Form> links;
    QList<Binding> bindings;
    std::optional<Npc> npc;
    QString editor;
    QList<Model> models;
    QStringList modelPaths() const;
};
struct Plugin {
    QString name, key;
    double version = 0;
    QStringList masters;
    bool light = false;
    QList<quint32> badIds;
    Ordered<Form, Entry> entries;
    Ordered<QString, QList<quint32>> gaps;
    QHash<quint32, quint32> own;
    QHash<Form, quint32> overrides;
    Ordered<std::pair<QString, QString>, QList<quint32>> partial;

    Form resolve(quint32 raw) const;
    Plugin(Bytes blob, const QString& filename, bool content);
};

QString parseVmad(Bytes bytes, const Plugin& plugin, Entry& entry);
constexpr quint32 tag(const char (&s)[5]) {
    return quint32(s[0]) | (quint32(s[1]) << 8) | (quint32(s[2]) << 16) | (quint32(s[3]) << 24);
}
}
