#include "research_details.h"
#include "research_api.h"
#include <QComboBox>
#include <QJsonDocument>
#include <QPlainTextEdit>
#include <QSignalBlocker>
#include <QVBoxLayout>

namespace bridge {
namespace {
QString pretty(const QJsonObject& value) {
    return QString::fromUtf8(QJsonDocument(value).toJson(QJsonDocument::Indented)).trimmed();
}
}

FindingDetails::FindingDetails(QWidget* parent, const Catalog& strings)
    : QWidget(parent), messages(strings), selector(new QComboBox(this)), text(new QPlainTextEdit(this)) {
    auto* layout = new QVBoxLayout(this);
    layout->setContentsMargins(0,0,0,0);
    selector->setObjectName("models");
    selector->setToolTip(messages("research.modelSelect"));
    selector->setAccessibleName(selector->toolTip());
    selector->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);
    selector->hide();
    text->setObjectName("evidence");
    text->setReadOnly(true);
    layout->addWidget(selector);
    layout->addWidget(text, 1);
    connect(selector, &QComboBox::currentIndexChanged, this, &FindingDetails::describe);
}

void FindingDetails::reset(const QString& fallback) {
    const QSignalBlocker block(selector);
    selector->clear();
    selector->hide();
    models = {};
    text->setPlainText(fallback);
}

void FindingDetails::display(const QJsonObject& finding, const QJsonObject& profile,
                             const QString& advice, const QString& query) {
    reset();
    const auto linked = findingModels(finding, profile);
    if (linked.isEmpty()) {
        text->setPlainText(advice + "\n\n" + pretty(finding));
        return;
    }
    // A finding may match by its own subject even when none of the models match.
    const auto selected = matching(linked, {}, query);
    if (selected.isEmpty()) models = linked;
    else for (const auto& index : selected) models.append(linked.at(index.toInt()));
    const auto generators = profile.value("generators").toObject();
    partial = !generators.value("pg").toObject().value("matchesComplete")
                   .toBool(generators.value("alternativesComplete").toBool());
    const QSignalBlocker block(selector);
    QStringList names;
    names.reserve(models.size());
    for (qsizetype i = 0; i < models.size(); ++i) {
        names.append(QString("%1/%2   %3").arg(i+1).arg(models.size())
                     .arg(models.at(i).toObject().value("path").toString()));
    }
    selector->addItems(names);
    selector->show();
    describe(0);
}

QString FindingDetails::provider(const QJsonObject& source) const {
    if (source.isEmpty()) return messages("research.noSource");
    QStringList parts{source.value("source").toString(), source.value("archive").toString()};
    parts.removeAll(QString{});
    const auto crc = crcLabel(source.value("crc32"));
    if (!crc.isEmpty()) parts.append("CRC32 " + crc);
    return parts.join(" · ");
}

void FindingDetails::describe(int index) {
    if (index < 0 || index >= models.size()) return;
    const auto row = models.at(index).toObject();
    QStringList lines{row.value("path").toString(),
        messages("research.modelInput", {{"source", provider(row.value("inputProvider").toObject())}}),
        messages("research.modelWinner", {{"source", provider(row.value("winnerProvider").toObject())}}),
        messages("research.modelMatches", {{"crc", crcLabel(row.value("expectedOriginal"))}})};
    const auto matches = row.value("originalMatches").toArray();
    for (const auto& entry : matches) {
        const auto source = entry.toObject();
        const auto relation = source.value("relation").toString();
        lines.append("  • " + messages("research." + relation) + " · " + provider(source));
    }
    if (matches.isEmpty()) lines.append(messages("research.noMatch"));
    if (partial) lines.append(messages("research.partialMatches"));
    lines.append(messages("research.modelHint"));
    text->setPlainText(lines.join('\n') + "\n\n" + pretty(row));
}
}
