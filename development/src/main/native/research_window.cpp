#include "research_window.h"
#include <QApplication>
#include <QClipboard>
#include <QComboBox>
#include <QHeaderView>
#include <QJsonDocument>
#include <QLabel>
#include <QLineEdit>
#include "research_details.h"
#include <QSignalBlocker>
#include <QProgressBar>
#include <QPushButton>
#include <QSplitter>
#include <QTreeWidget>
#include <QVBoxLayout>

namespace bridge {
namespace {
QString firstString(const QJsonObject& item, std::initializer_list<const char*> names) {
    for (const auto* key : names) {
        const auto value = item.value(key).toString();
        if (!value.isEmpty()) return value;
    }
    return {};
}
QString evidence(const QJsonObject& row, const Catalog& messages) {
    const auto models = row.value("modelIndices").toArray();
    if (!models.isEmpty()) return messages("research.modelCount", {{"count", QString::number(models.size())}});
    const auto samples = row.value("examples").toArray();
    QStringList parts;
    if (!samples.isEmpty()) {
        const auto sample = samples.first();
        parts << (sample.isObject() ? firstString(sample.toObject(), {"form", "path", "name"}) : sample.toString());
    }
    parts << firstString(row, {"scriptClass", "provider", "path"});
    parts.removeAll(QString{});
    return parts.join(" · ");
}
QString pretty(const QJsonDocument& value) {
    return QString::fromUtf8(value.toJson(QJsonDocument::Indented)).trimmed();
}
}

ProfileAnalysis::ProfileAnalysis(QWidget* main, Catalog strings, Service getService, std::function<QString()> active)
    : QDialog(main), messages(std::move(strings)), service(std::move(getService)), profile(std::move(active)) {
    setObjectName("ProfileAnalysis");
    setAttribute(Qt::WA_DeleteOnClose);
    setWindowTitle(messages("research.title"));
    resize(860, 550);
    auto* layout = new QVBoxLayout(this);
    identity = new QLabel(this);
    status = new QLabel(this);
    identity->setObjectName("identity");
    status->setObjectName("summary");
    for (auto* text : {identity, status}) {
        text->setTextFormat(Qt::PlainText);
        text->setTextInteractionFlags(Qt::TextSelectableByMouse);
        text->setWordWrap(true);
        layout->addWidget(text);
    }
    progress = new QProgressBar(this);
    progress->setRange(0, 0);
    layout->addWidget(progress);
    auto* filters = new QHBoxLayout;
    level = new QComboBox(this);
    level->addItem(messages("research.all"));
    for (const auto* key : {"error", "gap", "risk", "review"})
        level->addItem(messages(QString("research.") + key), key);
    search = new QLineEdit(this);
    search->setPlaceholderText(messages("research.search"));
    search->setClearButtonEnabled(true);
    count = new QLabel(this);
    count->setObjectName("count");
    filters->addWidget(level);
    filters->addWidget(search, 1);
    filters->addWidget(count);
    layout->addLayout(filters);
    auto* split = new QSplitter(Qt::Vertical, this);
    table = new QTreeWidget(split);
    table->setObjectName("findings");
    table->setRootIsDecorated(false);
    table->setUniformRowHeights(true);
    table->setAlternatingRowColors(true);
    table->setHeaderLabels({messages("research.level"), messages("research.subject"),
                            messages("research.rule"), messages("research.evidence")});
    table->header()->setStretchLastSection(false);
    table->header()->setSectionResizeMode(1, QHeaderView::Stretch);
    table->setColumnWidth(0, 110);
    table->setColumnWidth(2, 205);
    table->setColumnWidth(3, 240);
    details = new FindingDetails(split, messages);
    split->setSizes({250, 125});
    layout->addWidget(split, 1);
    auto* buttons = new QHBoxLayout;
    copy = new QPushButton(messages("research.copy"), this);
    copy->setToolTip(messages("research.copyHint"));
    action = new QPushButton(this);
    auto* close = new QPushButton(messages("research.close"), this);
    for (auto* button : {copy, action, close}) {
        button->setAutoDefault(false);
        buttons->addWidget(button);
    }
    buttons->insertStretch(1);
    layout->addLayout(buttons);
    connect(&timer, &QTimer::timeout, this, &ProfileAnalysis::poll);
    connect(this, &QDialog::finished, this, &ProfileAnalysis::cancel);
    connect(level, &QComboBox::currentIndexChanged, this, &ProfileAnalysis::filter);
    connect(search, &QLineEdit::textChanged, this, &ProfileAnalysis::filter);
    connect(table, &QTreeWidget::currentItemChanged, this, &ProfileAnalysis::describe);
    connect(action, &QPushButton::clicked, this, [this] { job.isEmpty() ? start() : cancel(); });
    connect(close, &QPushButton::clicked, this, &QDialog::close);
    connect(copy, &QPushButton::clicked, this, [this] {
        QApplication::clipboard()->setText(QString::fromUtf8(QJsonDocument(report).toJson(QJsonDocument::Compact)));
        copy->setText(messages("research.copied"));
    });
}

void ProfileAnalysis::start() {
    if (!job.isEmpty()) return;
    rows = {};
    report = {};
    table->clear();
    count->clear();
    searchCache.clear();
    details->reset();
    identity->clear();
    search->clear();
    level->setCurrentIndex(0);
    copy->setEnabled(false);
    copy->setText(messages("research.copy"));
    owner = service();
    if (!owner) return finish(messages("research.offline"));
    try {
        const auto name = profile();
        identity->setText(name);
        if (owner->running()) return finish(messages("research.busy"));
        const auto started = owner->start({{"mode", "compatibility"}, {"profile", name}, {"expectedProfile", name}});
        job = started.value("id").toString();
        identity->setText(messages("research.identity", {{"profile", name}, {"job", job}}));
        elapsed.start();
        action->setText(messages("research.cancel"));
        status->setText(messages("research.running", {{"seconds", "0"}}));
        progress->show();
        timer.start(500);
    } catch (const std::exception& e) { failed(e); }
}

void ProfileAnalysis::cancel() {
    if (job.isEmpty() || !action->isEnabled() || !owner || owner != service()) return;
    try {
        owner->cancel({{"id", job}});
        action->setEnabled(false);
    } catch (const std::exception& e) { failed(e); }
}

void ProfileAnalysis::poll() {
    if (!owner || owner != service()) return finish(messages("research.offline"));
    try {
        const auto entry = owner->status({{"id", job}});
        const auto state = entry.value("state");
        if (state == "cancelling") {
            action->setEnabled(false);
            status->setText(messages("research.cancelling"));
        } else if (!entry.value("terminal").toBool()) {
            status->setText(messages("research.running", {{"seconds", QString::number(elapsed.elapsed() / 1000)}}));
        } else if (state == "done") showReport(entry.value("result").toObject());
        else if (state == "cancelled") finish(messages("research.cancelled"));
        else if (state == "timedOut") finish(messages("research.timeout"));
        else finish(messages("research.failed", {{"reason", entry.value("error").toString(state.toString())}}));
    } catch (const std::exception& e) { failed(e); }
}

void ProfileAnalysis::finish(const QString& text) {
    timer.stop();
    job.clear();
    owner.clear();
    status->setText(text);
    progress->hide();
    action->setText(messages("research.again"));
    action->setEnabled(true);
}

void ProfileAnalysis::failed(const std::exception& error) {
    finish(messages("research.failed", {{"reason", QString::fromUtf8(error.what())}}));
}

void ProfileAnalysis::showReport(const QJsonObject& result) {
    const auto profiles = result.value("profiles").toArray();
    if (profiles.size() != 1) throw std::runtime_error("Expected exactly one saved profile");
    const auto row = profiles.first().toObject();
    const auto counts = row.value("counts").toObject();
    finish(messages("research.summary",
        {{"coverage", messages(result.value("readComplete").toBool() ? "research.complete" : "research.incomplete")},
         {"active", QString::number(row.value("observed").toObject().value("active").toInt())},
         {"errors", QString::number(counts.value("error").toInt())}, {"gaps", QString::number(counts.value("gap").toInt())},
         {"risks", QString::number(counts.value("risk").toInt())}, {"reviews", QString::number(counts.value("review").toInt())}}));
    report = result;
    copy->setEnabled(true);
    rows = row.value("findings").toArray();
    QList<QTreeWidgetItem*> items;
    items.reserve(rows.size());
    for (const auto& value : std::as_const(rows)) {
        const auto finding = value.toObject();
        items.append(new QTreeWidgetItem(QStringList{messages("research." + finding.value("level").toString()),
            finding.value("subject").toString(), finding.value("rule").toString(), evidence(finding, messages)}));
    }
    table->addTopLevelItems(items);
    filter();
}

void ProfileAnalysis::filter() {
    if (report.isEmpty()) return;
    const auto profileRow = report.value("profiles").toArray().first().toObject();
    const auto indexes = matching(rows, level->currentData().toString(), search->text(), profileRow, &searchCache);
    // Recompute the linked models even if Qt keeps the same current group.
    const QSignalBlocker block(table);
    int match = 0;
    for (int i = 0; i < rows.size(); ++i) {
        const bool visible = match < indexes.size() && indexes.at(match).toInt() == i;
        if (visible) ++match;
        auto* item = table->topLevelItem(i);
        if (item->isHidden() == visible) item->setHidden(!visible);
    }
    count->setText(QString("%1 / %2").arg(match).arg(rows.size()));
    auto* first = match ? table->topLevelItem(indexes.first().toInt()) : nullptr;
    table->setCurrentItem(first);
    if (first) {
        table->scrollToItem(first);
        describe();
    }
    else {
        const auto issues = report.value("projectionIssues").toArray();
        details->reset(issues.isEmpty() ? messages("research.empty") : pretty(QJsonDocument(issues)));
    }
}

void ProfileAnalysis::describe() {
    const int index = table->indexOfTopLevelItem(table->currentItem());
    if (index < 0 || index >= rows.size()) return;
    const auto row = rows.at(index).toObject();
    const auto advice = report.value("recommendations").toObject().value(row.value("rule").toString()).toString();
    details->display(row, report.value("profiles").toArray().first().toObject(), advice, search->text());
}
}
