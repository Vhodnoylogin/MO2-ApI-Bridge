#include "installation.h"
#include "installer_channel.h"
#include "install_paths.h"
#include "json_wire.h"
#include "mod_actions.h"
#include "mod_observation.h"
#include "provenance.h"
#include <QtConcurrent/QtConcurrentRun>
#include <QSettings>
#include <versioninfo.h>

namespace bridge::install {
namespace {
QJsonValue number(const QJsonValue& value) {
    const auto id = metadata::id(value);
    return id < 0 ? QJsonValue(QJsonValue::Null) : QJsonValue(id);
}

struct Audit {
    QJsonObject result{{"readOnly",true},{"accepted",false},{"ready",false},{"verified",false},
        {"phase","selection-inputs"},{"checks",QJsonArray{}},{"noNativeStart",true},{"noTargetCreated",true},
        {"scratchWrites",false},{"scratchExtractionAttempted",false},{"scratchWritesPossible",false},
        {"reservationCreated",false},{"applyGuaranteed",false},{"provenanceCreated",false},
        {"installationComplete",false},{"sourceMetadataPreservationVerified",false},
        {"privateMetadataPreservation",QJsonObject{{"state","not-verifiable"},{"reason","no-before-fingerprints"}}},
        {"originalOperationUnchanged",true}};
    Target before;
    Archive archive;
    bool good = true;

    void check(const QString& key, const QString& state, const QString& reason={}, QJsonObject detail={}) {
        auto checks = result.value("checks").toArray();
        detail.insert("check",key);
        detail.insert("state",state);
        detail.insert("required",true);
        if (!reason.isEmpty()) detail.insert("reason",reason);
        checks.append(detail);
        result.insert("checks",checks);
        if (state != "verified") good = false;
    }
    void confirm(const QString& key, bool ok, const QString& why, QJsonObject extra={}) {
        check(key,ok ? "verified" : "mismatch",ok ? QString{} : why,extra);
    }

    // This API reports rejection as data. Never echo untrusted member
    // names, arbitrary archive output or private download fields in errors.
    void refuse() {
        QString reason = "observation-unavailable", key = "observation", state = "unavailable";
        QJsonObject detail{{"phase",result.value("phase")}};
        try { throw; }
        catch (const Refusal& e) { reason = e.reason; key = e.check; state = e.state; }
        catch (const SelectionError& e) {
            reason = e.reason; key = "selection"; state = "mismatch";
            if (e.index >= 0) detail.insert("index",e.index);
        }
        catch (const std::invalid_argument&) { reason = "invalid-selection"; key = "selection"; state = "mismatch"; }
        catch (...) {}
        detail.insert("reason",reason);
        result.insert("refusal",detail);
        result.insert("verified",false);
        check(key,state,reason);
    }

    void reference(const QJsonValue& identifier, const Manager& manager) {
        if (identifier.isNull() || identifier.isUndefined()) return;
        const auto id = identifier.toString();
        if (id.isEmpty() || id.toUcs4().size() > 200)
            throw Refusal("invalid-original-operation-id","original-operation","mismatch");
        QJsonObject link{{"id",id},{"referenceAvailable",false},{"requestBinding","not-verified"},
                         {"suppliedRequestBoundToOriginal",false}};
        const auto prior = manager.operation(id);
        if (!prior.isEmpty() && prior.value("route") != "/install") link.insert("reason","original-route-mismatch");
        else if (!prior.isEmpty()) {
            QJsonObject info;
            for (auto key : {"state","httpStatus","terminal","serverBootId"}) if (prior.contains(key)) info.insert(key,prior.value(key));
            const auto reply = prior.value("result").toObject();
            for (auto key : {"failed","partial","installationComplete","reconciliationRequired"})
                if (reply.value(key).isBool()) info.insert(key,reply.value(key));
            link.insert("referenceAvailable",true);
            link.insert("outcome",info);
        }
        result.insert("originalOperation",link);
    }

