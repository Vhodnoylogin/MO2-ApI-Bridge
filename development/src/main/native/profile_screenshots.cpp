#include "profile_screenshots.h"
#include "guarded_file.h"
#include "text.h"
#include <QRegularExpression>

namespace bridge::environment {
namespace {
const QStringList GameIni{"skyrim.ini","skyrimcustom.ini","skyrimvr.ini","skyrimprefs.ini","initweaks.ini"};

bool image(const QString& name) {
    static const QSet<QString> types{"png","bmp","jpg","jpeg","dds"};
    return name.contains('.') && types.contains(name.section('.', -1).toLower());
}

bool collision(const QString& path, int index) {
    static const QRegularExpression numbered(R"(\Ascreenshot[ _-]*0*([0-9]+)\.[a-z]+\z)",
                                              QRegularExpression::CaseInsensitiveOption);
    const auto match = numbered.match(path.section('\\', -1));
    return match.hasMatch() && match.captured(1).toUInt() == quint32(index);
}
}

ScreenGuard::ScreenGuard(const Layout& layout, const QString& profile) : root(layout.game) {
    require(profile.startsWith("Autotest-") && profile.size() > 9, "Missing screenshot run ID");
    counter = 100000 + research::sha256(profile.mid(9).toUtf8()).left(6).toUInt(nullptr, 16);
    const research::LocalFolder here(root);
    game = here.id();
    const auto screenshots = here.child("Screenshots");
    if (screenshots.exists()) subfolder = screenshots.id();
    for (const auto& path : paths()) {
        require(!collision(path, counter), "The screenshot index collides with an existing image");
        auto lock = std::make_unique<disk::ReadLock>(path);
        require(!lock->missing(), "An existing screenshot disappeared");
        original.push_back({path, files::stamp(path), std::move(lock)});
    }
    checkFiles(true);
}

QStringList ScreenGuard::paths() const {
    const research::LocalFolder here(root);
    require(here.id() == game, "Game root changed during capture");
    const auto screenshots = here.child("Screenshots");
    if (subfolder) require(screenshots.id() == subfolder, "Screenshot directory changed");
    QStringList result;
    for (const auto& directory : {here, screenshots}) {
        if (!directory.exists()) continue;
        for (const auto& item : directory.entries()) {
            if (!image(item.name)) continue;
            require(!item.redirected && !item.directory && research::validPart(item.name),
                    "Unsafe image in a game screenshot directory");
            result.append(research::childPath(directory.path(), item.name));
        }
    }
    result.sort();
    return result;
}

QMap<QString, QString> ScreenGuard::settings() const {
    return {{"iScreenShotIndex", QString::number(counter)}};
}
void ScreenGuard::checkSettings(const QMap<QString,QByteArray>& inputs, bool prepared) const {
    static const QRegularExpression number(R"(\A[0-9]{1,10}\z)");
    bool found = false;
    for (const auto& leaf : GameIni) {
        if (!inputs.contains(leaf)) continue;
        auto decoded = research::utf8(inputs.value(leaf));
        require(decoded && !decoded->contains(QChar::Null), "Unreadable game capture settings");
        QString section;
        for (const auto& line : decoded->replace('\r','\n').split('\n')) {
            const auto field = line.section(';', 0, 0).trimmed();
            if (field.startsWith('[')) {
                require(field.endsWith(']') && field.count('[') == 1 && field.count(']') == 1,
                        "Malformed capture settings section");
                section = field.mid(1, field.size() - 2).trimmed().toLower();
                continue;
            }
            const auto key = field.section('=', 0, 0).trimmed().toLower();
            const auto value = field.section('=', 1).trimmed();
            if (key == "sscreenshotbasename") {
                require(value.compare("ScreenShot", Qt::CaseInsensitive) == 0,
                        "Native capture requires the default ScreenShot name");
            } else if (key == "iscreenshotindex") {
                require(!found && leaf == "skyrimprefs.ini" && section == "display",
                        "Ambiguous screenshot index");
                found = true;
                if (prepared) {
                    bool ok = false;
                    const auto index = value.toInt(&ok);
                    require(ok && number.match(value).hasMatch() && (started ? index >= counter : index == counter),
                            "The screenshot counter was lost or reset");
                    for (const auto& item : original)
                        require(!collision(item.path, index), "Current counter would reuse a protected image");
                }
            }
        }
    }
    require(!prepared || found, "Missing private screenshot index");
}

void ScreenGuard::checkProfile(const QString& path) const {
    QMap<QString, QByteArray> inputs;
    for (const auto& leaf : GameIni)
        if (const auto raw = optional(join(path, leaf))) inputs.insert(leaf, *raw);
    checkSettings(inputs, true);
}

void ScreenGuard::checkFiles(bool beforeLaunch) const {
    const research::LocalFolder here(root);
    require(here.id() == game, "Wrong game root for screenshot protection");
    QStringList known;
    for (const auto& file : original) {
        require(file.lock && files::stamp(file.path) == file.stamp && linkCount(file.path) == 1,
                "A protected image or its identity changed");
        known.append(file.path);
    }
    // The client captures to its own outDir with automatic cleanup.
    // Unrelated images are never adopted or deleted on restoration.
    if (beforeLaunch) require(paths() == known, "Unattributed game image before capture");
}

QJsonObject ScreenGuard::receipt(bool restored) const {
    return {{"mode", "native"}, {"initialIndex", counter}, {"protectedFiles", qint64(original.size())},
            {"preferencesVerified", true}, {"defaultBaseNameVerified", true},
            {"originalsVerified", true}, {"protectionActive", !restored}};
}

void ScreenGuard::release() {
    for (auto& file : original) file.lock.reset();
}
}
