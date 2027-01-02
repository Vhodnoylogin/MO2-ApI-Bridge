#include <winsock2.h>
#include "http_input.h"
#include <QFutureWatcher>
#include <QSet>
#include <QTimer>
#include <QWinEventNotifier>

namespace bridge::http {
namespace {
// Windows sends FD_CLOSE for a client half-close too. Reading the remaining
// bytes and keeping the write side lets us return a JSON incompleteBody error.
struct Socket final {
    SOCKET fd = INVALID_SOCKET;
    WSAEVENT event = WSA_INVALID_EVENT;
    QWinEventNotifier* watch = nullptr;
    Socket() = default;
    Q_DISABLE_COPY_MOVE(Socket)
    ~Socket() { reset(); }
    void reset() {
        if (watch) watch->setEnabled(false);
        if (fd != INVALID_SOCKET) closesocket(std::exchange(fd, INVALID_SOCKET));
        if (event != WSA_INVALID_EVENT) WSACloseEvent(std::exchange(event, WSA_INVALID_EVENT));
    }
    template<class Read>
    bool listenFor(QObject* owner, long mask, Read ready) {
        event = WSACreateEvent();
        if (!event || WSAEventSelect(fd, event, mask) == SOCKET_ERROR) return false;
        watch = new QWinEventNotifier(event, owner);
        QObject::connect(watch, &QWinEventNotifier::activated, owner, [this, ready] {
            WSANETWORKEVENTS signalsReady{};
            if (fd != INVALID_SOCKET)
                ready(WSAEnumNetworkEvents(fd, event, &signalsReady) == SOCKET_ERROR ? -1 : signalsReady.lNetworkEvents);
        });
        return true;
    }
};

class Client;
class Listener final : public QObject {
    Socket server;
    bool winsock = false;
    void acceptClients(long flags);
public:
    const Settings config;
    QSet<Client*> clients;
    QList<Client*> draining;
    int handlers = 0;
    explicit Listener(Settings settings) : config(std::move(settings)) {}
    ~Listener() override;
    quint16 open(quint16 first, int attempts);
};

class Client final : public QObject {
    Listener& owner;
    Socket socket;
    Input input;
    QTimer timer;
    QByteArray output;
    qsizetype sent = 0;
    enum Phase { Receiving, Waiting, Writing, Draining, Closed } phase = Receiving;
    bool admitted, eof = false;

