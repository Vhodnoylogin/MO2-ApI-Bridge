#include "update_service.h"
#include "host_config.h"
#include <QtNetwork/QNetworkAccessManager>
#include <QtNetwork/QNetworkReply>
#include <QPromise>
#include <QRegularExpression>
#include <QScopeGuard>
#include <windows.h>
#include <wincred.h>

#pragma comment(lib, "advapi32.lib")
#pragma comment(lib, "Qt6Network.lib")

namespace bridge::updates {
namespace {
// This is the same local Nexus integration as the Python plugin. Do not
// accept a credential name, a URL, headers or a redirect from a request.
// No access occurs until a full-token caller requests an eligible Nexus page.
QByteArray nexusKey() {
    PCREDENTIALW entry = nullptr;
    if (!CredReadW(L"ModOrganizer2_APIKEY",CRED_TYPE_GENERIC,0,&entry)) return {};
    const auto release = qScopeGuard([entry] { CredFree(entry); });
    const auto bytes = qsizetype(entry->CredentialBlobSize);
    if (!bytes || !entry->CredentialBlob) return {};
    const auto* buffer = reinterpret_cast<const char*>(entry->CredentialBlob);
    const bool wide = bytes%2 == 0 && bytes >= 2 && buffer[1] == '\0';
    QByteArray value;
    for (qsizetype i = 0; i < bytes; i += wide ? 2 : 1) {
        if (wide && buffer[i+1] != '\0') return {};
        if (!buffer[i] && i+(wide ? 2 : 1) == bytes) break;
        if (buffer[i] < 32 || buffer[i] > 126) return {};
        value += buffer[i];
    }
    return value.trimmed();
}

constexpr qint64 MaxBody = 16 * 1024 * 1024;
}

QFuture<Reply> Service::send(const Page& page, int timeoutMs) {
    auto stop = [](const QString& issue) {
        return QtFuture::makeReadyValueFuture(Reply{0,{},{},issue,true});
    };
    static const QString origin = "https://api.nexusmods.com";
    static const QRegularExpression domain(R"(\A[a-z0-9][a-z0-9_-]*\z)");
    if (!domain.match(page.first).hasMatch() || page.second <= 0 ||
        settings.value("credentialTarget").toString("ModOrganizer2_APIKEY") != "ModOrganizer2_APIKEY" ||
        QUrl(settings.value("apiHost").toString(origin)).adjusted(QUrl::StripTrailingSlash) != QUrl(origin))
        return stop("Expected the official Nexus API and MO2's local Nexus configuration");
    auto version = settings.value("appVersion").toString();
    if (version.isEmpty()) version = NativeVersion;
    if (!QRegularExpression(R"(\A[ -~]{1,128}\z)").match(version).hasMatch())
        return stop("Invalid Nexus application version");
    auto secret = nexusKey();
    if (secret.isEmpty()) return stop(messages("upd.noApiKey"));
    if (!network) network = new QNetworkAccessManager(this);

    QNetworkRequest request(QUrl(origin+"/v1/games/"+page.first+"/mods/"+QString::number(page.second)+"/files.json"));
    request.setRawHeader("Accept","application/json");
    request.setRawHeader("Application-Name","MO2ApIBridge");
    request.setRawHeader("Application-Version",version.toLatin1());
    request.setRawHeader("apikey",secret);
    request.setAttribute(QNetworkRequest::RedirectPolicyAttribute,QNetworkRequest::ManualRedirectPolicy);
    request.setAttribute(QNetworkRequest::CookieSaveControlAttribute,QNetworkRequest::Manual);
    request.setAttribute(QNetworkRequest::CookieLoadControlAttribute,QNetworkRequest::Manual);
    request.setAttribute(QNetworkRequest::CacheSaveControlAttribute,false);
    request.setAttribute(QNetworkRequest::AuthenticationReuseAttribute,QNetworkRequest::Manual);
    request.setTransferTimeout(timeoutMs);
    auto* reply = network->get(request);
    reply->setReadBufferSize(MaxBody+1);
    auto promise = std::make_shared<QPromise<Reply>>();
    promise->start();
    auto result = promise->future();
    auto timedOut = std::make_shared<bool>(false);
    auto tooLarge = std::make_shared<bool>(false);
    connect(reply,&QNetworkReply::readyRead,this,[reply,tooLarge] {
        if (reply->bytesAvailable() <= MaxBody) return;
        *tooLarge = true;
        reply->abort();
    });
    connect(reply,&QNetworkReply::finished,this,[=,this] {
        reply->deleteLater();
        Reply answer;
        // Only status codes and numeric allowance data leave this transport.
        // Network diagnostics may contain local details and are never forwarded.
        answer.status = reply->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
        for (const auto& key : {QByteArray("daily-remaining"),QByteArray("hourly-remaining"),
                                QByteArray("daily-limit"),QByteArray("retry-after")}) {
            const auto value = reply->rawHeader(key == "retry-after" ? key : "x-rl-"+key);
            bool ok;
            if (value.toLongLong(&ok) >= 0 && ok)
                answer.quota.insert(QString::fromLatin1(key),QString::fromLatin1(value));
        }
        if (*tooLarge || reply->bytesAvailable()>MaxBody) answer.error = messages("upd.badFileList");
        else if (*timedOut || reply->error() == QNetworkReply::TimeoutError) {
            answer.status = 0;
            answer.error = messages("upd.timeout",{{"sec",QString::number(timeoutMs/1000.,'f',0)}});
        } else if (answer.status == 200 && reply->error() == QNetworkReply::NoError)
            answer.body = reply->readAll();
        else if (!answer.status || answer.status == 200) {
            answer.status = 0;
            answer.error = "Network error "+QString::number(int(reply->error()));
        }
        promise->addResult(std::move(answer));
        promise->finish();
    });
    QTimer::singleShot(timeoutMs,Qt::PreciseTimer,reply,[reply,timedOut] {
        if (reply->isRunning()) {
            *timedOut = true;
            reply->abort();
        }
    });
    return result;
}
}