    void prepare(const Manager& manager, const QString& name, const QString& path, bool existing) {
        before = manager.target(name,!existing);
        result.insert("path",before.path);
        result.insert("snapshot",inventory::evidence({{"before",before.identity},{"after",QJsonValue::Null}}));
        if (!path.isEmpty()) {
            if (!inDownloads(path,before.identity.value("downloadsPath").toString()))
                throw Refusal("archive-outside-downloads","archive-location","mismatch");
            check("archive-location","verified");
        }
        const bool known = before.identity.value("target").isObject();
        if (existing && !before.exists) throw Refusal("target-unavailable","target");
        if (existing && !known) throw Refusal("target-model-unavailable","target");
        if (!existing && (before.exists || known)) throw Refusal("target-exists","target","mismatch");
        check("target","verified",{},{{"exists",existing}});
        if (!existing) {
            result.insert("profileArchiveListPresent",before.identity.value("profileArchiveListPresent"));
            manager.companion({{"action","check"}});
            check("native-companion","verified");
        }
    }

    void inspect(const std::shared_ptr<ArchiveCache>& cache, const QJsonObject& body, const QJsonArray& files) {
        result.insert("phase","selection-evidence");
        result.insert("scratchExtractionAttempted",true);
        result.insert("scratchWritesPossible",true);
        result.insert("scratchWrites",QJsonValue::Null);
        archive = cache->inspect(body,false,files);
        const bool extracted = archive.extracted != 0;
        result.insert("scratchExtractionAttempted",extracted);
        result.insert("scratchWrites",extracted);
        result.insert("extractedMembers",archive.extracted);
        result.insert("selectionEvidence",archive.evidence);
        result.insert("suppliedSelectionSha256",fingerprint(archive.evidence));
        check("archive-selection","verified",{},{{"files",files.size()}});
    }

    void checkPayload(int limit) {
        result.insert("phase","payload");
        const auto files = archive.evidence.value("files").toArray();
        const auto observed = payload(before.path,files,limit);
        auto delta = observed.delta;
        delta.insert("expectedFiles",delta.take("expectedCount"));
        delta.insert("observedFiles",delta.take("observedCount"));
        confirm("payload-inventory",observed.exact(),"payload-inventory",delta);
        if (!observed.exact()) return check("payload-hashes","not-run","inventory-mismatch");
        confirm("payload-hashes",!observed.mismatchCount,"payload-hash",{{"files",files.size()},
            {"mismatchCount",observed.mismatchCount},{"mismatches",observed.mismatches}});
        confirm("payload-inventory-after",observed.stable,"payload-inventory-changed");
    }

    void accounting(int limit) {
        result.insert("phase","native-accounting");
        const auto sidecar = archive.path + ".meta";
        const disk::ReadLock locked(sidecar);
        if (locked.missing()) throw Refusal("download-metadata-unavailable","source-identity");
        QSettings ini(sidecar,QSettings::IniFormat);
        ini.setFallbacksEnabled(false);
        if (ini.status() != QSettings::NoError) throw Refusal("download-metadata-unreadable","source-identity");
        const auto mod = number(QJsonValue::fromVariant(ini.value("modID")));
        const auto file = number(QJsonValue::fromVariant(ini.value("fileID")));
        const bool known = !mod.isNull() && !file.isNull();
        check("source-identity",known ? "verified" : "unavailable",known ? "" : "source-identity-missing-or-invalid",
              {{"modId",mod},{"fileId",file}});
        const auto native = before.identity.value("target").toObject();
        const auto installed = QDir::fromNativeSeparators(native.value("installationFile").toString()).section('/',-1);
        confirm("archive-association",!installed.compare(archive.path.section('\\',-1),Qt::CaseInsensitive),
                "archive-association-mismatch");
        confirm("native-mod-id",known && number(native.value("nexusId")) == mod,"native-mod-id-mismatch");
        for (const QString key : {"gameName","version"}) {
            const auto value = ini.value(key);
            auto expected = value.toString();
            if (value.typeId() != QMetaType::QString || expected.isEmpty()) {
                check("native-" + key,"unavailable","source-value-unavailable");
                continue;
            }
            if (key == "version") expected = MOBase::VersionInfo(expected).displayString();
            confirm("native-" + key,native.value(key) == expected,"source-value-mismatch");
        }
        const auto rows = metadata::installed(before.path,limit);
        if (rows.rows.isNull()) check("native-installed-files","unavailable",rows.error,{{"observedPairs",QJsonValue::Null}});
        else {
            QJsonArray pairs;
            bool valid = known, found = false;
            for (const auto& row : rows.rows.toArray()) {
                const auto m = number(row.toObject().value("modId")), f = number(row.toObject().value("fileId"));
                pairs.append(QJsonArray{m,f});
                valid &= !m.isNull() && !f.isNull();
                found |= m == mod && f == file;
            }
            confirm("native-installed-files",valid && found,"installed-file-identity",{{"observedPairs",pairs}});
        }
        const auto on = disk::settingBool(ini.value("installed")), off = disk::settingBool(ini.value("uninstalled",false));
        confirm("download-sidecar",on == true && off == false,"download-accounting",{{"installed",on},{"uninstalled",off}});
        if (ini.status() != QSettings::NoError) throw Refusal("download-metadata-unreadable","download-sidecar");
    }

