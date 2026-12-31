#pragma once
#include "environment_input.h"
#include "host_files.h"
#include <vector>

namespace bridge::environment {
inline constexpr auto ScreenSchema = "profile-counter/1";

// Retain the original root images through every process in this lease.
// A screenshot name alone never gives Bridge ownership of any new file.
class ScreenGuard final {
    struct Image {
        QString path;
        research::FileStamp stamp;
        std::unique_ptr<disk::ReadLock> lock;
    };
    int counter;
    bool started = false;
    QString root;
    research::DirectoryId game{};
    std::optional<research::DirectoryId> subfolder;
    std::vector<Image> original;
    QStringList paths() const;
public:
    ScreenGuard(const Layout& layout, const QString& profile);
    QMap<QString, QString> settings() const;
    void checkSettings(const QMap<QString,QByteArray>& inputs, bool prepared) const;
    void checkProfile(const QString& path) const;
    void checkFiles(bool beforeLaunch) const;
    QJsonObject receipt(bool restored = false) const;
    void noteDispatch() noexcept { started = true; }
    void release();
};
}
