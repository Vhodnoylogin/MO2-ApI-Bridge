#include "archive_scan.h"
#include "install_paths.h"
#include "plugin_graph.h"
#include "request_values.h"
#include <QSet>
#include <algorithm>

namespace bridge::install {
using input::invalid;

Index listing(QString text, const Catalog& messages) {
    text.replace("\r\n","\n");
    const QString marker = "\n----------\nPath = ";
    const auto split = text.indexOf(marker);
    const auto start = text.indexOf("\n--\n");
    auto malformed = [&] { invalid(messages("err.installFiles")); };
    auto unsupported = [&] { invalid(messages("err.archiveUnsupported")); };
    if (start < 0 || split < start + 4 || text.indexOf(marker, split + 1) >= 0) malformed();

    // Keep the final space of empty values such as "Block = ". Comments
    // in the archive properties may span lines, but may not override flags.
    QMap<QString,QString> fields;
    const auto lines = QStringView(text).sliced(start + 4, split - start - 4);
    for (const auto line : lines.split('\n')) {
        const auto cut = line.indexOf(u" = ");
        const auto key = (cut < 0 ? line : line.left(cut)).toString();
        if (key != "Type" && key != "Multivolume" && key != "Volumes" && key != "Encrypted") continue;
        if (cut < 0 || fields.contains(key)) malformed();
        fields.insert(key,line.mid(cut + 3).toString());
    }
    const auto type = fields.value("Type");
    const bool rar = type == "Rar" || type == "Rar5";
    if ((rar && fields.value("Multivolume") != "-") || fields.value("Multivolume") == "+" ||
        fields.value("Volumes","1") != "1" || fields.value("Encrypted") == "+") unsupported();
    fields.clear();

    Index result;
    QSet<QString> seen;
    const auto record = [&] {
        if (fields.isEmpty()) return;
        auto path = fields.value("Path");
        const auto attributes = fields.value("Attributes");
        const bool directory = fields.value("Folder") == "+" || attributes.startsWith('D');
        if (directory) while (path.endsWith('/') || path.endsWith('\\')) path.chop(1);
        path = member(path);
        const auto key = path.toLower();
        if (key.isEmpty() || seen.contains(key)) malformed();
        for (auto name : {"Encrypted","Split Before","Split After","Alternate Stream","Anti","Reparse Point"})
            if (fields.value(name) == "+") unsupported();
        for (auto name : {"Symbolic Link","Hard Link","Copy Link"})
            if (!fields.value(name).isEmpty()) unsupported();
        // Some ZIP producers only record the Unix file type or the Windows
        // reparse attribute. There is no reason to extract either as a file.
        if ((rar && !fields.value("Volume Index").isEmpty()) ||
            attributes.section(' ',0,0).contains('L') || attributes.contains(" l") ||
            attributes.startsWith('l')) unsupported();
        seen.insert(key);
        if (seen.size() > 150000) invalid("Archive inventory limit");
        if (!directory) {
            const auto raw = fields.value("Size");
            bool ok = false;
            const auto size = raw.toLongLong(&ok);
            if (("/" + key).endsWith("/fomod/moduleconfig.xml")) {
                if (!ok || size < 0 || size > fomod::ConfigLimit ||
                    std::any_of(raw.cbegin(),raw.cend(),[](QChar c){return c < '0' || c > '9';}))
                    invalid("Missing or excessive ModuleConfig size");
                result.configs.append(path);
            }
            result.members.insert(key,path);
            result.sizes.insert(key,ok && size >= 0 ? size : -1);
            if (result.members.size() > 50000 || result.configs.size() > 8) invalid("Archive inventory limit");
        }
        fields.clear();
    };
    // A single very long malformed listing should not allocate an array
    // for every line. Keep only the current member's fields.
    for (auto pos = split + marker.size() - QStringView(u"Path = ").size(); pos < text.size();) {
        const auto end = text.indexOf('\n',pos);
        const auto line = QStringView(text).sliced(pos,(end < 0 ? text.size() : end) - pos);
        pos += line.size() + 1;
        if (line.isEmpty()) { record(); continue; }
        const auto cut = line.indexOf(u" = ");
        if (cut <= 0 || fields.size() >= 256) malformed();
        const auto name = line.left(cut).toString();
        if (fields.contains(name)) malformed();
        fields.insert(name,line.sliced(cut + 3).toString());
    }
    record();
    for (auto i = seen.cbegin(); i != seen.cend(); ++i) {
        for (auto slash = i->indexOf('/'); slash >= 0; slash = i->indexOf('/',slash + 1))
            if (result.members.contains(i->left(slash))) malformed();
    }
    std::sort(result.configs.begin(),result.configs.end(),unicodeLess);
    return result;
}
}