    void close() {
        if (phase == Closed) return;
        if (phase == Draining) owner.draining.removeOne(this);
        phase = Closed;
        timer.stop();
        socket.reset();
        if (admitted) --owner.handlers;
        owner.clients.remove(this);
        deleteLater();
    }
    void flush() {
        while (sent < output.size()) {
            const int size = int(qMin<qsizetype>(output.size() - sent, 256 * 1024));
            const int wrote = ::send(socket.fd, output.constData() + sent, size, 0);
            if (wrote == SOCKET_ERROR && WSAGetLastError() == WSAEWOULDBLOCK) return;
            if (wrote <= 0) return close();
            sent += wrote;
        }
        output.clear();
        shutdown(socket.fd, SD_SEND);
        if (eof) return close();
        // A client can still be sending its first bytes when the 503 goes out.
        // Closing that socket here can reset it before the peer sees the reply.
        // Keep a bounded FIFO of half-closed sockets, retiring the oldest first.
        if (owner.draining.size() >= owner.config.limits.maxHandlers)
            owner.draining.first()->close();
        owner.draining.append(this);
        if (admitted) {
            --owner.handlers;
            admitted = false;
        }
        phase = Draining;
        timer.start(owner.config.limits.headerMs);
    }
    void respond(const Reply& reply) {
        if (phase == Closed) return;
        phase = Writing;
        output = response(reply, input.access());
        timer.start(owner.config.limits.bodyMs);
        flush();
    }
    void failed() {
        respond(Reply::error(500, "Bridge request failed", "bridgeFailure"));
    }
    void dispatch(const Request& request) {
        phase = Waiting;
        timer.stop();
        try {
            auto future = owner.config.dispatch(request);
            const auto done = [this, future] {
                if (phase != Waiting) return;
                try {
                    if (future.isCanceled() || !future.resultCount()) return failed();
                    respond(future.result());
                } catch (...) { failed(); }
            };
            if (future.isFinished()) return done();
            auto* watcher = new QFutureWatcher<Reply>(this);
            connect(watcher, &QFutureWatcher<Reply>::finished, this, done);
            watcher->setFuture(future);
        } catch (...) { failed(); }
    }
    void read() {
        char chunk[16384];
        for (int iteration = 0; iteration < 16; ++iteration) {
            const int count = recv(socket.fd, chunk, sizeof chunk, 0);
            if (count == SOCKET_ERROR && WSAGetLastError() == WSAEWOULDBLOCK) return;
            if (count < 0) return close();
            if (!count) {
                eof = true;
                if (phase == Receiving) respond(input.incomplete());
                else if (phase == Draining) close();
                return;
            }
            if (phase != Receiving) continue;
            const bool headers = !input.body();
            auto result = input.feed({chunk, count});
            if (auto request = std::get_if<Request>(&result)) dispatch(*request);
            else if (auto refusal = std::get_if<Reply>(&result)) respond(*refusal);
            else if (headers && input.body()) timer.start(owner.config.limits.bodyMs);
            if (phase == Closed) return;
        }
    }
public:
    Client(Listener& listener, SOCKET client) : QObject(&listener), owner(listener), input(owner.config),
        admitted(owner.handlers < owner.config.limits.maxHandlers) {
        socket.fd = client;
        owner.clients.insert(this);
        if (admitted) ++owner.handlers;
        timer.setSingleShot(true);
        timer.setTimerType(Qt::PreciseTimer);
        connect(&timer, &QTimer::timeout, this, [this] {
            if (phase == Receiving) respond(input.timeout());
            else close();
        });
        if (!socket.listenFor(this, FD_READ | FD_WRITE | FD_CLOSE, [this](long flags) {
            if (flags < 0) return close();
            if (flags & (FD_READ | FD_CLOSE)) read();
            if ((flags & FD_WRITE) && phase == Writing) flush();
        })) {
            close();
            return;
        }
        if (admitted) timer.start(owner.config.limits.headerMs);
        else respond(Reply::error(503, owner.config.messages("http.capacity"), "serverBusy"));
    }
};

void Listener::acceptClients(long flags) {
    if (flags < 0) return server.reset();
    for (int i = 0; i < 16 && (flags & FD_ACCEPT); ++i) {
        const auto client = accept(server.fd, nullptr, nullptr);
        if (client == INVALID_SOCKET) return;
        new Client(*this, client);
    }
}

Listener::~Listener() {
    server.reset();
    qDeleteAll(clients);
    if (winsock) WSACleanup();
}

quint16 Listener::open(quint16 first, int attempts) {
    WSADATA data{};
    if (WSAStartup(MAKEWORD(2, 2), &data)) return 0;
    winsock = true;
    for (int i = 0; i < attempts && first + i <= 65535; ++i) {
        server.fd = WSASocketW(AF_INET, SOCK_STREAM, IPPROTO_TCP, nullptr, 0,
                               WSA_FLAG_OVERLAPPED | WSA_FLAG_NO_HANDLE_INHERIT);
        if (server.fd == INVALID_SOCKET) return 0;
        const BOOL exclusive = TRUE;
        if (setsockopt(server.fd, SOL_SOCKET, SO_EXCLUSIVEADDRUSE,
                       reinterpret_cast<const char*>(&exclusive), sizeof exclusive)) return 0;
        sockaddr_in local{};
        local.sin_family = AF_INET;
        local.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        local.sin_port = htons(u_short(first + i));
        int bytes = sizeof local;
        if (!::bind(server.fd, reinterpret_cast<const sockaddr*>(&local), bytes) &&
            !listen(server.fd, SOMAXCONN) &&
            !getsockname(server.fd, reinterpret_cast<sockaddr*>(&local), &bytes)) {
            if (!server.listenFor(this, FD_ACCEPT, [this](long flags) { acceptClients(flags); })) return 0;
            return ntohs(local.sin_port);
        }
        server.reset();
    }
    return 0;
}
}

quint16 Server::start(Settings settings, quint16 first, int attempts) {
    const auto& limits = settings.limits;
    if (context || !settings.dispatch || settings.token.isEmpty() || settings.token == settings.researchToken ||
        (!settings.observerToken.isEmpty() && (settings.token == settings.observerToken ||
                                               settings.researchToken == settings.observerToken)) ||
        limits.maxHandlers <= 0 || limits.maxBodyBytes <= 0 || limits.headerMs <= 0 || limits.bodyMs <= 0) return 0;
    auto* listener = new Listener(std::move(settings));
    context = listener;
    context->moveToThread(&thread);
    QObject::connect(&thread, &QThread::finished, context, &QObject::deleteLater);
    thread.start();
    QMetaObject::invokeMethod(context, [&] { bound = listener->open(first, attempts); }, Qt::BlockingQueuedConnection);
    if (!bound) stop();
    return bound;
}

void Server::stop() {
    if (!context) return;
    thread.quit();
    thread.wait();
    bound = 0;
    context = nullptr;
}
Server::~Server() { stop(); }
}
