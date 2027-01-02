#include "archives.h"
#include <QRegularExpression>
#include <QStringDecoder>

namespace research::compat {
namespace {
constexpr auto extensions = std::array{".nif", ".pex", ".hkx", ".dds", ".tri", ".xml", ".swf", ".wav", ".xwm"};
}
bool supportedMember(const QString& path) {
    return std::any_of(extensions.begin(), extensions.end(), [&](auto ext) { return path.endsWith(ext); });
}

Archive::Archive(Bytes blob) {
    Cursor header(blob, "truncated BSA header");
    const auto magic = header.take(4);
    const auto version = header.u32();
    const qsizetype table = header.u32();
    const auto flags = header.u32();
    const qsizetype folders = header.u32();
    qsizetype count = header.u32();
    const qsizetype dirs = header.u32(), names = header.u32();
    header.skip(4);
    if (magic != Bytes("BSA\0", 4) || (version != 104 && version != 105) || (flags & 3) != 3)
        fail("unsupported archive or missing BSA name tables");
    const auto at = table + (version == 104 ? 16 : 24) * folders;
    const auto strings = at + folders + dirs + count * 16;
    const auto end = strings + names;
    if (table < 36 || end > blob.size() || count > 2000000 || folders > count + 1 ||
        names > 128 * 1024 * 1024 || count > names) fail("invalid or oversized BSA tables");
    Cursor directory(blob.sliced(table, at - table), "invalid BSA folder offset");
    Cursor files(blob.sliced(at, strings - at), "invalid BSA folder length");
    Cursor labels(blob.sliced(strings, names), "missing BSA filename");
    for (qsizetype i = 0; i < folders; ++i) {
        directory.skip(8);
        const qsizetype num = directory.u32();
        if (version == 105) directory.skip(4);
        const auto offset = version == 105 ? directory.u64() : quint64(directory.u32());
        const auto position = quint64(at + files.offset());
        if (!files.left() || (offset != position && offset != position + names)) fail("invalid BSA folder offset");
        const auto rawFolder = files.take(files.byte());
        if (rawFolder.isEmpty() || rawFolder.back() || num * 16 > files.left()) fail("invalid BSA folder length");
        auto folder = folded(text(rawFolder).replace('\\', '/'));
        while (folder.startsWith('/')) folder.remove(0, 1);
        while (folder.endsWith('/')) folder.chop(1);
        if (!folder.isEmpty()) folder.append('/');
        for (qsizetype j = 0; j < num; ++j) {
            files.skip(8);
            const auto packed = files.u32(), start = files.u32();
            const auto size = packed & 0x3fffffffu;
            if (start < end || qsizetype(start) + size > blob.size()) fail("BSA data outside archive");
            const auto n = labels.tail().first(qMin<qsizetype>(labels.left(), 1025)).indexOf('\0');
            if (n <= 0) fail("missing BSA filename");
            const auto raw = labels.take(n);
            labels.skip(1);
            if (--count < 0) fail("BSA size or count mismatch");
            if (n < 4 || !supportedMember(QString::fromLatin1(raw.last(4)).toLower())) continue;
            const auto name = folded(text(raw));
            const auto key = folder + name;
            if (name.contains('/') || name.contains('\\') || key.contains(':') ||
                key.split('/').contains("..") || members.contains(key))
                fail("ambiguous or unsafe BSA path");
            keys.append(key);
            members.insert(key, Member{start, size, version, bool(flags & 4) != bool(packed & 0x40000000), bool(flags & 0x100)});
        }
    }
    if (count || files.left() || std::any_of(labels.tail().begin(), labels.tail().end(), [](char c){return c != 0;}))
        fail("BSA size or count mismatch");
}

QByteArray Member::read(Bytes blob, qsizetype limit) const {
    if (qsizetype(offset) + size > blob.size() || size > limit + limit / 8 + 512)
        fail("invalid or oversized BSA member");
    Cursor payload(blob.sliced(offset, size), "invalid member bounds");
    if (embedded) {
        if (!payload.left()) fail("missing embedded BSA name");
        payload.skip(payload.byte());
    }
    if (compressed) return unpackBsa(payload.tail(), version, limit);
    if (payload.left() > limit) fail("invalid member bounds");
    return payload.tail().toByteArray();
}

QStringList archiveLines(const QString& file, PinnedInputs& pins) {
    const auto raw = pins.read(file, 4 * 1024 * 1024);
    if (!raw) return {};
    const bool wide = raw->startsWith("\xff\xfe") || raw->startsWith("\xfe\xff");
    QStringDecoder decoder(wide ? QStringDecoder::Utf16 : QStringDecoder::Utf8, QStringDecoder::Flag::Stateless);
    const auto lines = folded(decoder.decode(*raw)).split(QRegularExpression("\\r\\n|[\\r\\n]"));
    if (decoder.hasError()) fail("invalid archive configuration encoding");
    auto result = lines;
    if (result.last().isEmpty()) result.removeLast();
    return result;
}

QStringList primaryOrder(const QString& game, const QString& profile, bool vr, PinnedInputs& pins) {
    static const QRegularExpression key("^sresourcearchivelist[0-9]*$");
    QStringList order;
    QHash<QString, QStringList> named;
    QStringList inputs{childPath(game, vr ? "Skyrim.ini" : "Skyrim_Default.ini")};
    if (!profile.isEmpty()) {
        inputs << childPath(profile, vr ? "SkyrimVR.ini" : "Skyrim.ini") << childPath(profile, "SkyrimCustom.ini");
    }
    for (const auto& file : std::as_const(inputs)) {
        const auto lines = archiveLines(file, pins);
        QString section;
        for (const auto& rawLine : lines) {
            const auto line = rawLine.section(';', 0, 0).trimmed();
            if (line.startsWith('[')) section = line;
            const auto split = line.indexOf('=');
            if (section != "[archive]" || split < 0) continue;
            const auto field = line.left(split).trimmed();
            if (!key.match(field).hasMatch()) continue;
            if (!named.contains(field)) order << field;
            auto& names = named[field];
            names.clear();
            for (const auto& value : line.mid(split + 1).split(','))
                if (!value.trimmed().isEmpty()) names << value.trimmed();
        }
    }
    QStringList result;
    for (const auto& field : std::as_const(order)) result.append(named.value(field));
    result.removeDuplicates();
    return result;
}

Mounts::Mounts(const QStringList& primary, const QSet<QString>& available, const QStringList& active,
               bool vr, const QSet<QString>& hints) {
    auto add = [&](const QString& name, const QString& origin) {
        if (!available.contains(name) || origins.contains(name)) return;
        order << name;
        origins.insert(name, origin);
    };
    for (const auto& name : primary) add(name, "ini");
    const QString extra = "skyrim_vr - main.bsa";
    if (vr && hints.contains(extra) && active.contains("skyrimvr.esm")) add(extra, "vr_primary_and_archives_txt");
    for (const auto& plugin : active) {
        if (!plugin.endsWith(".esp") && !plugin.endsWith(".esm") && !plugin.endsWith(".esl")) continue;
        for (auto suffix : {".bsa", " - textures.bsa"}) add(plugin.chopped(4) + suffix, "plugin_stem");
    }
}
}
