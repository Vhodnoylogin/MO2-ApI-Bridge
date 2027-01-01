#include "programs.h"
#include "program_settings.h"
#include "change.h"
#include "request_values.h"
#include "text.h"
#include <imoinfo.h>
#include <QApplication>
#include <QCheckBox>
#include <QComboBox>
#include <QDialog>
#include <QDialogButtonBox>
#include <QDir>
#include <QFileInfo>
#include <QLineEdit>
#include <QListWidget>
#include <QMainWindow>
#include <QMenu>
#include <QPointer>
#include <QPushButton>
#include <exception>
#include <QTimer>
#include <QToolButton>

namespace bridge::programs {
namespace {
using input::invalid;
using research::folded;
const QMap<QString, QString> Text{{"binary", "binary"}, {"cwd", "workingDirectory"},
                                  {"arguments", "arguments"}, {"steamAppID", "steamAppID"}};
const QMap<QString, QString> Switch{{"hidden","hide"}, {"ownIcon","useApplicationIcon"},
                                    {"forcedLibrariesEnabled","forceLoadLibraries"}};
bool validText(const QString& value) {
    return !value.contains('\n') && !value.contains('\r') && !value.contains(QChar::Null);
}
void checkTitle(const QString& value) {
    if (value.isEmpty() || value != value.trimmed() || !validText(value) ||
        value.contains('/') || value.contains('\\')) invalid("Invalid program title");
}
void field(const QString& key, const QJsonValue& value) {
    if (Switch.contains(key)) {
        if (!value.isBool()) invalid("Expected boolean: " + key);
        return;
    }
    const auto text = value.toString();
    if ((!Text.contains(key) && key != "customOverwrite") || !value.isString() || !validText(text))
        invalid("Invalid field: " + key);
    if (key == "binary" || (key == "cwd" && !text.isEmpty())) {
        const auto local = QDir::fromNativeSeparators(text);
        if (!QDir::isAbsolutePath(local) || !local.mid(1).startsWith(":/") || local.startsWith("//") ||
            !(key == "binary" ? QFileInfo(local).isFile() : QFileInfo(local).isDir()))
            invalid("Expected existing absolute path: " + key);
    }
    if (key == "steamAppID")
        for (const auto& ch : text) if (ch < '0' || ch > '9') invalid("Invalid Steam app ID");
}

template<class T> T* control(QDialog& dialog, const QString& name) {
    const auto items = dialog.findChildren<T*>(name);
    if (items.size() != 1) invalid("Missing or ambiguous editor control: " + name);
    return items.first();
}
QStringList titles(QListWidget* list) {
    QStringList result;
    for (int i = 0; i < list->count(); ++i) result.append(list->item(i)->text());
    return result;
}
QJsonObject refused(const QString& reason) { return {{"applied", false}, {"reason", reason}}; }
QJsonObject entry(const QJsonArray& rows, const QString& title) {
    for (const auto& item : rows) if (item.toObject().value("title") == title) return item.toObject();
    return {};
}
bool equal(const QString& key, const QJsonValue& current, const QJsonValue& expected) {
    if (key == "binary" || key == "cwd")
        return QDir::toNativeSeparators(current.toString()).compare(
            QDir::toNativeSeparators(expected.toString()), Qt::CaseInsensitive) == 0;
    return current == expected;
}

struct Controls {
    QDialog& dialog;
    QListWidget* list = control<QListWidget>(dialog, "list");
    QLineEdit* title = control<QLineEdit>(dialog, "title");
    QComboBox* mods = control<QComboBox>(dialog, "mods");
    QCheckBox* output = control<QCheckBox>(dialog, "createFilesInMod");

