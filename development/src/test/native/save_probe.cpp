#include "environment_host.h"
#include "guarded_file.h"
#include "text.h"
#include <QCoreApplication>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QJsonDocument>
#include <QTemporaryDir>
#include <iostream>
#include <windows.h>

namespace {
using namespace bridge;
using namespace bridge::environment;

void check(bool ok, const char* reason) {
    if (!ok) throw std::runtime_error(reason);
}
int refused = 0;
template<class F> void reject(F run) {
    try { run(); }
    catch (const std::exception&) { ++refused; return; }
    throw std::logic_error("Unexpected acceptance at negative case " + std::to_string(refused + 1));
}
void write(const QString& path, const QByteArray& bytes) {
    QFile file(path);
    check(file.open(QIODevice::NewOnly | QIODevice::WriteOnly) && file.write(bytes) == bytes.size(), "test file");
}
void hardlink(const QString& existing, const QString& link) {
    check(CreateHardLinkW(reinterpret_cast<LPCWSTR>(link.utf16()), reinterpret_cast<LPCWSTR>(existing.utf16()), nullptr),
          "fixture hard link");
}

const QString stem = "Bridge_001-Test";
const QByteArray ess(777777, 'X'), skse("SKSE\0data", 9);
const QJsonObject fixture{{"saveStem", stem}, {"essSha256", research::sha256(ess)},
                          {"skseSha256", research::sha256(skse)}};

Options request(const QJsonValue& value = fixture, bool restore = false) {
    Change change;
    change.instance = "instance";
    change.boot = "boot";
    change.profile = "previous";
    change.route = restore ? "/environment/restore" : "/environment/prepare";
    change.args = {{"expectedInstance", change.instance}, {"expectedServerBootId", change.boot},
        {"expectedProfile", change.profile}, {"operationId","op"}, {"leaseId",QString(32, 'a')}, {RiskKey,RiskValue}};
    if (!restore) {
        change.args.insert("testProfile", "Autotest-20261231-230100-a012ef");
        change.args.insert("sourceProfile", "Источник");
        change.args.insert("runtime", "se");
    }
    if (!value.isUndefined()) change.args.insert("saveFixture", value);
    return parse(change, 256);
}

void formats() {
    check(!request(QJsonValue::Undefined).fixture && !request(QJsonValue::Undefined, true).fixture, "unexpected pair");
    reject([] { request(fixture, true); });
    reject([] { request(QJsonValue::Null); });
    reject([] { request(false); });
    reject([] { request(QJsonArray{fixture}); });
    for (const auto& key : fixture.keys()) {
        auto payload = fixture;
        payload.remove(key);
        reject([&] { request(payload); });
        payload.insert(key, 42);
        reject([&] { request(payload); });
    }
    for (const auto* key : {"source", "path", "localDirectory", "fixture_dir", "staged_plugins"}) {
        auto payload = fixture;
        payload.insert(key, "Other");
        reject([&] { request(payload); });
    }
    for (const auto* name : {"", ".", "..", "NUL", "com1", "a.b", "a/b", "a\\b", "a:b", "a\n", "x ", "a&b"}) {
        auto payload = fixture;
        payload.insert("saveStem", name);
        reject([&] { request(payload); });
    }
    auto payload = fixture;
    payload.insert("saveStem", QString(251, 's'));
    reject([&] { request(payload); });
    payload = fixture;
    payload.insert("essSha256", QString(64, 'G'));
    reject([&] { request(payload); });
    payload.insert("essSha256", research::sha256(ess).toUpper());
    check(request(payload).fixture == request().fixture, "hash normalization");
}

void scenario(const QString& runtime, const QString& fault) {
    QTemporaryDir work(QDir::currentPath() + "/fixture-XXXXXX");
    check(work.isValid(), "fixture directory");
    auto options = request();
    auto& lease = options.lease;
    lease.runtime = runtime;
    auto spec = *options.fixture;
    Layout layout;
    layout.profiles = research::localPath(work.path());
    layout.profile = "previous";
    for (const auto& name : {layout.profile, lease.source}) {
        const auto path = join(layout.profiles, name);
        check(QDir().mkpath(join(path, "saves")), "setup profile");
        for (const auto* leaf : {"modlist.txt","plugins.txt","loadorder.txt"}) write(join(path, leaf), "# test\r\n");
    }
    const auto donor = join(profilePath(layout, lease.source), "saves");
    const auto from = join(donor, stem + ".ess");
    const auto companion = join(donor, stem + ".skse");
    const auto sibling = join(donor, "untouched.ess");
    write(from, ess);
    write(sibling, "independent");
    if (fault != "missing") write(companion, skse);
    const auto before = files::stamp(from);
    const auto selected = layout.profile;
    TestProfile profile;
    profile.name = options.target;
    if (lease.virtualVr()) {
        profile.activationHand = true;
        const auto src = join(layout.profiles, "height.ini");
        const QByteArray text = "[VR]\rbOneTimeCalibrationCompleted=1\rfCharacterHeightOffset=+5.50\r";
        write(src, text);
        const auto hash = research::sha256(text);
        const QJsonObject resource{{"kind","vrCalibration"}, {"resourceId","test"}, {"sha256",hash}, {"source",src}};
        const QJsonObject spec{{"resourceId","test"},{"sourceSha256",hash}};
        const QJsonObject config{{"schema",ResourceSchema},{"entries",QJsonArray{resource}}};
        write(join(layout.profiles, "environment-resources.json"), QJsonDocument(config).toJson());
        const auto registry = Registry::load(layout.profiles);
        profile.calibration = Calibration::read(registry, spec);
        check(profile.calibration->settings().value("fCharacterHeightOffset") == "+5.50", "calibration changed precision");
        registry.recheck();
        const auto alias = join(layout.profiles, "height-alias.ini");
        hardlink(src, alias);
        reject([&] { profile.calibration->checkSource(); });
        check(QFile::remove(alias), "cannot remove alias");
        profile.calibration->checkSource();
    }
    profile.create(layout, lease, {});
    const auto height = profile.receipt().value("vrCalibration").toObject();
    check(lease.virtualVr() == !height.isEmpty(), "unexpected calibration evidence");
    if (lease.virtualVr())
        check(height.value("beforePresent") == false && height.value("beforeSha256") == research::sha256("") &&
              height.value("preparedSha256") == research::sha256(readFile(join(profilePath(layout, profile.name),
              "skyrimprefs.ini"))), "missing calibration receipt");
    const auto wand = profile.receipt().value("activationHandStartupFixture").toObject();
    check(lease.virtualVr() == !wand.isEmpty(), "unexpected activation fixture");
    if (lease.virtualVr()) {
        const auto rows = wand.value("files").toArray();
        check(rows.size() == 2 && wand.value("preferencesVerified") == true && wand.value("sourceVerified") == true,
              "missing wand evidence");
        for (const auto& row : rows) {
            const auto entry = row.toObject();
            const auto raw = readFile(join(profilePath(layout, profile.name), entry.value("name").toString()));
            check(entry.value("sourcePresent") == false && entry.value("sourceSha256") == research::sha256("") &&
                  entry.value("preparedSha256") == research::sha256(raw) &&
                  raw.contains("[VRInput]") && raw.contains("bActivateWithBothWands=1"), "missing wand setting");
        }
    }
    const auto path = join(profilePath(layout, profile.name), "saves");
    const auto to = join(path, stem + ".ess");
    const auto other = join(path, stem + ".skse");
    check(research::children(path).isEmpty(), "default inherited a save");
    if (fault == "bad-ess") spec.ess = spec.skse;
    if (fault == "bad-skse") spec.skse = spec.ess;
    if (fault == "linked-source") hardlink(from, join(donor,"alias.ess"));
    if (fault == "collision") write(to, "foreign");
    if (fault == "bad-ess" || fault == "bad-skse" || fault == "missing" || fault == "linked-source" || fault == "collision") {
        reject([&] { profile.stageFixture(layout, spec); });
        if (fault == "collision") {
            check(readFile(to) == "foreign", "existing save overwritten");
            reject([&] { profile.discard(layout); });
        } else {
            check(research::children(path).isEmpty(), "partial pair left behind");
            profile.discard(layout);
        }
        check(files::stamp(from) == before && readFile(from) == ess, "damaged source during refusal");
        return;
    }
    if (fault != "ordinary") profile.stageFixture(layout, spec);
    layout.profile = profile.name;
    profile.verify(layout, lease, true);
    if (fault == "ordinary") {
        check(!profile.receipt().contains("saveFixture"), "ordinary receipt");
        layout.profile = selected;
        profile.discard(layout);
        return;
    }
    check(readFile(to) == ess && readFile(other) == skse && files::stamp(to).id != before.id &&
          files::stamp(to).modified == before.modified, "independent pair and original time");
    auto& pair = *profile.fixture;
    const auto details = profile.receipt().value("saveFixture").toObject();
    check(details.value("localDirectory") == path && details.value("sourceVerified") == true &&
          details.value("copyVerified") == true && details.value("saveStem") == stem, "bad evidence");
    for (int i = 0; i != 2; ++i) {
        pair.audit();
        profile.verify(layout, lease, true);
        profile.noteDispatch();
        profile.verify(layout, lease, false);
    }
    if (fault == "replaced" || fault == "source-changed") {
        const auto victim = fault == "replaced" ? other : companion;
        check(QFile::rename(victim, victim + ".old"), "rename");
        write(victim, skse);
        if (fault == "replaced") check(QFile::remove(victim + ".old"), "remove moved file");
    }
    if (fault == "linked-copy") hardlink(other, join(donor, "alias.skse"));
    if (fault == "new-save") write(join(path, "extra.ess"), "new");
    if (fault == "digest") {
        // Preserve length, write time and identity. A metadata-only check
        // cannot distinguish these bytes.
        const auto stamp = files::stamp(other);
        auto h = CreateFileW(reinterpret_cast<LPCWSTR>(other.utf16()), GENERIC_WRITE, 0, nullptr,
                             OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
        check(h != INVALID_HANDLE_VALUE, "write lock");
        const auto time = FILETIME{DWORD(stamp.modified), DWORD(quint64(stamp.modified) >> 32)};
        DWORD n = 0;
        const auto ok = WriteFile(h, "!", 1, &n, nullptr) && n == 1 && SetFileTime(h, nullptr, nullptr, &time);
        CloseHandle(h);
        check(ok && files::stamp(other) == stamp, "did not preserve metadata");
    }
    if (fault == "locked-setting" || fault == "locked-folder" || fault == "locked-root") {
        layout.profile = selected;
        const auto settings = join(profilePath(layout, profile.name), "settings.ini");
        if (fault == "locked-setting") {
            const auto h = CreateFileW(reinterpret_cast<LPCWSTR>(settings.utf16()), GENERIC_READ, FILE_SHARE_READ,
                                       nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
            check(h != INVALID_HANDLE_VALUE, "lock a profile file");
            reject([&] { profile.discard(layout, pair.claim()); });
            CloseHandle(h);
            check(readFile(to) == ess && readFile(other) == skse, "partial teardown under a locked setting");
            pair.audit();
        } else {
            {
                const research::LocalFolder held(fault == "locked-root" ? profilePath(layout, profile.name) : path);
                reject([&] { profile.discard(layout, pair.claim()); });
            }
            check(profile.exists(), "unexpected release of a held directory");
            check(!QFileInfo::exists(settings), "profile teardown never started");
            if (fault == "locked-root") {
                check(!QFileInfo::exists(path), "saves directory left in locked root");
                write(settings, "late");
                reject([&] { profile.discard(layout, pair.claim()); });
                check(readFile(settings) == "late" && QFile::remove(settings), "late setting removed");
            } else {
                check(research::children(path).isEmpty(), "expected an empty locked directory");
                // A late same-name replacement must never become an owned copy.
                write(to, ess);
                reject([&] { profile.discard(layout, pair.claim()); });
                check(readFile(to) == ess, "replacement removed after partial teardown");
                check(QFile::remove(to), "retire replacement fixture");
            }
        }
        profile.discard(layout, pair.claim());
        check(!profile.exists() && !QFileInfo::exists(path), "retry did not finish cleanup");
    } else if (!fault.isEmpty() && fault != "late") {
        reject([&] { pair.audit(); });
        profile.verify(layout, lease, false);
        layout.profile = selected;
        reject([&] { pair.claim(); });
        reject([&] { profile.discard(layout); });
        check(readFile(to) == ess && QFileInfo(other).exists(), "unverified pair removed");
    } else {
        layout.profile = selected;
        reject([&] { profile.discard(layout); });
        auto locked = pair.claim();
        if (fault == "late") {
            write(join(path, "extra.ess"), "late");
            reject([&] { profile.discard(layout, locked); });
            check(readFile(to) == ess && readFile(other) == skse, "lost a file after a late change");
            check(QFile::remove(join(path, "extra.ess")), "remove late fixture");
        }
        profile.discard(layout, locked);
        check(!QFileInfo::exists(path) && !profile.exists(), "profile was not removed");
    }
    check(files::stamp(from) == before && readFile(from) == ess && readFile(companion) == skse &&
          readFile(sibling) == "independent", "source data changed");
}
}

int main(int argc, char** argv) {
    QCoreApplication app(argc, argv);
    try {
        formats();
        int lifecycles = 0;
        for (const auto* runtime : {"se", "vr-virtual", "vr-hardware"}) {
            for (const auto* fault : {"ordinary", "bad-ess", "bad-skse", "missing", "linked-source", "collision",
                                       "", "source-changed", "replaced", "linked-copy", "new-save", "digest", "late",
                                       "locked-setting", "locked-folder", "locked-root"}) {
                ++lifecycles;
                try { scenario(runtime, fault); }
                catch (...) { std::cerr << runtime << " case '" << fault << "': "; throw; }
            }
        }
        std::cout << "Save pair: three runtimes, " << lifecycles << " profile lifecycles and " << refused << " expected refusals\n";
        return 0;
    } catch (const std::exception& e) { std::cerr << e.what() << '\n'; return 1; }
}
