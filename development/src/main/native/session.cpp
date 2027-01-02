#include "session.h"
#include "request_values.h"
#include "local_input.h"
#include <QFileInfo>
#include <QtConcurrent/QtConcurrentRun>
#include <QCoreApplication>
#include <QDir>
#include <QUrlQuery>
#include "process_clock.h"

namespace bridge {
using http::Reply;

QString one(const QJsonObject& query, const QString& key, const QString& fallback) {
    auto value = query.value(key);
    if (value.isArray()) value = value.toArray().at(0);
    return value.toString(fallback);
}

QJsonObject parameters(const QJsonObject& query) {
    QJsonObject result;
    for (auto it = query.begin(); it != query.end(); ++it) result.insert(it.key(), one(query, it.key()));
    return result;
}

void Events::hook(const QString& name, bool active) {
    QMutexLocker guard(&lock);
    hooks.insert(name, active);
}

void Events::add(const QString& type, const QStringList& names, const QJsonObject& downloads) {
    QMutexLocker guard(&lock);
    QJsonObject entry{{"sequence", ++cursor}, {"type", type}};
    if (!downloads.isEmpty()) entry.insert("downloadActivity", downloads);
    else profile = cursor;
    if (!names.isEmpty()) {
        entry.insert("count", names.size());
        if (names.size() <= 32) entry.insert("names", QJsonArray::fromStringList(names));
    }
    if (records.size() == 256) records.removeFirst();
    records.append(entry);
}

qint64 Events::profileCursor() const {
    QMutexLocker guard(&lock);
    return profile;
}

QJsonObject Events::read(const QString& boot, const QJsonObject& query) const {
    QMutexLocker guard(&lock);
    bool valid = true;
    const auto after = query.contains("after") ? one(query, "after").toLongLong(&valid) : cursor;
    if (!valid || after < 0) throw std::invalid_argument("Expected after >= 0");
    const bool lost = one(query, "serverBootId", boot) != boot || after < cursor - records.size() || after > cursor;
    QJsonArray entries;
    if (!lost)
        for (auto i = records.size() - (cursor - after); i < records.size(); ++i) entries.append(records.at(i));
    return {{"serverBootId", boot}, {"cursor", cursor}, {"profileCursor", profile}, {"lost", lost},
            {"events", entries}, {"hooks", hooks}};
}

Session::Session(SessionOptions opts, Host bindings, MutationGate& gate, Events& changes, QObject* parent)
    : QObject(parent), options(std::move(opts)), host(std::move(bindings)), mutations(gate), events(changes),
      jobs(*this, options.boot, options.messages, options.maxJobs),
      operations(options.boot, options.messages, options.maxOperations, options.waitMs, options.maxStages),
      api(options.instance, options.boot, options.directory, options.version, options.messages,
          [this](const auto& body) { return boundary(body); },
          [this](const auto& route, const auto& body) { return privateRead(route, body); }, this) {}

quint16 Session::start(http::Settings settings, quint16 firstPort, int attempts) {
    if (server.port() || options.boot.isEmpty() || options.instance.isEmpty() || options.profiles.isEmpty()) return 0;
    using enum http::Access;
    settings.messages = options.messages;
    settings.get = {{"/session", Research}, {"/ping", Research}, {"/events", Research}, {"/operations", Full},
                    {"/research/status", Research}};
    settings.post = {{"/research/start", Research}, {"/research/cancel", Research}};
    if (host.activeLaunch) settings.get.insert("/launch/status", Full);
    if (!options.docs.isEmpty()) settings.get.insert("/help", Research);
    if (host.closeWindow && host.canClose && host.refreshDownloads && host.activity)
        settings.post.insert("/window", Full);
    if (host.read) {
        settings.get.insert("/snapshot", Research);
        settings.post.insert("/vfs/lookup", Research);
        settings.post.insert("/vfs/verify", Research);
        settings.get.insert(host.queries);
        settings.post.insert(host.fresh);
    }
    if (host.write) {
        for (auto entry = host.changes.cbegin(); entry != host.changes.cend(); ++entry) {
            if (settings.post.contains(entry.key())) throw std::invalid_argument("Duplicate change route");
            settings.post.insert(entry.key(), Full);
        }
    }
    observerEnabled = !settings.observerToken.isEmpty();
    researchEnabled = !settings.researchToken.isEmpty();
    researchRoutes = {};
    for (const auto& path : settings.get.keys()) if (settings.get.value(path) == Research) researchRoutes.append("GET " + path);
    for (const auto& path : settings.post.keys()) if (settings.post.value(path) == Research) researchRoutes.append("POST " + path);
    settings.dispatch = [this](const auto& request) { return dispatch(request); };
    return server.start(std::move(settings), firstPort, attempts);
}

Session::~Session() { stop(); }
void Session::stop() {
    stopping = true;
    releaseClose();
    server.stop();
    jobs.close();
    api.close();
}

QJsonObject Session::session(const QJsonObject& ping) const {
    const auto current = mutations.current();
    const bool vfs = host.read && options.pathLimit > 0;
    auto caps = options.capabilities;
    caps.insert("observerAccess", observerEnabled);
    if (host.activeLaunch) {
        caps.insert("launchBinding", "lease-process/1");
        caps.insert("launchStatus", "bound-launch/1");
    }
    if (!options.docs.isEmpty()) {
        caps.insert("apiHelp", "/help");
        caps.insert("agentHelp", "/help?topic=agents");
    }
    if (host.activity) caps.insert("downloadActivity", "mo2-download-state/1");
    if (host.closeWindow && host.canClose && host.refreshDownloads && host.activity) {
        caps.insert("guardedMO2Close", true);
        caps.insert("mo2CloseDeferral", "mo2-close-deferral/1");
    }
    const QJsonObject builtIn{{"pendingRetryImmediate", true}, {"mutationExclusion", "bridge-host-lifetime"},
        {"sessionPing", true}, {"operationLookup", "route-operation/1"}, {"research", api.capabilities()}, {"researchAccess", researchEnabled},
        {"researchRoutes", researchRoutes}, {"vfsBatchVerification", vfs}, {"vfsBatchPathLimit", vfs ? options.pathLimit : 0},
        {"expectedTargets", QJsonArray{"expectedServerBootId", "expectedInstance", "expectedProfile"}},
        {"snapshotAtomic", false}, {"externalWritersTracked", false}};
    for (auto it = builtIn.begin(); it != builtIn.end(); ++it) caps.insert(it.key(), it.value());
    QJsonObject result{{"serverBootId", options.boot}, {"instanceId", options.instance},
        {"mo2Pid", QCoreApplication::applicationPid()}, {"bridgeVersion", options.version},
        {"bridgeBuildSha256", options.build}, {"profilesPath", options.profiles}, {"protocolVersion", 1},
        {"capabilities", caps}, {"mutation", current}, {"mo2ClosePending", current.toObject().value("op") == "mo2Close"}};
    const auto birth = process::currentBirth();
    result.insert("mo2CreationTimeText", birth ? QJsonValue(QString::number(birth)) : QJsonValue(QJsonValue::Null));
    if (!ping.isEmpty()) result.insert("ping", ping);
    return result;
}

QJsonObject Session::history(const QJsonObject& query) const {
    auto reply = events.read(options.boot, query);
    reply.insert("mutation", mutations.observation());
    if (host.activity) reply.insert("downloadActivity", host.activity());
    return reply;
}

void Session::expected(const QJsonObject& body, const QString& profile) const {
    const QJsonObject target{{"expectedInstance", options.instance}, {"expectedServerBootId", options.boot},
                             {"expectedProfile", profile}};
    for (const auto& key : {"expectedServerBootId", "expectedInstance", "expectedProfile"}) {
        const auto supplied = body.value(key);
        if (!supplied.isUndefined() && !supplied.isNull() && supplied != target.value(key))
            throw std::invalid_argument(options.messages("err.expectedMismatch",
                {{"field", key}, {"actual", target.value(key).toString()}}).toStdString());
    }
}

ResearchBoundary Session::boundary(const QJsonObject& body) const {
    const auto profile = host.profile();
    expected(body, profile);
    const auto generation = mutations.readable();
    if (!generation) throw std::invalid_argument("Bridge mutation active");
    const auto roots = host.roots(body.value("mode").toString());
    if (QDir::fromNativeSeparators(roots.value("profiles").toString()).compare(
            QDir::fromNativeSeparators(options.profiles), Qt::CaseInsensitive))
        throw std::invalid_argument("MO2 profiles root changed. Restart Bridge.");
    return {profile, roots, *generation, events.profileCursor()};
}

QFuture<QJsonObject> Session::nativeRead(QString path, QJsonObject args) {
    if (!host.read) throw std::invalid_argument("Organizer reads unavailable");
    if (path == "/procs" || path == "/windows" || path == "/windows/modals") {
        expected(args, host.profile());
        // The launch is registered on the Qt thread, after the HTTP thread
        // has reserved the mutation. Let observers inspect the process list in
        // this interval without permitting a window action or another launch.
        const auto state = mutations.current().toObject();
        const auto operation = state.value("op");
        if (path == "/procs" && (operation == "run" || operation == "fileWatchdogSort") &&
            state.value("serverBootId") == options.boot) {
            return host.read(path, args).then([state](QJsonObject snapshot) {
                snapshot.insert("mutation", state);
                return snapshot;
            });
        }
        if (!mutations.readable(options.boot)) throw std::invalid_argument("Bridge mutation active");
        return host.read(path, args);
    }
    const auto returning = mutations.current().toObject().value("op");
    if (path == "/environment" && (returning == "environmentFinish" || returning == "fileWatchdogSort")) {
        expected(args, host.profile());
        return host.read(path, args);
    }
    const auto before = boundary(args);
    if (path == "/runtime/dll") {
        const auto member = args.value("path").toString().replace('\\', '/');
        if (!member.startsWith("skse/plugins/", Qt::CaseInsensitive) || !member.endsWith(".dll", Qt::CaseInsensitive))
            throw std::invalid_argument("Expected SKSE/Plugins/*.dll");
        args.insert("paths", QJsonArray{member});
    }
    if (path.startsWith("/vfs/") || path == "/analyze/paths" || path == "/runtime/dll" ||
        (path == "/mods/preview" && args.contains("paths"))) {
        requestedPaths(args.value("paths").toArray(), options.messages, options.pathLimit);
        args.insert("expectedInstance", options.instance);
        args.insert("expectedProfile", before.profile);
        args.insert("expectedServerBootId", options.boot);
    }
    return host.read(path, args).then(this, [this, before](QJsonObject value) {
        if (boundary({}) != before) throw std::invalid_argument("Profile or Bridge state changed");
        return value;
    });
}

QFuture<QJsonObject> Session::privateRead(const QString& route, const QJsonValue& body) {
    if (body.isNull()) {
        if (route == "session") return QtFuture::makeReadyValueFuture(session());
        if (route == "events") return QtFuture::makeReadyValueFuture(history({}));
        if (route == "ping") return QtFuture::makeReadyValueFuture(host.ping());
        if (route.startsWith("snapshot?")) {
            const QUrlQuery query(QString(route.mid(9)).replace('+', ' '));
            QJsonObject target;
            for (const auto& item : query.queryItems(QUrl::FullyDecoded)) target.insert(item.first, item.second);
            return nativeRead("/snapshot", target);
        }
    } else if (body.isObject() && (route == "vfs/lookup" || route == "vfs/verify"))
        return nativeRead("/" + route, body.toObject());
    throw std::invalid_argument("Unexpected Research read");
}

// Queue observers may check only their current leased launch. Never expose
// the general operation result, arguments, paths to resources or history.
QFuture<Reply> Session::launchStatus(const QJsonObject& args) {
    const auto profile = one(args, "expectedProfile"), lease = one(args, "leaseId"), key = one(args, "operationId");
    if (args.size() != 5 || profile.isEmpty() || lease.isEmpty() || key.isEmpty() || key.toUcs4().size() > 200 ||
        one(args, "expectedInstance") != options.instance || one(args, "expectedServerBootId") != options.boot)
        throw std::invalid_argument("Expected a bound launch query");
    for (auto it = args.begin(); it != args.end(); ++it)
        if (it.value().toArray().size() != 1) throw std::invalid_argument("Repeated launch selector");
    return jobs.submit([this, key, lease, profile] {
        const auto row = operations.lookup("/run", key).payload.toObject();
        const auto source = row.value("launch").toObject();
        const auto record = row.value("id").toString();
        if (stopping || record.isEmpty() || row.value("state") != "succeeded" ||
            row.value("terminal") != true || source.value("operationRecordId") != record ||
            source.value("leaseId") != lease || source.value("profile") != profile ||
            source.value("instanceId") != options.instance || source.value("serverBootId") != options.boot ||
            !host.activeLaunch(lease, profile, record))
            return Reply{404, QJsonObject{{"code", "launchNotObserved"}}};
        QJsonObject result, launch;
        for (const auto* name : {"id","operationId","route","callerRunId","state","terminal","serverBootId"})
            result.insert(name, row.value(name));
        for (const auto* name : {"operationRecordId","operationId","callerRunId","key","leaseId","profile",
                                 "instanceId","serverBootId","process","gameChildren","skseLoaders","gameAlive"})
            launch.insert(name, source.value(name));
        result.insert("launch", launch);
        return Reply{200, result};
    }, options.pingMs);
}

QFuture<Reply> Session::dispatch(const http::Request& request) {
    const auto& path = request.path;
    const auto& args = request.args;
    try {
        if (path == "/launch/status" && host.activeLaunch) return launchStatus(args);
        if (path == "/operations") {
            for (auto it = args.begin(); it != args.end(); ++it)
                if (it.value().toArray().size() != 1)
                    throw std::invalid_argument("Expected one value for each operation selector");
            if (args.size() == 1 && args.contains("jobId")) return ready(jobs.status(one(args, "jobId")));
            if (args.size() == 1 && args.contains("id")) return ready(operations.status(one(args, "id")));
            const auto route = one(args, "route"), key = one(args, "operationId");
            if (args.size() != 4 || one(args, "expectedInstance") != options.instance ||
                one(args, "expectedServerBootId") != options.boot || key.isEmpty() || key.toUcs4().size() > 200 ||
                (!host.changes.contains(route) && !(route == "/window" && host.closeWindow)))
                throw std::invalid_argument("Expected bound route and operationId, or one id or jobId");
            return ready(operations.lookup(route, key));
        }
        if (path == "/session" || path == "/ping") {
            const auto include = one(args, "include");
            if (path == "/session" && include.isEmpty()) return ready({200, session()});
            if (path == "/session" && include != "ping") throw std::invalid_argument("Supported session include: ping");
            return jobs.submit([this, path] {
                auto ping = host.ping();
                ping.insert("researchActive", api.running());
                return Reply{200, path == "/ping" ? ping : session(ping)};
            }, options.pingMs);
        }
        if (path == "/events") return ready({200, history(args)});
        const bool preview = request.post && host.changes.contains(path) &&
                             (path == "/plugins/order" || path == "/plugins/state") &&
                             !input::flag(args, "apply", options.messages);
        if (request.post && host.write && host.changes.contains(path) && !preview)
            return operations.invoke(request, [&](const Record& record) { return change(request, record); });
        if (path == "/window") return operations.invoke(request, [&](const Record& record) {
            return jobs.submit([this, args, record] {
                if (!args.contains("target") && host.windowAction) {
                    if (stopping || !mutations.readable(options.boot)) throw std::invalid_argument("Bridge mutation active");
                    expected(args, host.profile());
                    return Reply{200, host.windowAction(args)};
                }
                return closeWindow(args, record);
            }, options.uiMs, record);
        });
        // Static guides have no dependency on the current profile or the
        // organizer. Never derive a filename from HTTP input.
        if (path == "/help" && !options.docs.isEmpty()) {
            const auto topics = args.value("topic").toArray();
            if (!args.isEmpty() && (args.size() != 1 || topics.size() != 1 ||
                                    (topics.first() != "api" && topics.first() != "agents")))
                throw std::invalid_argument("Choose one help topic, api or agents");
            const bool agents = topics.contains("agents");
            const auto directory = QFileInfo(options.docs).absolutePath();
            return jobs.submitAsync([directory, version = options.version, agents] {
                return QtConcurrent::run([directory, version, agents] {
                    const auto file = research::childPath(research::localPath(directory), agents ? "AGENTS.md" : "API.md");
                    const auto doc = research::readRequired(file, 1 << 20);
                    const QByteArray heading = agents ? QByteArray("# MO2 API Bridge guide for AI agents\n") :
                        "# MO2 API Bridge " + version.toUtf8() + "\n";
                    if (!doc.isValidUtf8() || !doc.startsWith(heading))
                        throw std::runtime_error("Missing or incompatible Bridge guide");
                    return Reply{200, QJsonObject{{"version", version}, {"markdown", QString::fromUtf8(doc)}}};
                });
            }, options.uiMs);
        }
        if (path == "/research/status") return ready({200, api.status(args)});
        if (path == "/research/start" || path == "/research/cancel") {
            return jobs.submit([this, path, args] {
                return Reply{200, path == "/research/start" ? api.start(args) : api.cancel(args)};
            }, options.uiMs);
        }
        if (path == "/snapshot" || path == "/vfs/verify" || path == "/vfs/lookup" ||
            preview || host.queries.contains(path) || host.fresh.contains(path)) {
            if (!request.post && path == "/environment") {
                for (auto key : {"sourceProfile", "resources", "saves", "launchOperationId", "devbench", "leaseId",
                                 "checkProbe", "expectedInstance", "expectedServerBootId", "expectedProfile"})
                    if (args.contains(key) && args.value(key).toArray().size() != 1)
                        throw std::invalid_argument("Expected one value for each environment query parameter");
            }
            auto input = request.post ? args : parameters(args);
            if (!request.post && (path == "/mods" || path == "/plugins") && args.contains("name"))
                input.insert("name", args.value("name"));
            if (!request.post && path == "/updates" && args.contains("mod"))
                input.insert("mod", args.value("mod"));
            return jobs.submitAsync([this, path, input] {
                return nativeRead(path, input)
                    .then([](const QJsonObject& data) { return Reply{200, data}; });
            }, options.uiMs);
        }
    } catch (const std::invalid_argument& e) {
        return ready(Reply::error(400, QString::fromUtf8(e.what()), "badRequest"));
    }
    return ready(Reply::error(404, options.messages("err.noRoute")));
}
}