    void update(const QJsonObject& values) {
        if (values.contains("steamAppID"))
            control<QCheckBox>(dialog, "overwriteSteamAppID")->setChecked(!values.value("steamAppID").toString().isEmpty());
        for (auto it = values.begin(); it != values.end(); ++it) {
            if (Text.contains(it.key()))
                control<QLineEdit>(dialog, Text.value(it.key()))->setText(it.value().toString());
            else if (Switch.contains(it.key()))
                control<QCheckBox>(dialog, Switch.value(it.key()))->setChecked(it.value().toBool());
            else {
                const auto name = it.value().toString();
                const auto index = name.isEmpty() ? -1 : mods->findText(name);
                if (!name.isEmpty() && index < 0) invalid("Unknown output mod");
                output->setChecked(!name.isEmpty());
                mods->setCurrentIndex(index);
            }
        }
    }
    QJsonArray read(const QStringList& names) {
        if (names != titles(list)) invalid("Editor list mismatch");
        QJsonArray rows;
        for (int i = 0; i < names.size(); ++i) {
            list->setCurrentRow(i);
            if (title->text() != names[i]) invalid("Editor title mismatch");
            QJsonObject row{{"title", names[i]}};
            for (auto it = Text.cbegin(); it != Text.cend(); ++it)
                row.insert(it.key(), control<QLineEdit>(dialog, it.value())->text());
            for (auto it = Switch.cbegin(); it != Switch.cend(); ++it)
                row.insert(it.key(), control<QCheckBox>(dialog, it.value())->isChecked());
            if (output->isChecked() && (mods->currentText().isEmpty() || mods->findText(mods->currentText()) < 0))
                invalid("An existing executable has an invalid output mod");
            row.insert("customOverwrite", output->isChecked() ? mods->currentText() : QString{});
            rows.append(row);
        }
        return rows;
    }
};

QJsonObject drive(QDialog& dialog, const Request& request, const Change& change,
                  MOBase::IOrganizer& host, QJsonArray& applied) {
    Controls ui{dialog};
    auto names = titles(ui.list);
    QSet<QString> known;
    for (const auto& name : names) known.insert(folded(name));
    if (known.size() != names.size()) invalid("Ambiguous executable titles");
    const auto& name = request.title;
    const auto renamed = request.fields.value("title").toString();
    if (request.action == "add") {
        if (known.contains(folded(name))) return refused("alreadyExists");
        auto* menu = control<QToolButton>(dialog, "add")->menu();
        if (!menu || menu->actions().size() != 3) invalid("Unknown executable menu");
        // In MO2 2.5.2 the middle action adds an empty record, without a file picker.
        menu->actions().at(1)->trigger();
        if (ui.list->count() != names.size()+1 || ui.list->currentRow() != names.size())
            invalid("Cannot create executable");
        ui.title->setText(name);
        names.append(name);
    }
    const int index = names.indexOf(name);
    if (index < 0) return refused("notFound");
    ui.list->setCurrentRow(index);
    if (!ui.list->currentItem() || ui.list->currentItem()->text() != name || ui.title->text() != name)
        invalid("Editor selection mismatch");
    if (request.action == "rename") {
        if (known.contains(folded(renamed))) return refused("alreadyExists");
        ui.title->setText(renamed);
        names[index] = renamed;
    } else if (request.action == "remove") {
        control<QToolButton>(dialog, "remove")->click();
        names.removeAt(index);
    } else ui.update(request.fields);
    auto rows = ui.read(names);
    for (auto it = request.fields.begin(); it != request.fields.end(); ++it)
        if (!equal(it.key(), rows.at(index).toObject().value(it.key()), it.value()))
            invalid("Editor rejected field: " + it.key());
    auto* ok = control<QDialogButtonBox>(dialog, "buttons")->button(QDialogButtonBox::Ok);
    if (!ok || !ok->isEnabled()) return refused("editorRejected");
    auto accept = [&] {
        change.requireProfile(host.profileName());
        if (QApplication::activeModalWidget() != &dialog) return false;
        change.record->stage("editorCommit");
        ok->click();
        if (dialog.result() == QDialog::Accepted) applied = rows;
        return dialog.result() == QDialog::Accepted;
    };
    if (request.action == "rename") {
        const Migration migration(change.profiles, name, renamed);
        try {
            if (!migration.commit(accept)) return refused("editorRejected");
        } catch (const std::runtime_error&) {
            return {{"applied", QJsonValue::Null}, {"reason", "profileMigrationIncomplete"}};
        }
    } else if (!accept()) return refused("editorRejected");
    return {{"applied", true}};
}

// Intercept only a new MO2 executable editor invoked by our own QAction. Errors
// or questions from the host remain visible and cannot be answered by this filter.
class Editor final : public QObject {
public:
    QMainWindow* owner;
    QWidgetList previous = QApplication::topLevelWidgets();
    QPointer<QDialog> match;
    std::function<void(QDialog&)> action;
    std::exception_ptr failure;
    bool scheduled{};
    explicit Editor(QMainWindow* window) : owner(window) { qApp->installEventFilter(this); }
    ~Editor() override { qApp->removeEventFilter(this); }
    bool eventFilter(QObject* object, QEvent* event) override {
        if (scheduled || (event->type() != QEvent::Polish && event->type() != QEvent::Show)) return false;
        auto* dialog = qobject_cast<QDialog*>(object);
        if (!dialog || dialog->parentWidget() != owner || previous.contains(dialog) ||
            dialog->objectName() != "EditExecutablesDialog" || (match && match != dialog)) return false;
        match = dialog;
        dialog->setAttribute(Qt::WA_DontShowOnScreen);
        dialog->setAttribute(Qt::WA_ShowWithoutActivating);
        if (event->type() == QEvent::Show) {
            scheduled = true;
            QTimer::singleShot(0, this, [this] {
                if (!match || !match->isVisible()) return;
                try {
                    if (QApplication::activeModalWidget() == match) action(*match);
                } catch (...) { failure = std::current_exception(); }
                if (match && match->isVisible()) match->reject();
            });
        }
        return false;
    }
};
}

Request::Request(const QJsonObject& body)
    : action(body.value("action").toString()), title(body.value("title").toString()),
      fields(body.value("fields").toObject()) {
    if ((action != "add" && action != "update" && action != "remove" && action != "rename") ||
        (body.contains("fields") && !body.value("fields").isObject()))
        invalid("Expected add, update, rename or remove and a fields object");
    checkTitle(title);
    if (action == "rename") {
        const auto replacement = body.value("newTitle").toString();
        checkTitle(replacement);
        if (!fields.isEmpty() || folded(title) == folded(replacement)) invalid("Expected distinct newTitle and no fields");
        fields.insert("title", replacement);
        return;
    }
    if (body.contains("newTitle")) invalid("newTitle requires rename");
    if ((action == "remove") != fields.isEmpty() || (action == "add" && !fields.contains("binary")))
        invalid("Add needs binary, update needs fields, remove takes no fields");
    for (auto it = fields.constBegin(); it != fields.constEnd(); ++it) field(it.key(), it.value());
}

QJsonObject edit(MOBase::IOrganizer& host, QMainWindow* window, const Change& change) {
    if (auto danger = change.danger(); !danger.isEmpty()) return danger;
    const Request request(change.args);
    const auto sample = capture(host, window);
    const auto before = sample.read().value("programs").toArray();
    QJsonObject result{{"profile", change.profile}, {"action", request.action}, {"title", request.title}};
    auto response = refused("editorUnavailable");
    QJsonArray applied;
    if ((request.action == "rename" || request.action == "remove") &&
        (request.title == "Explore Virtual Folder" || !entry(sample.defaults, request.title).isEmpty()))
        response = refused("restoredByMO2");
    // addEmpty starts without a library list. MO2 2.5.2 only writes the
    // disabled flag for a nonempty list, so this request cannot round-trip.
    else if (request.action == "add" && request.fields.value("forcedLibrariesEnabled") == false)
        response = refused("emptyForcedLibraries");
    else if (window && !QApplication::activeModalWidget()) {
        const auto actions = window->findChildren<QAction*>("actionModify_Executables");
        if (actions.size() == 1 && actions.first()->isEnabled()) {
            Editor editor(window);
            editor.action = [&](QDialog& dialog) { response = drive(dialog, request, change, host, applied); };
            change.requireProfile(host.profileName());
            actions.first()->trigger();
            if (editor.failure) std::rethrow_exception(editor.failure);
        }
    }
    for (auto it = response.begin(); it != response.end(); ++it) result.insert(it.key(), it.value());
    if (applied.isEmpty()) return result;
    const auto target = request.fields.value("title").toString(request.title);
    for (qsizetype i = 0; i < applied.size(); ++i) {
        auto row = applied.at(i).toObject();
        const auto name = row.value("title").toString();
        row.insert("toolbar", entry(before, name == target ? request.title : name).value("toolbar").toBool());
        applied.replace(i, row);
    }
    window->setProperty(EditCache, QVariant::fromValue(applied));
    // The MO2 profile still has a pending QSettings write when exec() returns.
    // Flush it before the read-only handle for the observation prevents the save.
    const bool flushed = host.profileName() == sample.profile && flushProfile(sample.settings);
    const auto catalog = capture(host, window).read();
    const auto programs = catalog.value("programs").toArray();
    const auto current = entry(programs, target);
    result.insert("menuMatches", catalog.value("menuMatches"));
    if (request.action == "rename") result.insert("newTitle", target);
    result.insert("profileSettingsSaved", flushed);
    result.insert("entryObserved", !current.isEmpty());
    for (const auto* key : {"customOverwrite", "forcedLibrariesEnabled"})
        if (request.fields.contains(key)) result.insert(key, current.value(key));
    bool mismatch = !flushed || (current.isEmpty() != (request.action == "remove")) ||
        (request.action == "rename" && !entry(programs, request.title).isEmpty());
    for (const auto* key : {"customOverwrite", "forcedLibrariesEnabled"})
        mismatch |= request.fields.contains(key) && current.value(key) != request.fields.value(key);
    if (mismatch || !result.value("menuMatches").toBool()) {
        result.insert("applied", QJsonValue::Null);
        result.insert("reason", mismatch ? "readbackMismatch" : "menuMismatch");
    }
    return result;
}
}
