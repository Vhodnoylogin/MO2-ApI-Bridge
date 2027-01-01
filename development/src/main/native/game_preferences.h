#pragma once
#include "environment_input.h"
#include "text.h"

namespace bridge::environment {
inline const QStringList GameIni{"skyrim.ini","skyrimcustom.ini","skyrimvr.ini","skyrimprefs.ini","initweaks.ini"};
enum class PreferenceEncoding { Utf8, AsciiControls };
// Only for game preferences. MO2 settings.ini uses QSettings escaping.
// The caller decides which sections and duplicates are significant.
// No value can outlive its callback. Preserve literal semicolons in values.
template<class OnSection, class OnKey>
void gamePreferences(const QByteArray& raw, OnSection onSection, OnKey onKey,
                     PreferenceEncoding encoding = PreferenceEncoding::Utf8) {
    auto decoded = research::utf8(raw);
    // Keep legacy comments and unrelated values opaque when checking ASCII
    // controls. Never use this fallback to interpret a non-ASCII path.
    if (!decoded && encoding == PreferenceEncoding::AsciiControls && !raw.startsWith("\xef\xbb\xbf"))
        decoded = QString::fromLatin1(raw);
    require(decoded && !decoded->contains(QChar::Null), "Invalid game preferences encoding");
    decoded->replace('\r', '\n');
    QString section;
    for (const auto field : QStringView(*decoded).tokenize(u'\n')) {
        const auto line = field.trimmed();
        if (line.isEmpty() || line.startsWith(u';') || line.startsWith(u'#')) continue;
        if (line.startsWith(u'[')) {
            const auto comment = line.indexOf(u';');
            const auto header = (comment < 0 ? line : line.left(comment)).trimmed();
            require(header.size() >= 3 && header.endsWith(u']') && header.count(u']') == 1 && header.count(u'[') == 1,
                    "Invalid preferences section");
            section = header.mid(1, header.size() - 2).trimmed().toString().toLower();
            require(!section.isEmpty(), "Empty preferences section");
            onSection(section);
            continue;
        }
        const auto split = line.indexOf(u'=');
        const auto name = (split < 0 ? line : line.left(split)).trimmed().toString().toLower();
        onKey(section, name, split < 0 ? QStringView() : line.mid(split + 1).trimmed());
    }
}
}
