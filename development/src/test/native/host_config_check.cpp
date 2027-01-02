#include "native_module.h"
#include "runtime_paths.h"
#include <QCoreApplication>
#include <QDir>
#include <QFile>
#include <QJsonDocument>
#include <QTemporaryDir>
#include <iostream>
#include <windows.h>

namespace {
QByteArray read(const QString& path) {
    QFile file(path);
    if (!file.open(QIODevice::ReadOnly)) throw std::runtime_error("File not found");
    return file.readAll();
}
}

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    try {
        QTemporaryDir temp(QDir::tempPath() + "/bridge-keys-XXXXXX");
        if (!temp.isValid()) return 1;
        const auto token = bridge::Credential::generate();
        if (token.size() != 32 || QByteArray::fromHex(token).toHex() != token) return 2;
        bridge::Credential first, second;
        const auto path = first.publish(temp.path(), 8930, 8930, token);
        if (read(path) != token || !path.endsWith("mo2aibridge-token.txt")) return 3;
        const auto copy = QDir::toNativeSeparators(temp.filePath("alias.txt"));
        if (!CreateHardLinkW(reinterpret_cast<LPCWSTR>(copy.utf16()), reinterpret_cast<LPCWSTR>(path.utf16()), nullptr)) {
            std::cerr << "CreateHardLink: " << GetLastError() << '\n';
            return 4;
        }
        const auto replacement = bridge::Credential::generate();
        second.publish(temp.path(), 8930, 8930, replacement);
        first.clear();
        if (read(copy) != token || read(path) != replacement) return 5;
        second.clear();
        if (QFile::exists(path) || read(copy) != token) return 6;
        const auto readOnly = "research-" + bridge::Credential::generate();
        const auto file = first.publish(temp.path(), 8932, 8930, readOnly);
        if (read(file) != readOnly || !file.endsWith("research-mo2aibridge-token-8932.txt")) return 7;
        first.clear();
        if (QFile::exists(file) || QDir(temp.path()).entryList(QDir::Files | QDir::Hidden).size() != 1) return 8;
        const auto observer = "observer-" + bridge::Credential::generate();
        const auto observerFile = second.publish(temp.path(), 8931, 8930, observer);
        if (read(observerFile) != observer || !observerFile.endsWith("observer-mo2aibridge-token-8931.txt")) return 24;
        second.clear();
        if (QFile::exists(observerFile)) return 25;
        const auto home = bridge::dataDirectory();
        if (QFileInfo::exists(home) || !QDir().mkdir(home)) return 9;
        if (!bridge::nativeLayout(home) || !bridge::moduleVersion().isValid()) return 13;
        for (const auto& old : {home + "/__init__.py",home + "/__init__.pyc",home + ".py"}) {
            QFile marker(old);
            if (!marker.open(QIODevice::WriteOnly | QIODevice::NewOnly)) return 14;
            marker.close();
            const bool accepted = bridge::nativeLayout(home);
            if (!marker.remove() || accepted) return 15;
        }
        const auto plugins = bridge::runtime::pluginRoot();
        const auto runtime = bridge::runtime::storage(plugins, false).path();
        const auto settings = QDir(runtime).filePath("mo2aibridge-config.json");
        const auto old = QDir(home).filePath("mo2aibridge-config.json");
        const auto runtimeBase = QFileInfo(runtime).absolutePath();
        if (!QDir::fromNativeSeparators(runtime).endsWith("/runtime/MO2ApIBridge") ||
            QFileInfo::exists(settings) || QFileInfo::exists(old)) return 16;
        bool rejected = false;
        try { bridge::HostConfig bad({}, {{"overwrite", runtimeBase}}); }
        catch (const std::exception&) { rejected = true; }
        if (!rejected || QFileInfo::exists(settings)) return 17;
        bridge::HostConfig config({});
        if (config.port != 8930 || config.options.pathLimit != 256 || config.researchAccess ||
            config.options.runtime != runtime || config.options.build.size() != 64 ||
            !QJsonDocument::fromJson(read(settings)).isObject() || QFileInfo::exists(old)) return 10;
        if (!QFile::remove(settings)) return 11;
        const QByteArray prior("{\"port\":9321}\r\n");
        QFile legacy(old);
        if (!legacy.open(QIODevice::NewOnly | QIODevice::WriteOnly) || legacy.write(prior) != prior.size()) return 18;
        legacy.close();
        if (bridge::configuredPort() != 9321 || QFileInfo::exists(settings)) return 19;
        if (bridge::HostConfig({}).port != 9321 || read(settings) != prior || read(old) != prior) return 20;
        if (!legacy.open(QIODevice::WriteOnly | QIODevice::Truncate) || !legacy.write("{}")) return 21;
        legacy.close();
        if (bridge::HostConfig({}).port != 9321 || read(settings) != prior || read(old) != "{}") return 22;
        if (!QFile::remove(settings) || !legacy.remove() || !QDir().rmdir(home)) return 23;
        QDir().rmdir(runtime);
        QDir().rmdir(runtimeBase);
        std::cout << "Native config, module hash, token fallback, ownership and hard-link isolation OK\n";
        return 0;
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        return 12;
    }
}
