#pragma once
#include <QAbstractProxyModel>
#include <QMainWindow>
#include <QTreeView>

namespace bridge {
// Source row numbers are meaningful only for the MO2 version, list type and
// column layout that were checked against the actual organizer implementation.
inline QAbstractItemModel* nativeList(QMainWindow* window, const QString& version, const QString& widget,
                                       const QByteArray& type, int columns, int depth, bool needEnabled = false) {
    if (!window || (version != "2.5.2" && version != "2.5.2.0") ||
        qstrcmp(window->metaObject()->className(), "MainWindow")) return nullptr;
    const auto views = window->findChildren<QTreeView*>(widget);
    if (views.size() != 1 || views.first()->metaObject()->className() != type + "View" ||
        (needEnabled && !views.first()->isEnabled())) return nullptr;
    auto* model = views.first()->model();
    for (int i = 0; i < depth; ++i) {
        auto* proxy = qobject_cast<QAbstractProxyModel*>(model);
        if (!proxy) break;
        model = proxy->sourceModel();
    }
    return model && model->metaObject()->className() == type && model->columnCount() == columns ? model : nullptr;
}
}
