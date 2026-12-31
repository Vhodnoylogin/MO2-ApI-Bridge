#include "research_api.h"
#include "research_details.h"
#include <QApplication>
#include <QComboBox>
#include <QJsonDocument>
#include <QPlainTextEdit>
#include <iostream>
#include <stdexcept>

using namespace bridge;

namespace {
void check(bool ok, const char* reason) {
    if (!ok) throw std::runtime_error(reason);
}

void exercise(const QString& locale) {
    const auto profile = QJsonDocument::fromJson(R"json({
      "findings":[{"level":"risk","rule":"pg_original_changed","subject":"Output","pgManifest":1,"modelIndices":[2,0]},
                  {"level":"review","subject":"Unrelated"}],
      "generators":{"alternativesComplete":true,"pg":{"matchesComplete":false,"manifests":[
        {"differences":[]},
        {"differences":[
          {"path":"meshes/tree.nif","expectedOriginal":4294967295,"inputProvider":null,"winnerProvider":null,"originalMatches":[]},
          {"path":"meshes/not-in-group.nif","actualPatched":99},
          {"path":"meshes/armour/雪.nif","expectedOriginal":43981,"actualOriginal":901,"actualWinner":37,
           "inputProvider":{"source":"Current","archive":"New.bsa","crc32":901},
           "winnerProvider":{"source":"Output","crc32":37},
           "originalMatches":[{"relation":"disabled","source":"Неактивный","crc32":43981},
                              {"relation":"earlierArchive","source":"Other","archive":"old.bsa","crc32":43981}]}
        ]}]}}
    })json").object();
    const auto generators = profile.value("generators").toObject();
    const auto finding = profile.value("findings").toArray().first().toObject();
    const QJsonObject compatibility{{"mode","compatibility"},{"result",QJsonObject{{"profiles",QJsonArray{profile}}}}};
    const QJsonObject standalone{{"mode","generators"},{"result",generators}};
    const QString findings = "/profiles/0/findings", differences = "/pg/manifests/1/differences";
    const auto nested = "/profiles/0/generators" + differences;
    const auto search = [](const QJsonObject& job, const QString& path, const QString& text) {
        return selectReport(job, {{"select",path}, {"q",text}}).value("sourceIndices").toArray();
    };
    check(crcLabel(0) == "00000000" && crcLabel(true).isEmpty() && crcLabel(-1).isEmpty() &&
          crcLabel(4294967296LL).isEmpty(), "CRC range");
    for (const auto& needle : {"0000ABcd", "43981", "НЕАКТИВНЫЙ", "old.BSA", "new.bsa", "Current",
                               "meshes\\armour\\雪.NIF", "00000385", "00000025"}) {
        check(search(compatibility, findings, needle) == QJsonArray{0}, "linked finding");
        check(search(compatibility, nested, needle) == QJsonArray{2}, "nested model");
        check(search(standalone, differences, needle) == QJsonArray{2}, "standalone model");
    }
    check(search(compatibility, findings, "not-in-group").isEmpty(), "leaked unrelated model");
    check(search(standalone, differences, "FFFFFFFF") == QJsonArray{0}, "unsigned maximum");
    const auto page = selectReport(standalone, {{"select",differences},{"q","nif"},{"limit","1"},{"offset","1"}});
    check(page["sourceIndices"].toArray() == QJsonArray{1} && page["total"] == 3 && page["unfilteredTotal"] == 3,
          "original order pagination");
    const auto invalid = [](const auto& job, const QJsonObject& args) {
        try { (void)selectReport(job, args); } catch (const std::invalid_argument&) { return; }
        throw std::runtime_error("invalid filter accepted");
    };
    invalid(standalone, {{"select",differences},{"level","risk"}});
    invalid(compatibility, {{"select",nested},{"level","risk"},{"q","a"}});
    invalid(compatibility, {{"select","/profiles/0/generators/pg/manifests"},{"q","a"}});
    invalid(compatibility, {{"select","/profiles/00/findings"},{"q","a"}});
    invalid(compatibility, {{"select",findings},{"level",""}});
    for (const auto* language : {"en","ru"}) {
        const Catalog strings(locale, language);
        FindingDetails panel(nullptr, strings);
        auto* picker = panel.findChild<QComboBox*>("models");
        auto* text = panel.findChild<QPlainTextEdit*>("evidence");
        check(picker && text && text->isReadOnly(), "UI controls");
        panel.display(finding, profile, "advice", {});
        auto note = text->toPlainText();
        check(!picker->isHidden() && picker->count() == 2 && picker->currentText().contains("雪.nif"), "linked order");
        check(!note.contains("research.") && note.contains("Current · New.bsa · CRC32 00000385") &&
              note.contains("Output · CRC32 00000025") && note.contains("Неактивный · CRC32 0000ABCD") &&
              note.contains(strings("research.disabled")) && note.contains(strings("research.earlierArchive")) &&
              note.contains(strings("research.partialMatches")) && note.contains(strings("research.modelHint")),
              "localized provenance");
        picker->setCurrentIndex(1);
        note = text->toPlainText();
        check(note.contains("FFFFFFFF") && note.contains(strings("research.noMatch")) &&
              note.contains(strings("research.noSource")) && !note.contains("New.bsa"), "unknown input");
        panel.display(finding, profile, "advice", "tree");
        check(picker->count() == 1 && picker->currentText().contains("tree"), "narrow model search");
        panel.display(finding, profile, "advice", "old.bsa");
        check(picker->count() == 1 && picker->currentText().contains("雪"), "repeated group");
        panel.display(finding, profile, "advice", "pg_original_changed");
        check(picker->count() == 2, "group query");
        panel.display(QJsonObject{{"level","review"}}, profile, "advice", {});
        check(picker->isHidden() && text->toPlainText().startsWith("advice\n\n"), "ordinary finding");
        panel.reset();
        check(text->toPlainText().isEmpty() && picker->count() == 0, "stale output");
    }
}
}

int main(int argc, char** argv) {
    QApplication application(argc, argv);
    try {
        if (argc != 2) return 2;
        exercise(application.arguments().at(1));
        std::cout << "ParallaxGen provider search, CRC, paging and model selector in en and ru OK\n";
        return 0;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
