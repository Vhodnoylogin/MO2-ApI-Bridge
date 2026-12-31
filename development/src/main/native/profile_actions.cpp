#include "profile_actions.h"
#include "host_files.h"
#include "request_values.h"
#include "text.h"
#include <imoinfo.h>
#include <QApplication>
#include <QComboBox>
#include <QDialog>
#include <QDir>
#include <QInputDialog>
#include <QListWidget>
#include <QMainWindow>
#include <QPointer>
#include <QPushButton>
#include <QSettings>
#include <QSignalBlocker>
#include <QTimer>
#include <stdexcept>

namespace bridge::profiles {
namespace {
using input::invalid;

QComboBox* profileBox(QMainWindow* window, const Catalog& messages) {
    if (window && !QApplication::activeModalWidget() && !QApplication::activePopupWidget()) {
        const auto boxes = window->findChildren<QComboBox*>("profileBox");
        if (boxes.size() == 1 && boxes[0]->isEnabled() && boxes[0]->isVisible() && boxes[0]->currentIndex() > 0)
            return boxes[0];
    }
    invalid(messages("err.profileDialog"));
}

void select(QComboBox* box, const QString& title, const Catalog& messages) {
    int found = 0;
    for (int i = 1; i < box->count(); ++i) {
        if (box->itemText(i) != title) continue;
        if (found) invalid(messages("err.profileDialog"));
        found = i;
    }
    if (!found) invalid(messages("err.noSuchProfile", {{"profile", title}}));
    box->setCurrentIndex(found);
}

bool owned(QWidget* dialog, QWidget* by) {
    if (!by) return false;
    for (auto* w = dialog; w; w = w->parentWidget()) if (w == by) return true;
    return false;
}

// MO2 owns the dialogs and runs nested Qt event loops. Track exactly the dialog
// opened here. Never accept a prompt found by caption or an unrelated window.
class ProfileDialog final : public QObject {
    const Change& change;
    const QString oldName, newName;
    const int interval, seconds;
    const QDeadlineTimer deadline;
    QPointer<QComboBox> box;
    QPointer<QDialog> owner;
    QPointer<QInputDialog> input;
    enum Stage { Profiles, Name, Confirmed } stage = Profiles;
    bool done = false;
    QString error;

