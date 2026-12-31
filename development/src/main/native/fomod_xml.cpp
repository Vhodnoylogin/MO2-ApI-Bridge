#include "fomod_node.h"
#include "request_values.h"
#include "xml_input.h"
#include "text.h"
#include <QStringDecoder>

namespace bridge::fomod {
namespace {
using input::invalid;
QString escape(QString s, bool attribute) {
    s.replace('&',"&amp;").replace('<',"&lt;").replace('>',"&gt;");
    if (attribute) s.replace('"',"&quot;").replace('\r',"&#13;").replace('\n',"&#10;").replace('\t',"&#09;");
    return s;
}
void append(QString& result, const Node& node) {
    result += '<' + node.tag;
    for (const auto& [key,value] : node.attributes) result += ' ' + key + "=\"" + escape(value,true) + '"';
    if (node.children.isEmpty() && node.text.isEmpty()) result += " />";
    else {
        result += '>' + escape(node.text,false);
        for (const auto& child : node.children) append(result,child);
        result += "</" + node.tag + '>';
    }
    result += escape(node.tail,false);
}
Node element(QXmlStreamReader& parser, Document& doc, int depth) {
    if (depth > 48) invalid("XML nesting limit");
    Node node;
    node.tag = parser.qualifiedName().toString();
    if (!parser.namespaceUri().isEmpty()) invalid("Unsupported XML element namespace");
    for (const auto& attr : parser.attributes())
        node.attributes.append({attr.qualifiedName().toString(),attr.value().toString()});
    if (node.tag == "fileDependency") {
        const auto name = node.get("file");
        if (!name.isEmpty()) doc.references.insert(name,research::folded(QString(name).replace('\\','/')));
    }
    while (!parser.atEnd()) {
        switch (parser.readNext()) {
        case QXmlStreamReader::StartElement:
            node.children.append(element(parser,doc,depth+1));
            break;
        case QXmlStreamReader::Characters:
            (node.children.isEmpty() ? node.text : node.children.last().tail).append(parser.text());
            break;
        case QXmlStreamReader::EndElement: return node;
        case QXmlStreamReader::DTD:
        case QXmlStreamReader::EntityReference: invalid("Unsupported XML");
        default: break;
        }
    }
    invalid("Invalid ModuleConfig");
}
}

QString Node::get(const QString& key, const QString& fallback) const {
    for (const auto& attr : attributes) if (attr.first == key) return attr.second;
    return fallback;
}
QJsonValue Node::attribute(const QString& key) const {
    for (const auto& attr : attributes) if (attr.first == key) return attr.second;
    return QJsonValue::Null;
}
const Node* Node::find(const QString& query) const {
    const auto cut = query.indexOf('/');
    const auto key = query.left(cut);
    for (const auto& item : children) {
        if (item.tag != key) continue;
        if (cut < 0) return &item;
        if (auto* found = item.find(query.mid(cut+1))) return found;
    }
    return nullptr;
}
QList<const Node*> Node::all(const QString& query) const {
    QList<const Node*> out;
    const auto cut = query.indexOf('/');
    const auto key = query.left(cut);
    for (const auto& item : children) {
        if (key != "*" && item.tag != key) continue;
        if (cut < 0) out.append(&item);
        else out.append(item.all(query.mid(cut+1)));
    }
    return out;
}
QJsonValue Node::content(const QString& key) const {
    if (auto* child = find(key)) return child->text;
    return QJsonValue::Null;
}
QJsonValue rules(const Node* node) {
    if (!node) return QJsonValue::Null;
    QString text;
    append(text,*node);
    return text;
}

Document parse(const QString& path, const QByteArray& bytes) {
    if (bytes.size() > ConfigLimit) invalid("ModuleConfig exceeds 2 MB");
    if (research::xmlDeclarations(bytes)) invalid("Unsupported XML");
    const bool wide = bytes.startsWith("\xff\xfe") || bytes.startsWith("\xfe\xff");
    QStringDecoder decoder(wide ? QStringDecoder::Utf16 : QStringDecoder::Utf8, QStringConverter::Flag::Stateless);
    const QString text = decoder.decode(bytes);
    if (decoder.hasError() || text.contains(QChar::Null)) invalid("Invalid ModuleConfig");
    QXmlStreamReader parser(text);
    Document doc{path};
    while (!parser.atEnd()) {
        const auto type = parser.readNext();
        if (type == QXmlStreamReader::DTD || type == QXmlStreamReader::EntityReference) invalid("Unsupported XML");
        if (type != QXmlStreamReader::StartElement) continue;
        if (doc.root || parser.name() != u"config") invalid("Expected config");
        doc.root = std::make_shared<Node>(element(parser,doc,0));
    }
    if (parser.hasError() || !doc.root) invalid("Invalid ModuleConfig");
    return doc;
}
}
