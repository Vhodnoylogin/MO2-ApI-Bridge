#include "remove_ui.h"
#include "native_list.h"
#include "request_values.h"
#include <imoinfo.h>
#include <imodlist.h>
#include <imodinterface.h>
#include <QApplication>
#include <QAbstractButton>
#include <QMessageBox>
#include <QPointer>
#include <QTimer>

namespace bridge::mods {
namespace {
using input::invalid;
struct Identity {
    MOBase::IOrganizer& host;
    QMainWindow* window;
    TargetFolder target;
    QStringList names;
    QPointer<QAbstractItemModel> model;
    int index;
    QAbstractItemModel* source(bool enabled) const {
        return nativeList(window, host.appVersion().canonicalString(), "modList", "ModList", 11, 3, enabled);
    }
    Identity(MOBase::IOrganizer& h, QMainWindow* w, const TargetFolder& t)
        : host(h), window(w), target(t), names(h.modList()->allMods()), model(source(true)), index(names.indexOf(t.name)) {
        if (!model || !w->isVisible() || !w->isEnabled() || QApplication::activeModalWidget())
            invalid("mod-model-unavailable");
        check();
    }
    void check() const {
        target.verify(host);
        if (!model || source(false) != model || host.modList()->allMods() != names || names.count(target.name) != 1 ||
            model->rowCount() != names.size()) invalid("mod-identity-changed");
        const auto row = model->index(index, 0);
        bool numeric = false;
        if (!row.isValid() || row.data(Qt::UserRole + 1).toInt(&numeric) != index || !numeric)
            invalid("mod-identity-changed");
    }
};
bool absent(const QString& path) {
    const research::LocalFolder root(path.section('\\', 0, -2));
    const auto name = path.section('\\', -1);
    for (const auto& item : root.entries()) if (!name.compare(item.name, Qt::CaseInsensitive)) return false;
    return root.exists();
}
}
TargetFolder TargetFolder::identify(MOBase::IOrganizer& host, const QString& name) {
    if (!research::validPart(name) || name.trimmed() != name) invalid("invalid-target");
    const auto* mod = host.modList()->getMod(name);
    if (!mod || mod->name() != name) invalid("target-mismatch");
    if (mod->isForeign() || mod->isBackup() || mod->isOverwrite() || mod->isSeparator() ||
        host.modList()->state(name).testFlag(MOBase::IModList::STATE_ESSENTIAL)) invalid("unsupported-target-kind");
    const auto dir = research::LocalFolder(research::localPath(host.modsPath())).child(name);
    if (!dir.exists() || dir.path().compare(research::localPath(mod->absolutePath()), Qt::CaseInsensitive))
        invalid("target-mismatch");
    return {name,dir.path(),dir.id()};
}
void TargetFolder::verify(MOBase::IOrganizer& host) const {
    const auto current = identify(host, name);
    if (current.path != path || current.id != id) invalid("mod-identity-changed");
}

QJsonObject nativeRemove(MOBase::IOrganizer& host, QMainWindow* window, const TargetFolder& target,
                         const QJsonObject& config, const std::function<void()>& confirm) {
    QJsonObject receipt{{"invoked",false},{"confirmationAccepted",false},{"confirmationCancelled",false},
                        {"nativeReturned",false},{"removed",false},{"timerStopped",true}};
    QString error;
    try {
        const Identity pin(host, window, target);
        receipt.insert("sourceRow",pin.index);
        const auto title = QCoreApplication::translate("ModList","Confirm");
        const auto text = QCoreApplication::translate("ModList","Are you sure you want to remove \"%1\"?")
                              .arg(host.modList()->displayName(target.name));
        const auto prior = QApplication::topLevelWidgets();
        const auto timeout = config.value("timeouts").toObject().value("modRemoveConfirm").toInt(30);
        const auto poll = config.value("modRemovalPollMs").toInt(25);
        if (timeout <= 0 || poll <= 0) invalid("invalid-removal-options");
        const QDeadlineTimer deadline(qint64(timeout) * 1000);
        QPointer<QMessageBox> accepted;
        QTimer timer;
        QObject::connect(&timer, &QTimer::timeout, &timer, [&] {
            // MO2 2.5.2 constructs this exact, parentless box synchronously
            // inside ModList::removeRows. Never touch a preexisting or foreign box.
            auto* active = QApplication::activeModalWidget();
            if (!active || active == accepted) return;
            auto* box = qobject_cast<QMessageBox*>(active);
            if (!box || prior.contains(box) || box->parentWidget() || box->windowTitle() != title || box->text() != text) {
                error = "unexpected-native-dialog";
                return;
            }
            auto* yes = box->button(QMessageBox::Yes);
            if (qstrcmp(box->metaObject()->className(), "QMessageBox") ||
                box->icon() != QMessageBox::Question ||
                box->standardButtons() != (QMessageBox::Yes | QMessageBox::No) ||
                receipt.value("confirmationAccepted").toBool() || !yes || !yes->isEnabled())
                error = "confirmation-mismatch";
            if (error.isEmpty()) {
                try {
                    pin.check();
                    confirm();
                    pin.check();
                    if (deadline.hasExpired()) error = "removal-timeout";
                } catch (...) { error = "confirmation-guard-failed"; }
            }
            if (!error.isEmpty()) {
                receipt.insert("confirmationCancelled", true);
                box->reject();
                return;
            }
            accepted = box;
            receipt.insert("confirmationAccepted",true);
            // Do not record a general "always answer yes" choice for future requests.
            const QSignalBlocker hold(box);
            receipt.insert("confirmationSignalsBlocked",true);
            yes->click();
        });
        timer.start(qMin(poll,int(qMax<qint64>(1, qMin<qint64>(INT_MAX,deadline.remainingTime())))));
        receipt.insert("invoked", true);
        const bool returned = pin.model->removeRows(pin.index,1);
        timer.stop();
        receipt.insert("nativeReturned",true);
        receipt.insert("nativeResult",returned);
        if (error.isEmpty() && !receipt.value("confirmationAccepted").toBool()) error="confirmation-not-accepted";
    } catch (const std::exception& e) { error=QString::fromUtf8(e.what()); }
    if (receipt.value("invoked").toBool()) {
        try {
            const auto missing = absent(target.path);
            const bool gone = host.modList()->getMod(target.name) == nullptr;
            receipt.insert("folderAbsent",missing);
            receipt.insert("modAbsent",gone);
            receipt.insert("removed",missing && gone);
        } catch (...) { receipt.insert("readbackAvailable",false); }
    }
    if (error.isEmpty() && receipt.value("removed") != true) error = "removal-not-verified";
    if (!error.isEmpty()) receipt.insert("error",error);
    return receipt;
}
}
