#include "fomod_node.h"
#include "request_values.h"
#include "install_paths.h"
#include "plugin_graph.h"
#include "text.h"
#include <algorithm>

namespace bridge::fomod {
namespace {
using input::invalid;
const QJsonValue none(QJsonValue::Null);
const QSet<QString> sections{"moduleName","moduleImage","moduleDependencies","requiredInstallFiles",
                             "installSteps","conditionalFileInstalls"};
const QSet<QString> types{"Required","Optional","Recommended","CouldBeUsable","NotUsable"};

struct Evaluation {
    const QJsonObject& states;
    const QSet<QString>& selected;
    bool describe;
    QMap<QString,QString> flags;
    QJsonArray issues, groups;
    QList<const Node*> files;
    QSet<QString> remaining = selected;

    // Unknown inputs are not false. Only an explicit member of an Or/And
    // expression can decide the result when another member is unknown.
    QJsonValue condition(const Node* node, int depth = 0) const {
        if (!node) return true;
        if (depth > 40) invalid("Dependency nesting limit");
        if (node->tag == "fileDependency") {
            const auto key = research::folded(node->get("file").replace('\\','/'));
            const auto observed = states.value(key);
            const auto wanted = node->get("state");
            if (observed.isString() && (wanted == "Active" || wanted == "Inactive" || wanted == "Missing"))
                return observed.toString() == wanted;
        } else if (node->tag == "flagDependency") {
            const auto key = node->get("flag");
            if (flags.contains(key) && node->attribute("value").isString()) return flags.value(key) == node->get("value");
        } else if (node->tag == "dependencies" || node->tag == "moduleDependencies" || node->tag == "visible") {
            const auto op = node->get("operator","And");
            if (node->children.isEmpty() || (op != "Or" && op != "And")) return none;
            const bool decisive = op == "Or";
            bool unknown = false, match = false;
            for (const auto& child : node->children) {
                const auto value = condition(&child, depth+1);
                unknown |= value.isNull();
                match |= value == decisive;
            }
            if (match) return decisive;
            if (!unknown) return !decisive;
        }
        return none;
    }
    QJsonValue type(const Node& plugin) const {
        if (const auto* fixed = plugin.find("typeDescriptor/type")) return fixed->attribute("name");
        const auto* dynamic = plugin.find("typeDescriptor/dependencyType");
        if (!dynamic) return none;
        for (const auto* pattern : dynamic->all("patterns/pattern")) {
            const auto* deps = pattern->find("dependencies");
            const auto applies = deps ? condition(deps) : none;
            if (applies.isNull()) return none;
            if (applies.toBool()) {
                const auto* node = pattern->find("type");
                return node ? node->attribute("name") : none;
            }
        }
        const auto* fallback = dynamic->find("defaultType");
        return fallback ? fallback->attribute("name") : none;
    }
    void option(const Node& plugin, const QString& id, bool visible, bool chosen, QJsonArray& options) {
        const auto kind = type(plugin);
        if (describe) options.append(QJsonObject{{"id",id},{"name",plugin.attribute("name")},{"type",kind},
            {"selected",chosen},{"description",plugin.content("description")},{"typeRules",rules(plugin.find("typeDescriptor"))},
            {"flags",rules(plugin.find("conditionFlags"))},{"files",rules(plugin.find("files"))}});
        if (!visible) {
            if (chosen) issues.append("hidden-or-unknown:" + id);
            return;
        }
        if (!types.contains(kind.toString())) issues.append("unknown-type:" + id);
        if ((kind == "Required" && !chosen) || (kind == "NotUsable" && chosen)) issues.append("invalid-choice:" + id);
        if (chosen) for (const auto* flag : plugin.all("conditionFlags/flag")) {
            const auto name = flag->get("name");
            if (name.isEmpty() || flags.value(name,flag->text) != flag->text) issues.append("ambiguous-flag:" + id);
            flags.insert(name, flag->text);
        }
        const auto toggle = [](const QString& value) {
            if (value == "1" || value == "true") return 1;
            return value == "0" || value == "false" ? 0 : -1;
        };
        for (const auto* file : plugin.all("files/*")) {
            const int always = toggle(file->get("alwaysInstall","false").toLower());
            const int usable = toggle(file->get("installIfUsable","false").toLower());
            if (always < 0 || usable < 0) issues.append("unknown-install-flag:" + id);
            else if (chosen || always || (usable && kind != "NotUsable")) files.append(file);
        }
    }
    void step(const Node& step, const QString& id) {
        const auto* visibility = step.find("visible");
        const auto visible = condition(visibility);
        if (visible.isNull()) issues.append("unknown-visibility:" + id);
        qsizetype number = 0;
        for (const auto* group : step.all("optionalFileGroups/group")) {
            const auto groupId = id + "." + QString::number(number++);
            const auto plugins = group->all("plugins/plugin");
            QJsonArray options;
            qsizetype count = 0;
            for (qsizetype i=0; i<plugins.size(); ++i) {
                const auto optionId = groupId + "." + QString::number(i);
                const bool chosen = selected.contains(optionId);
                remaining.remove(optionId);
                count += chosen;
                option(*plugins[i],optionId,visible.toBool(),chosen,options);
            }
            const auto mode = group->attribute("type");
            const bool valid = mode == "SelectAny" || (mode == "SelectAll" && count == plugins.size()) ||
                (mode == "SelectAtMostOne" && count <= 1) || (mode == "SelectExactlyOne" && count == 1) ||
                (mode == "SelectAtLeastOne" && count >= 1);
            if (visible.toBool() && !valid) issues.append("group:" + groupId);
            if (describe) groups.append(QJsonObject{{"id",groupId},{"step",step.attribute("name")},
                {"visible",visible},{"visibility",rules(visibility)},{"group",group->attribute("name")},{"mode",mode},
                {"selectionCount",count},{"countValid",visible.toBool()?QJsonValue(valid):none},{"options",options}});
        }
    }
    QJsonObject evaluate(const Node& root) {
        QSet<QString> seen;
        QJsonArray unsupported;
        for (const auto& child : root.children) {
            if (!sections.contains(child.tag) || seen.contains(child.tag)) {
                unsupported.append(child.tag);
                issues.append("unsupported-or-duplicate-section:" + child.tag);
            }
            seen.insert(child.tag);
        }
        const auto* module = root.find("moduleDependencies");
        const auto satisfied = condition(module);
        if (satisfied != true) issues.append("module-dependencies");
        const auto* required = root.find("requiredInstallFiles");
        if (required) files.append(required->all("*"));
        const auto steps = root.all("installSteps/installStep");
        if (steps.size() > 1 && root.find("installSteps")->get("order") != "Explicit")
            issues.append("step-order-not-explicit");
        for (qsizetype i=0; i<steps.size(); ++i) step(*steps[i],QString::number(i));
        for (const auto* pattern : root.all("conditionalFileInstalls/patterns/pattern")) {
            const auto* deps = pattern->find("dependencies");
            const auto applies = deps ? condition(deps) : none;
            if (applies.isNull()) issues.append("unknown-conditional-files");
            else if (applies.toBool()) files.append(pattern->all("files/*"));
        }
        if (!remaining.isEmpty()) issues.append("unknown-option");
        if (!describe) return {};
        return {{"name",root.content("moduleName")},{"moduleSatisfied",satisfied},{"unsupportedSections",unsupported},
                {"prerequisites",rules(module)},{"groups",groups},{"required",rules(required)},
                {"conditional",rules(root.find("conditionalFileInstalls"))}};
    }
};

QJsonObject observed(const Document& doc, const QJsonObject& states) {
    QJsonObject out;
    for (auto it = doc.references.begin(); it != doc.references.end(); ++it)
        out.insert(it.key(), states.contains(it.value()) ? states.value(it.value()) : none);
    return out;
}
}

QJsonObject evaluate(const QList<Document>& configs, const Members& members, const QJsonObject& states,
                     const QString& route, const QJsonObject& request, const QString& profile, const Catalog& messages) {
    QJsonObject result;
    QSet<QString> selected;
    if (route == "/fomod/options") {
        QJsonArray details;
        for (const auto& doc : configs) {
            Evaluation context{states,selected,true};
            auto info = context.evaluate(*doc.root);
            info.insert("path",doc.path);
            info.insert("observedPlugins",observed(doc,states));
            details.append(info);
        }
        result.insert("configs",details);
        if (configs.isEmpty()) {
            auto paths = members.values();
            std::sort(paths.begin(), paths.end(), unicodeLess);
            result.insert("members",QJsonArray::fromStringList(paths));
        }
        return result;
    }
    const bool plan = route == "/fomod/plan";
    if (!plan && route != "/fomod/validate") invalid("Unsupported FOMOD operation");
    const bool prior = plan && !request.contains("options") && request.value("selection").isObject();
    const auto input = prior ? request.value("selection").toObject() : request;
    if (!input.value("options").isArray()) invalid("Expected unique option IDs");
    const auto options = input.value("options").toArray();
    for (const auto& item : options) {
        if (!item.isString() || selected.contains(item.toString())) invalid("Expected unique option IDs");
        selected.insert(item.toString());
    }
    if (configs.size() != 1) invalid("Selection requires exactly one FOMOD");
    const auto& doc = configs.first();
    if (prior && (input.value("config") != doc.path || (request.contains("profile") && request.value("profile") != profile)))
        invalid("FOMOD config or profile changed");
    Evaluation context{states,selected,!plan};
    const auto info = context.evaluate(*doc.root);
    result.insert("observedPlugins",observed(doc,states));
    result.insert("selection",QJsonObject{{"options",options},{"config",doc.path}});
    if (plan) {
        QJsonArray files;
        if (context.issues.isEmpty()) {
            try { files = expand(context.files, members, doc.path.chopped(QStringView(u"fomod/moduleconfig.xml").size())); }
            catch (const install::SelectionError&) { context.issues.append(messages("err.installFiles")); }
            catch (const std::invalid_argument& e) { context.issues.append(QString::fromUtf8(e.what())); }
        }
        result.insert("files",files);
        result.insert("resolved",context.issues.isEmpty());
    } else {
        result.insert("valid",context.issues.isEmpty());
        result.insert("config",info);
    }
    result.insert("problems",context.issues);
    return result;
}
}
