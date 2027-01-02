#include "process_tree.h"
#include <QDir>
#include <QFileInfo>
#include <array>
#include <windows.h>
#include <tlhelp32.h>

namespace bridge::process {
namespace {
qint64 ticks(const FILETIME& time) { return (qint64(time.dwHighDateTime) << 32) | time.dwLowDateTime; }
void close(void* handle) { CloseHandle(handle); }
}
bool snapshot(Table& result) {
    result.clear();
    const auto snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snap == INVALID_HANDLE_VALUE) return false;
    std::unique_ptr<void, decltype(&close)> resource(snap, close);
    PROCESSENTRY32W item{};
    item.dwSize = sizeof item;
    for (BOOL valid = Process32FirstW(snap, &item); valid; valid = Process32NextW(snap, &item))
        result.insert(item.th32ProcessID, {item.th32ParentProcessID, QString::fromWCharArray(item.szExeFile).toLower()});
    return GetLastError() == ERROR_NO_MORE_FILES;
}

bool Identity::same(const Identity& other) const {
    return known() && pid == other.pid && born == other.born && path.compare(other.path, Qt::CaseInsensitive) == 0;
}
QJsonObject Identity::json() const {
    return {{"pid", qint64(pid)}, {"creationTime", born}, {"creationTimeText", QString::number(born)}, {"path", path},
            {"exitTime", exited ? QJsonValue(exited) : QJsonValue::Null}};
}
Reference Reference::accept(void* raw) {
    if (!raw || raw == INVALID_HANDLE_VALUE) return {};
    const auto pid = GetProcessId(raw);
    if (!pid) return {}; // an unverified value is not ours to close
    Reference pin;
    pin.handle.reset(raw, close);
    if (pid == GetCurrentProcessId()) return {};
    pin.identity.pid = pid;
    pin.identity = pin.observe();
    if (!pin.identity.pid) pin.identity.pid = pid;
    return pin;
}
Identity Reference::observe() const {
    const auto h = handle.get();
    if (!h || GetProcessId(h) != identity.pid) return {};
    FILETIME born{}, exited{}, kernel{}, user{};
    const auto ended = alive() == false;
    if (!GetProcessTimes(h, &born, &exited, &kernel, &user)) return {};
    std::array<wchar_t, 32768> data;
    DWORD size = DWORD(data.size());
    const auto path = QueryFullProcessImageNameW(h, 0, data.data(), &size) ?
        QString::fromWCharArray(data.data(), size) : identity.path;
    return {identity.pid, ticks(born), ended ? ticks(exited) : 0, path};
}
QJsonValue Reference::alive() const {
    if (!handle) return QJsonValue::Null;
    switch (WaitForSingleObject(handle.get(), 0)) {
    case WAIT_TIMEOUT: return true;
    case WAIT_OBJECT_0: return false;
    default: return QJsonValue::Null;
    }
}
QJsonValue Reference::exitCode() const {
    DWORD code = 0;
    if (alive() == false && GetExitCodeProcess(handle.get(), &code)) return qint64(code);
    return QJsonValue::Null;
}
QJsonValue Reference::card(bool linked) const {
    if (!identity.known()) return QJsonValue::Null;
    const auto running = alive();
    const auto seen = running == false ? observe() : identity;
    if (!seen.same(identity)) return QJsonValue::Null;
    auto out = seen.json();
    out.insert("role", role);
    out.insert("alive", running);
    out.insert("exit", running == false ? exitCode() : QJsonValue::Null);
    if (parent) out.insert("parentPid", qint64(parent));
    if (linked) out.insert("evidence", parent ? "parentChain" : "startApplicationHandle");
    return out;
}
bool Reference::liveIdentity() const { return identity.same(observe()) && alive() == true; }

QSet<quint32> candidates(const Table& rows, const Identities& anchors, const Family& family) {
    QSet<quint32> result;
    for (auto it = rows.begin(); it != rows.end(); ++it) {
        if (!family.contains(it->name) || anchors.contains(it.key())) continue;
        auto pid = it.key();
        QSet<quint32> chain;
        while (pid && rows.contains(pid) && !anchors.contains(pid) && !chain.contains(pid)) {
            chain.insert(pid);
            pid = rows.value(pid).parent;
        }
        if (anchors.contains(pid)) result.unite(chain);
    }
    return result;
}
QList<quint32> verify(const Table& rows, Identities anchors, const Identities& children) {
    // Walk once from all retained parents. A missing or reused intermediate
    // must invalidate the entire path below it.
    QMultiMap<quint32, quint32> edges;
    for (auto it = children.begin(); it != children.end(); ++it)
        if (rows.contains(it.key())) edges.insert(rows.value(it.key()).parent, it.key());
    QList<quint32> queue = anchors.keys(), verified;
    while (!queue.isEmpty()) {
        const auto pid = queue.takeFirst();
        const auto parent = anchors.value(pid);
        const auto descendants = edges.values(pid);
        for (const auto childPid : descendants) {
            const auto child = children.value(childPid);
            if (anchors.contains(childPid) || !parent.known() || !child.known() || child.pid != childPid ||
                child.born < parent.born || (parent.exited && child.born > parent.exited) ||
                QFileInfo(child.path).fileName().toLower() != rows.value(childPid).name) continue;
            anchors.insert(childPid, child);
            verified.append(childPid);
            queue.append(childPid);
        }
    }
    return verified;
}
QList<Reference> discover(const QList<Reference>& parents, const Family& family, int limit) {
    if (family.isEmpty() || limit <= 0) return {};
    Identities anchors;
    for (const auto& parent : parents)
        if (parent.identity.known()) anchors.insert(parent.identity.pid, parent.identity);
    Table rows;
    if (anchors.isEmpty() || !snapshot(rows)) return {};
    const auto ids = candidates(rows, anchors, family);
    if (ids.isEmpty()) return {};
    ProcessMap pending;
    for (auto pid : ids) {
        auto pin = Reference::accept(OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, FALSE, pid));
        if (pin.identity.known()) pending.insert(pid, std::move(pin));
    }
    // Only trust ancestry sampled again with the process handles pinned.
    if (pending.isEmpty() || !snapshot(rows)) return {};
    anchors.clear();
    for (const auto& parent : parents) {
        const auto observed = parent.observe();
        if (observed.same(parent.identity)) anchors.insert(observed.pid, observed);
    }
    Identities sampled;
    for (auto it = pending.begin(); it != pending.end(); ++it) {
        const auto observed = it->observe();
        if (observed.same(it->identity)) sampled.insert(it.key(), observed);
    }
    QList<Reference> result;
    for (const auto pid : verify(rows, anchors, sampled)) {
        const auto edge = rows.value(pid);
        if (!family.contains(edge.name)) continue;
        const auto path = family.value(edge.name);
        auto ref = pending.value(pid);
        if (!path.isEmpty() && path.compare(ref.identity.path, Qt::CaseInsensitive)) continue;
        ref.parent = edge.parent;
        result.append(ref);
        if (result.size() >= limit) break;
    }
    return result;
}
}