    void release() {
        if (!owner) return;
        if (auto* items = owner->findChild<QListWidget*>("profilesList")) {
            // Release MO2's temporary Profile objects before the combo repopulates.
            const QSignalBlocker block(items);
            items->clear();
        }
    }
    bool eventFilter(QObject* watched, QEvent* event) override {
        if (event->type() == QEvent::Show && box && !owner && !done &&
            QByteArrayView(watched->metaObject()->className()) == "ProfilesDialog") {
            if (auto* dialog = qobject_cast<QDialog*>(watched); owned(dialog, box->window())) {
                owner = dialog;
                connect(dialog, &QDialog::finished, this, [this] { release(); done = true; });
            }
        }
        return false;
    }
    void schedule() {
        QTimer::singleShot(interval, this, [this] {
            if (done) return;
            try { tick(); }
            catch (const std::exception& e) { fail(QString::fromUtf8(e.what())); }
            catch (...) { fail(change.messages("err.profileDialog")); }
        });
    }
    void fail(const QString& reason) {
        error = reason;
        done = true;
        if (auto* modal = qobject_cast<QDialog*>(QApplication::activeModalWidget());
            modal && modal != owner && owned(modal, owner)) modal->reject();
        if (input && input->isVisible()) input->reject();
        if (owner) {
            release();
            owner->reject();
        }
    }
    void tick() {
        if (deadline.hasExpired())
            invalid(change.messages("err.profileDialogTimeout", {{"sec", QString::number(seconds)}}));
        if (!box) invalid(change.messages("err.profileDialog"));
        auto* modal = QApplication::activeModalWidget();
        if (!modal) return schedule();
        if (stage == Profiles) {
            if (!owner || modal != owner || !owned(owner, box->window())) invalid(change.messages("err.profileDialog"));
            auto* list = owner->findChild<QListWidget*>("profilesList");
            auto* action = owner->findChild<QPushButton*>(change.op == "profileRename" ? "renameButton" : "copyProfileButton");
            if (!list || !action) invalid(change.messages("err.profileDialog"));
            const auto items = list->findItems(oldName, Qt::MatchExactly);
            if (items.size() != 1) invalid(change.messages("err.noSuchProfile", {{"profile", oldName}}));
            list->setCurrentItem(items.first());
            if (!action->isEnabled()) invalid(change.messages("err.profileDialog"));
            change.check();
            stage = Name;
            schedule();
            action->click();
        } else if (stage == Name) {
            auto* prompt = qobject_cast<QInputDialog*>(modal);
            if (!owner || !prompt || prompt->parentWidget() != owner) return schedule();
            input = prompt;
            input->setTextValue(newName);
            if (!input || input->textValue() != newName) invalid(change.messages("err.profileDialog"));
            change.check();
            stage = Confirmed;
            schedule();
            input->accept();
        } else if (owner && modal == owner) {
            done = true;
            release();
            if (owner) owner->reject();
        } else schedule();
    }

public:
    ProfileDialog(const Change& request, QString source, QString dest, const QJsonObject& config)
        : change(request), oldName(std::move(source)), newName(std::move(dest)),
          interval(qBound(1, config.value("profileDialogPollMs").toInt(20), 1000)),
          seconds(qBound(1, config.value("timeouts").toObject().value("profileRename").toInt(30), 3600)),
          deadline(seconds * 1000) {}
    void run(QMainWindow* main) {
        box = profileBox(main, change.messages);
        const auto previous = box->currentText();
        if (previous != change.profile) invalid(change.messages("err.profileDialog"));
        schedule();
        qApp->installEventFilter(this);
        box->setCurrentIndex(0);
        qApp->removeEventFilter(this);
        done = true;
        if (!error.isEmpty()) invalid(error);
        if (!box || stage != Confirmed) invalid(change.messages("err.profileDialog"));
        if (change.op == "profileClone" && box->currentText() == newName && previous != newName)
            select(profileBox(main, change.messages), previous, change.messages);
    }
};

void setCloneFlags(const QString& folder, const QJsonObject& flags) {
    const auto root = research::LocalFolder(research::localPath(folder));
    const auto file = research::childPath(root.path(), "settings.ini");
    disk::checkProfileFile(file);
    QSettings settings(file, QSettings::IniFormat);
    settings.setFallbacksEnabled(false);
    settings.setAtomicSyncRequired(true);
    if (settings.status() != QSettings::NoError) invalid("Unreadable profile settings");
    auto field = [](const QString& key) { return key == "localSaves" ? "LocalSaves" : "LocalSettings"; };
    for (auto it = flags.begin(); it != flags.end(); ++it) settings.setValue(field(it.key()), it.value().toBool());
    settings.sync();
    disk::checkProfileFile(file);
    if (settings.status() != QSettings::NoError) invalid("Clone settings not saved");
    for (auto it = flags.begin(); it != flags.end(); ++it)
        if (disk::settingBool(settings.value(field(it.key()))) != it.value()) invalid("Clone settings not confirmed");
}

bool taken(const research::LocalFolder& folder, const QString& title) {
    const auto key = research::folded(title);
    for (const auto& entry : folder.entries()) if (research::folded(entry.name) == key) return true;
    return false;
}
}

void registerTemporary(QMainWindow* window, const QString& name, bool add, const Catalog& messages) {
    auto* box = profileBox(window, messages);
    const auto index = box->findText(name, Qt::MatchExactly | Qt::MatchCaseSensitive);
    if (box->currentText() == name || index == 0) invalid("Cannot alter the active profile registration");
    const QSignalBlocker held(box);
    if (add && index < 0) box->addItem(name);
    if (!add && index > 0) box->removeItem(index);
    if ((box->findText(name, Qt::MatchExactly | Qt::MatchCaseSensitive) > 0) != add)
        invalid("Profile registration failed");
}

QJsonObject capabilities(const Catalog& messages) {
    return {{"profileRename", "nativeQt"}, {"profileClone", "nativeQt"}, {"profileSelect", "nativeQt"},
        {"cloneFlags", QJsonArray{"localSaves", "localSettings"}}, {"localSaves", "unavailable"},
        {"localSettings", "unavailable"}, {"rootBuilder", "unavailable"}, {"why", messages("err.profileCapabilities")}};
}

QJsonObject apply(MOBase::IOrganizer& org, QMainWindow* main, const Change& change, const QJsonObject& config) {
    const auto& messages = change.messages;
    const auto& args = change.args;
    const auto& current = change.profile;
    const bool rename = change.op == "profileRename";
    const bool clone = change.op == "profileClone";
    if (!rename && !clone && change.op != "profileSelect") invalid("Unknown profile action");
    if (rename && (args.value("profile").toString().isEmpty() || args.value("newName").toString().isEmpty()))
        invalid(messages("err.needProfileRename"));
    QJsonObject flags;
    if (clone) {
        for (const auto* field : {"localSaves", "localSettings"}) {
            if (!args.contains(field)) continue;
            if (!args.value(field).isBool()) invalid("Expected boolean clone settings");
            flags.insert(field, args.value(field));
        }
    }
    const auto root = research::LocalFolder(research::localPath(change.profiles));
    const auto name = disk::selectedProfile(root.path(), args.value("profile").toString(), messages);
    const auto source = research::childPath(root.path(), name);
    if (!rename && !clone) {
        if (current == name) return {{"applied", false}, {"reason", "unchanged"}, {"current", current}};
        if (const auto blocked = change.danger(); !blocked.isEmpty()) return blocked;
        auto* box = profileBox(main, messages);
        if (box->currentText() != current) invalid(messages("err.profileDialog"));
        change.requireProfile(org.profileName());
        select(box, name, messages);
        change.check();
        const auto actual = org.profileName();
        if (actual != name) invalid(messages("err.profileSelectFailed", {{"profile", name}}));
        return {{"applied", true}, {"before", current}, {"current", actual}, {"path", source},
                {"undo", QJsonObject{{"route", "/profiles/select"}, {"body", QJsonObject{{"profile", current}}}}}};
    }
    const auto next = disk::profileName(args.value("newName").toString(), messages);
    const auto destination = research::childPath(root.path(), next);
    QJsonObject result{{"profile", name}, {"newName", next}, {"current", current},
                       {"fromPath", source}, {"toPath", destination}};
    if (rename && (name == next || name == current)) {
        result.insert("applied", false);
        result.insert("reason", name == next ? "unchanged" : "activeProfile");
        if (name != next) result.insert("why", messages("err.activeProfile", {{"profile", name}}));
        return result;
    }
    if (taken(root, next)) invalid(messages("err.profileExists", {{"profile", next}}));
    if (auto blocked = change.danger(); !blocked.isEmpty()) {
        if (rename) for (auto it = result.begin(); it != result.end(); ++it) blocked.insert(it.key(), it.value());
        return blocked;
    }
    change.requireProfile(org.profileName());
    ProfileDialog(change, name, next, config).run(main);
    change.check();
    if (org.profileName() != current || !root.child(next).exists() || (rename && taken(root, name)))
        invalid(messages("err.profileRenameFailed", {{"profile", name}, {"newName", next}}));
    if (rename) {
        result.insert("how", "mo2ProfileDialog");
        result.insert("undo", QJsonObject{{"route", "/profiles/rename"},
            {"body", QJsonObject{{"profile", next}, {"newName", name}}}});
    } else {
        if (!flags.isEmpty()) {
            try { setCloneFlags(destination, flags); }
            catch (const std::exception& e) {
                return {{"applied", false}, {"failed", true}, {"partial", true}, {"created", true},
                    {"newName", next}, {"error", QString::fromUtf8(e.what())}, {"reconciliationRequired", true}};
            }
        }
        result.insert("cloneSettings", flags);
        result.insert("created", true);
        result.insert("reversal", QJsonObject{{"createdProfile", next}, {"createdPath", destination},
                                              {"sourceProfile", name}, {"sourcePath", source}});
    }
    return result;
}
}
