#include "research_job.h"
#include <QCryptographicHash>
#include <QDir>
#include <QCoreApplication>
#include <QJsonDocument>
#include <QRandomGenerator>
#include <QFileInfo>
#include <Windows.h>
#include <array>
#include <memory>
#include <stdexcept>

namespace bridge {
namespace {
constexpr qsizetype frameLimit = 16 * 1024 * 1024;
constexpr qsizetype compatibilityLimit = 64 * 1024 * 1024;

// Keep the actual child image open against replacement for the entire call
// to CreateProcess. The containing directory is selected by the host.
struct Image {
    struct Close { void operator()(void* h) const { CloseHandle(h); } };
    std::unique_ptr<void, Close> file;
    explicit Image(const QString& path, const QByteArray& digest) {
        const QFileInfo info(path);
        if (!info.isAbsolute() || info.canonicalFilePath().compare(info.absoluteFilePath(), Qt::CaseInsensitive) ||
            !info.isFile() || info.size() > 64 * 1024 * 1024 || digest.size() != 64)
            throw std::runtime_error("Unexpected Research worker path or digest");
        const auto h = CreateFileW(QDir::toNativeSeparators(path).toStdWString().c_str(), GENERIC_READ,
            FILE_SHARE_READ, nullptr, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
        if (h == INVALID_HANDLE_VALUE) throw std::runtime_error("Cannot open Research worker");
        file.reset(h);
        BY_HANDLE_FILE_INFORMATION before{};
        if (!GetFileInformationByHandle(h, &before) || GetFileType(h) != FILE_TYPE_DISK ||
            (before.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) ||
            before.nFileSizeHigh || before.nFileSizeLow > 64 * 1024 * 1024)
            throw std::runtime_error("Unexpected Research worker file");
        QCryptographicHash hash(QCryptographicHash::Sha256);
        std::array<char, 16384> part;
        for (;;) {
            DWORD count;
            if (!ReadFile(h, part.data(), DWORD(part.size()), &count, nullptr))
                throw std::runtime_error("Cannot read Research worker");
            if (!count) break;
            hash.addData(QByteArrayView(part.data(), count));
        }
        if (hash.result().toHex() != digest)
            throw std::runtime_error("Research worker hash mismatch");
    }
};

bool sameKey(const QByteArray& a, const QByteArray& b) {
    if (a.size() != b.size() || a.isEmpty()) return false;
    unsigned difference = 0;
    for (qsizetype i = 0; i < a.size(); ++i) difference |= static_cast<uchar>(a[i] ^ b[i]);
    return difference == 0;
}
}

ResearchJob::ResearchJob(QObject* parent) : QObject(parent) {
    timer.setSingleShot(true);
    connect(&response, &QFutureWatcher<QJsonObject>::finished, this, [this] {
        if (terminal || !error.isEmpty()) return;
        waiting = false;
        try {
            if (response.isCanceled()) throw std::runtime_error("Research read cancelled");
            send(response.result());
        } catch (...) { stop("Research parent read failed"); }
    });
    connect(&timer, &QTimer::timeout, this, [this] { stop("timedOut"); });
    connect(&process, &QProcess::readyReadStandardOutput, this, [this] { receive(); });
    connect(&process, &QProcess::errorOccurred, this, [this](QProcess::ProcessError) {
        stop("Research child process failed");
    });
    connect(&process, &QProcess::finished, this, [this](int code, QProcess::ExitStatus status) {
        if (terminal) return;
        receive();
        if (error.isEmpty() && (code != 0 || status != QProcess::NormalExit || !buffer.isEmpty() || result.isEmpty()))
            error = "Incomplete or failed Research worker";
        finish();
    });
}

ResearchJob::~ResearchJob() {
    disconnect(&process, nullptr, this, nullptr);
    if (process.state() != QProcess::NotRunning) {
        process.kill();
        process.waitForFinished(3000);
    }
}

void ResearchJob::start(const QString& executable, const QByteArray& digest, QJsonObject inputs,
                        Read callback, Finished done, int timeoutMs) {
    if (started || !done) throw std::logic_error("Expected a new Research job and completion");
    started = true;
    finished = std::move(done);
    try {
        const auto request = inputs.value("request").toObject();
        const auto mode = request.value("mode").toString();
        compatibility = mode == "compatibility";
        if ((!compatibility && mode != "saved" && mode != "project" && mode != "observe" && mode != "downloads" && mode != "generators") ||
            inputs.contains("endpoint") || timeoutMs <= 0)
            throw std::runtime_error("Invalid Research job");
        if (compatibility) {
            schema = "skyrim-autotest/compatibility/1";
            if (request.contains("profile")) {
                if (request.value("profile").toString().isEmpty()) throw std::runtime_error("Expected a profile name");
                expectedProfiles.append(request.value("profile"));
            } else if (inputs.value("previous").isObject()) {
                const auto rows = inputs.value("previous").toObject().value("profiles").toArray();
                if (rows.isEmpty()) throw std::runtime_error("Expected saved profiles");
                for (const auto& row : rows) expectedProfiles.append(row.toObject().value("profile"));
            }
        } else schema = "mo2-bridge/" + (mode == "observe" ? QString("observed") : mode) + "/1";
        if (mode == "observe") {
            if (!callback) throw std::runtime_error("Missing Research parent reader");
            read = std::move(callback);
            std::array<quint32, 8> words;
            auto random = QRandomGenerator::system();
            random->fillRange(words.data(), words.size());
            accessKey = QByteArray(reinterpret_cast<const char*>(words.data()), sizeof(words)).toHex();
            // This identifier only binds the private pipe, it opens no network port.
            port = random->bounded(1, 65536);
            inputs.insert("endpoint", QJsonObject{{"port", port}, {"token", QString::fromLatin1(accessKey)}});
        }
        Image image(executable, digest);
        auto env = QProcessEnvironment::systemEnvironment();
        const auto dir = QCoreApplication::applicationDirPath();
        std::array<wchar_t, 32768> module;
        const auto size = GetModuleFileNameW(GetModuleHandleW(L"Qt6Core.dll"), module.data(), DWORD(module.size()));
        if (!size || size >= module.size()) throw std::runtime_error("Cannot locate host Qt runtime");
        const auto qt = QFileInfo(QString::fromWCharArray(module.data(), size)).absolutePath();
        env.insert("PATH", QDir::toNativeSeparators(qt + ";" + dir) + ";" + env.value("SystemRoot") + "\\System32");
        process.setProcessEnvironment(env);
        process.setWorkingDirectory(dir);
        process.setStandardErrorFile(QProcess::nullDevice());
        process.setCreateProcessArgumentsModifier([](QProcess::CreateProcessArguments* args) {
            args->flags |= CREATE_NO_WINDOW;
        });
        timer.start(timeoutMs);
        process.start(executable, QStringList{});
        if (!terminal && error.isEmpty()) send(inputs);
    } catch (const std::exception& ex) {
        stop(QString::fromUtf8(ex.what()));
    }
}

void ResearchJob::send(const QJsonObject& message) {
    const auto data = QJsonDocument(message).toJson(QJsonDocument::Compact) + '\n';
    if (data.size() > frameLimit || process.write(data) != data.size())
        throw std::runtime_error("Oversized or failed Research message");
}

void ResearchJob::handle(const QJsonObject& message) {
    if (waiting) throw std::runtime_error("Overlapping Research reads");
    if (!result.isEmpty()) throw std::runtime_error("Unexpected data after final Research result");
    if (message.size() == 1 && message.value("error").isString())
        throw std::runtime_error(("Research failed: " + message.value("error").toString().left(512)).toStdString());
    if (compatibility && message.size() == 1 && message.value("profile").isObject()) {
        const auto row = message.value("profile").toObject();
        const auto name = row.value("profile").toString();
        if (name.isEmpty() || received.contains(name) || !row.value("findings").isArray() ||
            !row.value("observed").isObject() || !row.value("counts").isObject() || !row.value("generators").isObject() ||
            (!expectedProfiles.isEmpty() && (names.size() >= expectedProfiles.size() || expectedProfiles.at(names.size()) != name)))
            throw std::runtime_error("Invalid or unexpected compatibility profile");
        received.insert(name);
        names.append(name);
        fragments.append(row);
        return;
    }
    if (message.size() == 1 && message.value("result").isObject()) {
        auto report = message.value("result").toObject();
        if (report.value("schema") != schema || !report.value(compatibility ? "readComplete" : "complete").isBool())
            throw std::runtime_error("Unexpected Research schema");
        if (compatibility) {
            if (names.isEmpty() || names != report.value("profiles").toArray() ||
                (!expectedProfiles.isEmpty() && names != expectedProfiles) || report.value("source") != "saved" ||
                report.value("liveVerified") != false || !report.value("recommendations").isObject() ||
                !report.value("projectionIssues").isArray())
                throw std::runtime_error("Incomplete or unordered compatibility report");
            report.insert("profiles", fragments);
        }
        result = report;
        return;
    }
    const auto route = message.value("read").toString();
    const auto body = message.value("body");
    const bool allowed = (body.isNull() && (route == "session" || route == "events" || route == "ping" ||
                                           route.startsWith("snapshot?"))) ||
                         (body.isObject() && (route == "vfs/lookup" || route == "vfs/verify"));
    if (!read || !allowed || message.size() != 4 || message.value("port").toInt() != port ||
        !sameKey(accessKey, message.value("key").toString().toLatin1()))
        throw std::runtime_error("Unexpected Research request");
    waiting = true;
    response.setFuture(read(route, body));
}

void ResearchJob::receive() {
    if (terminal || !error.isEmpty()) return;
    try {
        const auto bytes = process.readAllStandardOutput();
        if (compatibility && (totalBytes += bytes.size()) > compatibilityLimit)
            throw std::runtime_error("Compatibility report exceeds 64 MiB. Select one profile.");
        buffer += bytes;
        qsizetype end;
        while ((end = buffer.indexOf('\n')) >= 0) {
            if (end >= frameLimit) throw std::runtime_error("Oversized Research message");
            const auto doc = QJsonDocument::fromJson(buffer.left(end));
            if (!doc.isObject()) throw std::runtime_error("Invalid Research JSON");
            buffer.remove(0, end + 1);
            handle(doc.object());
        }
        if (buffer.size() >= frameLimit) throw std::runtime_error("Oversized Research message");
    } catch (const std::exception& ex) {
        stop(QString::fromUtf8(ex.what()));
    }
}

void ResearchJob::stop(const QString& reason) {
    if (terminal) return;
    if (error.isEmpty()) error = reason;
    if (waiting) response.cancel();
    timer.stop();
    if (process.state() == QProcess::NotRunning) finish();
    else process.kill();
}

void ResearchJob::cancel() { if (started) stop("cancelled"); }

void ResearchJob::finish() {
    if (terminal) return;
    terminal = true;
    timer.stop();
    if (!error.isEmpty()) result = {};
    accessKey.clear();
    fragments = {};
    names = {};
    expectedProfiles = {};
    received.clear();
    read = {};
    QTimer::singleShot(0, this, [this] {
        auto done = std::move(finished);
        done(result, error);
    });
}
}