    void finish(const Manager& manager, const QString& name, bool existing) {
        if (existing) {
            try {
                result.insert("downloadObservation",manager.download(archive.path,false,true));
                check("native-download-row","verified");
            } catch (const Refusal& e) {
                result.insert("downloadObservation",e.receipt);
                check("native-download-row","unavailable",e.reason);
            }
        }
        result.insert("phase","final-observation");
        const auto after = manager.target(name,!existing);
        archive.verify();
        const auto snapshot = inventory::evidence({{"before",before.identity},{"after",after.identity},
            {"afterArchiveHash",QJsonObject{{"bridgeMutation",manager.hooks.mutations.observation()}}}});
        result.insert("snapshot",snapshot);
        confirm("native-snapshot",snapshot.value("state") == "no-observed-divergence","observed-divergence");
        confirm("target-presence",before.exists == after.exists,"target-presence-changed");
        check("archive-final-hash","verified");
        result.insert(existing ? "verified" : "ready",good);
        result.insert("accepted",true);
        result.insert("phase","complete");
    }
};
}

QFuture<QJsonObject> Manager::audit(const QString& route, const QJsonObject& body) const {
    Audit review;
    const bool existing = route == "/install/verify";
    if (route == "/install/target") {
        const auto name = mods::folderName(body.value("name").toString(),messages);
        review.result = {{"mod",name},{"phase","native-preflight"},{"checks",QJsonArray{}}};
        try {
            review.prepare(*this,name,{},false);
            review.result.insert("accepted",true);
            review.result.insert("ready",true);
            review.result.insert("phase","complete");
        } catch (...) { review.refuse(); }
        return QtFuture::makeReadyValueFuture(review.result);
    }
    review.result.insert("audit",existing ? "verify" : "preview");
    if (existing) review.result.insert("scope","current-archive-selection-payload-native-accounting");
    try {
        const Input input(body,messages);
        review.result.insert("mod",input.name);
        review.result.insert("archive",input.path.section('\\',-1));
        review.result.insert("phase","native-preflight");
        if (existing) review.reference(body.value("originalOperationId"),*this);
        review.prepare(*this,input.name,input.path,existing);
        return QtConcurrent::run([review,cache=cache,limit=limit,files=input.files,body,existing]() mutable {
            try {
                review.inspect(cache,body,files);
                if (existing) {
                    review.checkPayload(limit);
                    review.accounting(limit);
                }
                review.archive.verify();
                const auto& a = review.archive;
                if (research::verifiedDigest(a.path,a.stamp,QDeadlineTimer(QDeadlineTimer::Forever)) != a.digest)
                    throw Refusal("archive-changed","archive-final-hash","mismatch");
            } catch (...) { review.refuse(); }
            return review;
        }).then(context,[manager=*this,name=input.name,existing](Audit report) {
            if (!report.result.contains("refusal")) {
                try { report.finish(manager,name,existing); }
                catch (...) { report.refuse(); }
            }
            return report.result;
        });
    } catch (...) {
        review.refuse();
        return QtFuture::makeReadyValueFuture(review.result);
    }
}
}
