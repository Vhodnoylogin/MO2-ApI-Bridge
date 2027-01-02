#include "host_config.h"
#include "runtime_paths.h"
#include "local_input.h"
#include "text.h"
#include <QDir>
#include <QJsonDocument>
#include <QFile>
#include <QScopeGuard>
#include <windows.h>
#include <bcrypt.h>

#pragma comment(lib, "bcrypt.lib")

namespace bridge {
namespace {
constexpr auto ConfigName = "mo2aibridge-config.json";
QJsonObject defaults() {
    auto config = QJsonDocument::fromJson(
#include "native_defaults.inc"
    ).object();
    QJsonArray paths;
    for (const auto* name : {"ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"}) {
        const auto dir = qEnvironmentVariable(name);
        if (dir.isEmpty()) continue;
        const auto path = QDir::toNativeSeparators(QDir(dir).filePath("7-Zip/7z.exe"));
        if (!paths.contains(path)) paths.append(path);
    }
    config.insert("sevenZip", paths);
    return config;
}

void merge(QJsonObject& base, const QJsonObject& overrides) {
    for (auto it = overrides.begin(); it != overrides.end(); ++it) {
        if (it.value().isObject() && base.value(it.key()).isObject()) {
            auto inner = base.value(it.key()).toObject();
            merge(inner, it.value().toObject());
            base.insert(it.key(), inner);
        } else base.insert(it.key(), it.value());
    }
}

void publishFile(const QString& directory, const QString& name, const QByteArray& data, bool replace) {
    const research::LocalFolder root(research::localPath(directory));
    if (!root.exists() || !research::validPart(name)) throw std::runtime_error("Bridge directory unavailable");
    QFile file(QDir(directory).filePath(".bridge-" + identifier()));
    if (!file.open(QIODevice::WriteOnly | QIODevice::NewOnly))
        throw std::runtime_error("Cannot create Bridge file");
    auto cleanup = qScopeGuard([&] { file.remove(); });
    if (file.write(data) != data.size() || !file.flush()) throw std::runtime_error("Cannot write Bridge file");
    const auto source = QDir::toNativeSeparators(file.fileName());
    const auto target = QDir::toNativeSeparators(QDir(directory).filePath(name));
    file.close();
    // Rename the entry itself. Do not follow an existing symlink or modify
    // a different name for the same file through a hard link.
    if (!MoveFileExW(reinterpret_cast<LPCWSTR>(source.utf16()), reinterpret_cast<LPCWSTR>(target.utf16()),
                     MOVEFILE_WRITE_THROUGH | (replace ? MOVEFILE_REPLACE_EXISTING : 0)))
        throw std::system_error(int(GetLastError()), std::system_category(), "Cannot publish Bridge file");
    cleanup.dismiss();
}

QJsonObject load(bool create, const QJsonObject& roots = {}) {
    const auto dir = runtime::storage(runtime::pluginRoot(), create, roots);
    auto result = defaults();
    const auto current = research::readOptional(research::childPath(dir.path(), ConfigName));
    // The old file is an upgrade input only. Never write back to the
    // installation or reimport an obsolete copy over runtime settings.
    const auto contents = current ? current :
        research::readOptional(research::childPath(research::localPath(dataDirectory()), ConfigName));
    if (contents) {
        const auto supplied = QJsonDocument::fromJson(*contents);
        if (!supplied.isObject()) throw std::runtime_error("Invalid Bridge configuration");
        merge(result, supplied.object());
    }
    if (!current && create)
        publishFile(dir.path(), ConfigName, contents.value_or(QJsonDocument(result).toJson()), false);
    return result;
}

int positive(const QJsonObject& object, const char* key, int upper = INT_MAX) {
    const auto value = object.value(key).toInt();
    if (value <= 0 || value > upper) throw std::invalid_argument(std::string("Invalid setting: ") + key);
    return value;
}
}

QString profilesIdentity(const QString& path) {
    const QString canonical = QFileInfo(path).canonicalFilePath();
    if (canonical.isEmpty()) throw std::runtime_error("Profiles directory unavailable");
    const QString native = QDir::toNativeSeparators(canonical);
    // Match ntpath.normcase(realpath(...)) including Windows Unicode mapping.
    const int size = LCMapStringEx(LOCALE_NAME_INVARIANT, LCMAP_LOWERCASE, reinterpret_cast<LPCWSTR>(native.utf16()),
                                   int(native.size()), nullptr, 0, nullptr, nullptr, 0);
    QString lowered(size, Qt::Uninitialized);
    if (!size || LCMapStringEx(LOCALE_NAME_INVARIANT, LCMAP_LOWERCASE, reinterpret_cast<LPCWSTR>(native.utf16()),
                              int(native.size()), reinterpret_cast<LPWSTR>(lowered.data()), size,
                              nullptr, nullptr, 0) != size) throw std::runtime_error("Invalid profiles path");
    return research::sha256(lowered.toUtf8());
}

int configuredPort() {
    try { return positive(load(false), "port", 65535); }
    catch (...) { return defaults().value("port").toInt(); }
}

HostConfig::HostConfig(Catalog messages, const QJsonObject& roots) : values(load(true, roots)) {
    options.runtime = runtime::storage(runtime::pluginRoot(), false, roots).path();
    port = positive(values, "port", 65535);
    attempts = positive(values, "portTries", 65535);
    researchAccess = values.value("researchAccess").toBool();
    limits = http::Limits::from(values.value("http").toObject());
    options.messages = std::move(messages);
    options.boot = identifier();
    options.version = NativeVersion;
    const QFileInfo binary(modulePath());
    const auto module = research::childPath(research::localPath(binary.absolutePath()), binary.fileName());
    options.build = research::sha256(research::readRequired(module, 64 << 20));
    options.directory = dataDirectory() + "/research";
    options.docs = QDir::toNativeSeparators(dataDirectory() + "/API.md");
    options.pathLimit = std::clamp(values.value("vfsVerifyPathLimit").toInt(), 0, 256);
    options.maxJobs = positive(values, "mainThreadJobLimit");
    options.maxOperations = positive(values, "operationLimit");
    options.maxStages = positive(values, "operationStageLimit");
    options.waitMs = 1000 * positive(values, "operationWaitSec", INT_MAX / 1000);
    options.pingMs = 1000 * positive(values.value("timeouts").toObject(), "ping", INT_MAX / 1000);
    verifyMs = 1000 * positive(values, "vfsVerifyTimeoutSec", INT_MAX / 1000);
    verifyBytes = values.value("vfsVerifyByteLimit").toInteger();
    if (verifyBytes <= 0) throw std::invalid_argument("Invalid VFS verification byte limit");
}

QByteArray Credential::generate() {
    QByteArray buffer(16, Qt::Uninitialized);
    if (BCryptGenRandom(nullptr, reinterpret_cast<PUCHAR>(buffer.data()), ULONG(buffer.size()),
                        BCRYPT_USE_SYSTEM_PREFERRED_RNG) != 0) throw std::runtime_error("Cannot generate Bridge credential");
    return buffer.toHex();
}

QString Credential::publish(const QString& directory, quint16 port, int wanted, const QByteArray& token) {
    clear();
    QString name = "mo2aibridge-token";
    if (token.startsWith("research-")) name.prepend("research-");
    if (token.startsWith("observer-")) name.prepend("observer-");
    if (port != wanted) name += "-" + QString::number(port);
    name += ".txt";
    publishFile(directory, name, token, true);
    path = QDir::toNativeSeparators(QDir(directory).filePath(name));
    contents = token;
    return path;
}

void Credential::clear() noexcept {
    if (path.isEmpty()) return;
    try {
        const research::LocalFolder folder(research::localPath(QFileInfo(path).absolutePath()));
        const auto file = CreateFileW(reinterpret_cast<LPCWSTR>(path.utf16()), GENERIC_READ | DELETE, FILE_SHARE_READ,
                                      nullptr, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
        if (file != INVALID_HANDLE_VALUE) {
            BY_HANDLE_FILE_INFORMATION info{};
            char data[64];
            DWORD n = 0;
            if (GetFileInformationByHandle(file, &info) && !(info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) &&
                info.nFileSizeHigh == 0 && info.nFileSizeLow == contents.size() && info.nFileSizeLow < sizeof data &&
                ReadFile(file, data, sizeof data, &n, nullptr) && QByteArrayView(data, n) == contents) {
                FILE_DISPOSITION_INFO disposition{TRUE};
                SetFileInformationByHandle(file, FileDispositionInfo, &disposition, sizeof disposition);
            }
            CloseHandle(file);
        }
    } catch (...) {}
    contents.clear();
    path.clear();
}
}
