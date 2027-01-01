#include "inspection.h"
#include "crc32.h"
#include "downloads.h"
#include "xml_input.h"
#include <Windows.h>

namespace research::compat {
namespace {
constexpr qsizetype zipBudget = 16 << 20, xmlBudget = 2 << 20;
using Targets = QMap<QString, QString>;

struct ZipMember {
    Bytes name;
    quint32 crc;
    quint64 compressed, size, offset;
    quint16 method, flags;
    QByteArray read(Bytes archive) const {
        if (size > xmlBudget || offset > quint64(archive.size())) fail("ambiguous or oversized module configuration");
        if (flags & 1) fail("encrypted ZIP member");
        Cursor local(archive.sliced(qsizetype(offset)), "Truncated file header");
        if (local.u32() != 0x04034b50) fail("Bad magic number for file header");
        local.skip(4);
        if (local.u16() != method) fail("inconsistent ZIP compression");
        local.skip(16);
        const auto length = local.u16(), extra = local.u16();
        if (local.take(length) != name) fail("inconsistent ZIP filename");
        local.skip(extra);
        if (compressed > quint64(local.left())) fail("invalid ZIP data range");
        const auto payload = local.take(qsizetype(compressed));
        QByteArray bytes;
        if (method == 0 && size == compressed) bytes = payload.toByteArray();
        else if (method == 8) bytes = unpackZlib(payload, qsizetype(size), "ZIP member", true);
        else fail("unsupported ZIP compression");
        if (bridge::crc32(bytes) != crc) fail("invalid ZIP checksum");
        return bytes;
    }
};

QString filename(Bytes raw, bool unicode) {
    if (raw.contains('\0')) fail("unsafe ZIP filename");
    if (unicode) {
        const auto name = utf8(raw, false);
        if (!name) fail("invalid UTF-8 in ZIP name");
        return *name;
    }
    QString name(raw.size(), Qt::Uninitialized);
    const auto length = MultiByteToWideChar(437, 0, raw.data(), int(raw.size()), reinterpret_cast<LPWSTR>(name.data()), int(raw.size()));
    if (!length) fail("invalid ZIP name");
    name.resize(length);
    return name;
}

// Only the central directory and the one unconditional FOMOD document are
// inspected. Filenames are virtual keys and never become host file paths.
QMap<QString, ZipMember> directory(Bytes data) {
    const auto minimum = qMax<qsizetype>(0, data.size() - 65557);
    const auto pos = data.sliced(minimum).lastIndexOf(Bytes("PK\5\6", 4));
    if (pos < 0 || minimum + pos + 22 > data.size()) fail("File is not a zip file");
    auto end = minimum + pos;
    Cursor tail(data.sliced(end + 4), "invalid ZIP directory");
    if (tail.u32()) fail("multi-disk ZIP not supported");
    tail.skip(2);
    quint64 count = tail.u16(), size = tail.u32(), offset = tail.u32();
    if (end >= 76 && data.sliced(end - 20, 4) == Bytes("PK\6\7", 4)) {
        end -= 76;
        Cursor large(data.sliced(end, 56), "invalid ZIP64 directory");
        if (large.u32() != 0x06064b50 || large.u64() != 44) fail("invalid ZIP64 directory");
        large.skip(20);
        count = large.u64();
        size = large.u64();
        offset = large.u64();
    }
    if (size > quint64(end) || offset > quint64(end) - size || count > size / 46) fail("Bad offset for central directory");
    const auto extra = quint64(end) - size - offset;
    Cursor entries(data.sliced(end - qsizetype(size), qsizetype(size)), "Truncated central directory");
    QMap<QString, ZipMember> names;
    for (quint64 i = 0; i < count; ++i) {
        if (entries.u32() != 0x02014b50) fail("Bad magic number for central directory");
        entries.skip(4);
        ZipMember file{};
        file.flags = entries.u16();
        file.method = entries.u16();
        entries.skip(4);
        file.crc = entries.u32();
        file.compressed = entries.u32();
        file.size = entries.u32();
        const auto n = entries.u16(), more = entries.u16(), comment = entries.u16();
        entries.skip(8);
        file.offset = entries.u32();
        file.name = entries.take(n);
        Cursor fields(entries.take(more), "invalid ZIP extra field");
        entries.skip(comment);
        while (fields.left() >= 4) {
            const auto id = fields.u16();
            Cursor value(fields.sized(), "invalid ZIP64 field");
            if (id != 1) continue;
            for (auto part : {&file.size, &file.compressed, &file.offset})
                if (*part == UINT32_MAX) *part = value.u64();
        }
        if (file.offset > quint64(end) - extra) fail("invalid ZIP member offset");
        file.offset += extra;
        if (file.name.endsWith('/')) continue;
        const auto path = normalized(filename(file.name, (file.flags & 0x800) != 0));
        if (names.contains(path)) fail("duplicate ZIP path");
        names.insert(path, file);
    }
    if (entries.left()) fail("ZIP member count mismatch");
    return names;
}

bool resource(const QString& path) {
    for (const auto ext : {".dll", ".pex", ".esm", ".esp", ".esl", ".bsa", ".swf", ".nif", ".dds", ".hkx"})
        if (path.endsWith(ext)) return true;
    return false;
}

std::optional<Targets> required(Bytes data) {
    const auto names = directory(data);
    const QString suffix = "fomod/moduleconfig.xml";
    QString document;
    for (auto i = names.cbegin(); i != names.cend(); ++i) {
        if (i.key() != suffix && !i.key().endsWith('/' + suffix)) continue;
        if (!document.isEmpty() || i->size > xmlBudget) fail("ambiguous or oversized module configuration");
        document = i.key();
    }
    if (document.isEmpty()) return std::nullopt;
    const auto xml = names.value(document).read(data);
    if (xmlDeclarations(xml)) fail("DTD not supported");
    const auto base = document.chopped(suffix.size());
    Targets wanted;
    QXmlStreamReader parser(xmlInput(xml));
    int depth = 0;
    bool fixed = false;
    qsizetype budget = 1000000;
    while (!parser.atEnd()) {
        const auto type = parser.readNext();
        if (type == QXmlStreamReader::DTD) fail("DTD not supported");
        if (type == QXmlStreamReader::EndElement) { --depth; continue; }
        if (type != QXmlStreamReader::StartElement) continue;
        ++depth;
        if (depth == 2) fixed = parser.name() == u"requiredInstallFiles";
        if (depth != 3 || !fixed) continue;
        const bool folder = parser.name() == u"folder";
        const auto attrs = parser.attributes();
        if ((!folder && parser.name() != u"file") || !attrs.hasAttribute("source")) continue;
        auto raw = attrs.value("source").toString().replace('\\', '/');
        while (raw.startsWith('/')) raw.remove(0, 1);
        while (raw.endsWith('/')) raw.chop(1);
        auto source = base + normalized(raw);
        auto dest = attrs.hasAttribute("destination") ? attrs.value("destination").toString().replace('\\', '/') : raw;
        if (folder) {
            while (source.endsWith('/')) source.chop(1);
            if (!source.isEmpty()) source.append('/');
            while (dest.endsWith('/')) dest.chop(1);
            dest.append('/');
        }
        for (auto i = names.lowerBound(source); i != names.cend(); ++i) {
            const auto& key = i.key();
            if (folder ? !key.startsWith(source) : key != source) break;
            if (!budget--) fail("oversized FOMOD mapping");
            auto target = folder ? dest + key.mid(source.size()) :
                dest.isEmpty() || dest.endsWith('/') ? dest + key.section('/', -1) : dest;
            while (target.startsWith('/')) target.remove(0, 1);
            const auto path = normalized(target);
            if (resource(path)) wanted.insert(path, key);
        }
    }
    if (parser.hasError()) fail(xmlError(parser, xml));
    return wanted;
}
}

QJsonObject Installers::inspect(Assets& assets, PinnedInputs& pins, const QString& downloads, QJsonObject& providers) {
    QJsonObject counts;
    QHash<QString, DirectoryEntry> available;
    const LocalFolder folder(downloads);
    if (folder.exists())
        for (const auto& file : folder.entries())
            if (file.name.endsWith(".zip", Qt::CaseInsensitive)) available.insert(folded(file.name), file);
    for (auto i : assets.profile.layers) {
        const auto& layer = assets.index.sources.at(i);
        if (layer.kind != "mod") continue;
        try {
            const auto file = childPath(layer.path, "meta.ini");
            if (!metadata.contains(file)) metadata.insert(file, installedMetadata(pins, file));
            const auto meta = metadata.value(file);
            providers.insert(layer.name, meta);
            const auto archive = meta.value("installationFile").toString();
            if (!archive.endsWith(".zip", Qt::CaseInsensitive) || !validPart(archive)) continue;
            const auto entry = available.constFind(folded(archive));
            if (entry == available.cend() || entry->directory || entry->size > zipBudget) {
                increment(counts, "zipUnavailableOrLarge");
                continue;
            }
            if (entry->redirected) fail("redirected ZIP input");
            const auto package = childPath(downloads, entry->name);
            if (!packages.contains(package)) {
                const auto raw = pins.read(package, zipBudget);
                if (!raw) fail("ZIP disappeared");
                packages.insert(package, required(*raw));
            }
            increment(counts, "zipScanned");
            const auto& expected = *packages.constFind(package);
            if (!expected) continue;
            increment(counts, "fomod");
            QJsonArray paths, members;
            for (auto k = expected->cbegin(); k != expected->cend(); ++k) {
                if (assets.contains(k.key())) continue;
                paths.append(k.key());
                members.append(k.value());
            }
            if (!paths.isEmpty())
                assets.findings.add("risk", "required_install_file_unresolved", layer.name,
                    {{"archive", archive}, {"count", paths.size()}, {"paths", paths}, {"members", members}});
        } catch (const std::runtime_error& e) {
            assets.findings.add("review", "installer_read_limit", layer.name, {{"reason", QString::fromUtf8(e.what())}});
        }
    }
    return counts;
}
}
