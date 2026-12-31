#include "fomod_live.h"
#include "organizer_lists.h"
#include "request_values.h"
#include "text.h"
#include <QtConcurrent/QtConcurrentRun>
#include <imoinfo.h>
#include <ipluginlist.h>

namespace bridge::fomod {
namespace {
using Wanted = QMap<QString,QString>;
QJsonObject observe(MOBase::IOrganizer& host, const Wanted& wanted) {
    QJsonObject states;
    if (wanted.isEmpty()) return states;
    auto* plugins = host.pluginList();
    if (!plugins) return states;
    for (const auto& name : plugins->pluginNames()) {
        const auto key = research::folded(name);
        if (!wanted.contains(key)) continue;
        QJsonValue state;
        try {
            if (!states.contains(key)) state = inventory::active(*plugins,name) ? "Active" : "Inactive";
        } catch (...) {} // Keep the unknown state for inconsistent rows.
        states.insert(key,state);
    }
    if (states.size() == wanted.size()) return states;
    // The Skyrim FOMOD installer may search disabled mods. In that
    // configuration an unlisted plugin is not proof of absence.
    const QString installer = "Fomod Installer";
    try {
        if (!host.isPluginEnabled(installer) ||
            disk::settingBool(host.pluginSetting(installer,"see_disabled_mods")) != false) return states;
    } catch (...) { return states; }
    for (auto it = wanted.cbegin(); it != wanted.cend(); ++it) {
        const auto& key = it.key();
        if (states.contains(key) || !(key.endsWith(".esp") || key.endsWith(".esm") || key.endsWith(".esl")) ||
            !research::validPart(it.value()) || it.value().chopped(4).trimmed().isEmpty()) continue;
        try {
            if (plugins->state(it.value()) == MOBase::IPluginList::STATE_MISSING)
                states.insert(key,"Missing");
        } catch (...) {}
    }
    return states;
}
}

QFuture<QJsonObject> review(MOBase::IOrganizer& host, QObject* context, std::shared_ptr<install::ArchiveCache> cache,
                            const QString& route, const QJsonObject& request, const Catalog& messages) {
    const auto profile = host.profileName();
    return QtConcurrent::run([cache,route,request] {
        auto archive = cache->inspect(request,route == "/fomod/options");
        Wanted wanted;
        for (const auto& doc : std::as_const(archive.configs))
            for (auto it = doc.references.cbegin(); it != doc.references.cend(); ++it) wanted.insert(it.value(),it.key());
        return std::pair{std::move(archive),std::move(wanted)};
    }).then(context, [=,&host](const std::pair<install::Archive,Wanted>& inputs) {
        const auto& archive = inputs.first;
        const auto& wanted = inputs.second;
        if (host.profileName() != profile) input::invalid("Profile changed");
        const auto states = observe(host,wanted);
        return QtConcurrent::run([=] {
            auto result = evaluate(archive.configs,archive.members,states,route,request,profile,messages);
            archive.verify();
            result.insert("archive",archive.path);
            result.insert("archiveSha256",archive.digest);
            result.insert("profile",profile);
            return result;
        }).then(context,[=,&host,pin=archive.pin](const QJsonObject& result) {
            if (!pin || host.profileName() != profile || states != observe(host,wanted))
                input::invalid("Profile, plugin or Bridge state changed");
            return result;
        });
    }).unwrap();
}
}
