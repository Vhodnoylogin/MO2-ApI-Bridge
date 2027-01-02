#define UNICODE
#define _UNICODE
#include "viewer.h"
#include "deployment.h"
#include <QJsonDocument>
#include <QLocale>
#include <QVariant>
#include <algorithm>
#include <windows.h>
#include <commctrl.h>
#include <commdlg.h>
#include <array>
#include <vector>

namespace vortex {
namespace {
constexpr wchar_t viewer[] = L"VortexBridge.Report";
constexpr int searchId=10, groupId=11, resultsId=12, detailId=13;
const bool ru = QLocale::system().language() == QLocale::Russian;
QString tr(const char* en,const char* other) { return QString::fromUtf8(ru ? other : en); }
const wchar_t* ptr(const QString& s) { return reinterpret_cast<const wchar_t*>(s.utf16()); }

struct Item {
    std::array<QString,3> columns;
    QJsonObject detail;
    bool problem;
    QString describe() const {
        QStringList lines{columns[1],columns[0]};
        if (detail.contains("sources")) {
            const auto observed=detail.value("winner").toString();
            lines << (observed.isEmpty() ? tr("No verified provider","Поставщик не подтверждён") :
                tr("Verified provider — ","Подтверждённый поставщик — ")+observed);
            const auto evidence = detail.value("prediction").toObject();
            const auto predicted = evidence.value("winner").toString();
            if (!predicted.isEmpty()) lines << tr("Expected by rules — ","По правилам — ")+predicted;
            const auto manifest=detail.value("manifestSource").toString();
            if (!manifest.isEmpty()) lines << tr("Manifest — ","Манифест — ")+manifest;
            lines << QString();
            for (const auto& value : detail.value("sources").toArray()) {
                const auto src=value.toObject();
                const auto state = !src.value("enabled").toBool() ? tr("disabled","отключён")
                    : src.value("overridden").toBool() ? tr("excluded by override","исключён правилом")
                    : tr("enabled","включён");
                QString fact;
                if (src.value("sameFile").toBool()) fact = tr(", same NTFS file",", тот же файл NTFS");
                else if (src.value("sameContent").toBool()) fact = tr(", same bytes",", те же байты");
                lines << src.value("id").toString()+" — "+state+fact;
            }
        } else if (detail.contains("advice")) {
            lines << columns[2] << QString() << detail.value("advice").toString();
        }
        lines << QString() << tr("Evidence","Данные проверки") << QString::fromUtf8(
            QJsonDocument(detail).toJson(QJsonDocument::Indented));
        return lines.join('\n').replace("\n","\r\n");
    }
    bool matches(const QString& needle) const {
        if (needle.isEmpty()) return true;
        for (const auto& field : columns) if (field.contains(needle,Qt::CaseInsensitive)) return true;
        return QString::fromUtf8(QJsonDocument(detail).toJson(QJsonDocument::Compact)).contains(needle, Qt::CaseInsensitive);
    }
};

class Window {
    const QJsonObject& report;
    HWND frame{}, heading{}, search{}, group{}, list{}, detail{}, count{};
    HFONT normal{}, title{};
    int dpi = 96;
    std::array<std::vector<Item>,4> groups;
    std::vector<const Item*> visible;
    int px(int n) const {return MulDiv(n,dpi,96);}
    HWND child(const wchar_t* kind,QString text,DWORD style,int id=0) {
        auto control=CreateWindowExW(0,kind,ptr(text),WS_CHILD|WS_VISIBLE|style,0,0,0,0,frame,
            reinterpret_cast<HMENU>(static_cast<INT_PTR>(id)),GetModuleHandleW(nullptr),nullptr);
        SendMessageW(control,WM_SETFONT,reinterpret_cast<WPARAM>(normal),FALSE);
        return control;
    }
    void entries() {
        auto append = [&](int page,const QJsonObject& row,const QString& a,const QString& b,const QString& c,bool issue) {
            groups[page].push_back({{a,b,c},row,issue});
        };
        for (const auto& item : report.value("issues").toArray()) {
            auto row=item.toObject();
            append(0,row,row.value("reason").toString(),row.value("subject").toString(),{},true);
        }
        for (const auto& item : report.value("files").toArray()) {
            auto row=item.toObject();
            const auto status=row.value("status").toString();
            append(0,row,status,row.value("path").toString(),row.value("winner").toString(),
                status!="verified" && status!="unmanaged" && status!="inactive");
        }
        for (const auto& item : report.value("research").toObject().value("findings").toArray()) {
            auto row=item.toObject();
            const auto rule=row.value("rule").toString();
            row.insert("advice",report.value("recommendations").toObject().value(rule));
            append(1,row,row.value("level").toString(),row.value("subject").toString(),rule,true);
        }
        for (const auto& item : report.value("mods").toArray()) {
            const auto row=item.toObject();
            append(2,row,row.value("enabled").toBool()?"enabled":"disabled",row.value("name").toString(),
                row.value("source").toString(),false);
        }
        for (const auto& item : report.value("plugins").toArray()) {
            const auto row=item.toObject();
            append(3,row,!row.value("enabled").isBool()?"unknown":row.value("enabled").toBool()?"enabled":"disabled",row.value("name").toString(),
                row.value("index").toVariant().toString(),false);
        }
        std::stable_partition(groups[0].begin(),groups[0].end(),[](const auto& v){return v.problem;});
    }
    int page() const { return qBound(0,int(SendMessageW(group,CB_GETCURSEL,0,0)),3); }
    void filter() {
        wchar_t buffer[513]{};
        GetWindowTextW(search,buffer,513);
        const auto needle=QString::fromWCharArray(buffer).trimmed();
        ListView_SetItemCount(list,0);
        visible.clear();
        const auto& rows=groups[page()];
        for (const auto& row : rows) if (row.matches(needle)) visible.push_back(&row);
        ListView_SetItemCount(list,int(visible.size()));
        SetWindowTextW(count,ptr(QString::number(visible.size())+" / "+QString::number(rows.size())));
        SetWindowTextW(detail,L"");
        if (!visible.empty()) {
            ListView_SetItemState(list,0,LVIS_SELECTED|LVIS_FOCUSED,LVIS_SELECTED|LVIS_FOCUSED);
            ListView_EnsureVisible(list,0,FALSE);
            SetWindowTextW(detail,ptr(visible.front()->describe()));
        }
    }
    void initialize() {
        dpi=int(GetDpiForWindow(frame));
        auto font=[&](int size,int weight){ return CreateFontW(-px(size),0,0,0,weight,FALSE,FALSE,FALSE,
            DEFAULT_CHARSET,OUT_DEFAULT_PRECIS,CLIP_DEFAULT_PRECIS,CLEARTYPE_QUALITY,DEFAULT_PITCH,L"Segoe UI"); };
        normal=font(15,FW_NORMAL);
        title=font(19,FW_SEMIBOLD);
        const auto text=report.value("game").toString().toUpper()+"    /    "+report.value("profileName").toString()+
            "     "+report.value("capturedAt").toString()+"     "+
            (report.value("deploymentComplete").toBool() && report.value("managerRechecked").toBool()
                ? tr("Checked deployment","Развёртывание проверено")
                : tr("Partial evidence","Неполные данные"));
        heading=child(L"STATIC",text,SS_ENDELLIPSIS|SS_NOPREFIX);
        SendMessageW(heading,WM_SETFONT,reinterpret_cast<WPARAM>(title),FALSE);
        group=child(L"COMBOBOX",{},WS_TABSTOP|CBS_DROPDOWNLIST|WS_VSCROLL,groupId);
        for (const auto& label : {tr("Files","Файлы"),tr("Research","Research"),tr("Mods","Моды"),tr("Plugins","Плагины")})
            SendMessageW(group,CB_ADDSTRING,0,reinterpret_cast<LPARAM>(ptr(label)));
        SendMessageW(group,CB_SETCURSEL,0,0);
        search=child(L"EDIT",{},WS_TABSTOP|WS_BORDER|ES_AUTOHSCROLL,searchId);
        SendMessageW(search,EM_SETLIMITTEXT,512,0);
        SendMessageW(search,EM_SETCUEBANNER,TRUE,reinterpret_cast<LPARAM>(ptr(tr("Search evidence","Поиск по отчёту"))));
        count=child(L"STATIC",{},SS_RIGHT);
        list=child(WC_LISTVIEWW,{},WS_BORDER|WS_TABSTOP|LVS_OWNERDATA|LVS_REPORT|LVS_SINGLESEL|LVS_SHOWSELALWAYS,resultsId);
        ListView_SetExtendedListViewStyle(list,LVS_EX_FULLROWSELECT|LVS_EX_DOUBLEBUFFER|LVS_EX_LABELTIP);
        int i=0;
        for (const auto& textColumn : {tr("Status","Статус"),tr("Item","Объект"),tr("Source / rule / order","Источник / правило / порядок")}) {
            LVCOLUMNW col{};
            col.mask=LVCF_TEXT|LVCF_WIDTH;
            col.cx=px(140);
            col.pszText=const_cast<wchar_t*>(ptr(textColumn));
            ListView_InsertColumn(list,i,&col);
            ++i;
        }
        detail=child(L"EDIT",{},WS_TABSTOP|WS_BORDER|WS_VSCROLL|ES_MULTILINE|ES_READONLY|ES_AUTOVSCROLL,detailId);
        entries();
        filter();
    }
    void layout(int width,int height) {
        if (!list || width<px(560) || height<px(320)) return;
        const int gutter=px(16), left=width*59/100;
        MoveWindow(heading,gutter,px(12),width-2*gutter,px(30),TRUE);
        MoveWindow(group,gutter,px(52),px(144),px(180),TRUE);
        MoveWindow(search,px(174),px(52),width-px(364),px(26),TRUE);
        MoveWindow(count,width-px(180),px(54),px(160),px(25),TRUE);
        MoveWindow(list,gutter,px(92),left-gutter,height-px(108),TRUE);
        MoveWindow(detail,left+gutter,px(92),width-left-2*gutter,height-px(108),TRUE);
        ListView_SetColumnWidth(list,0,px(130));
        ListView_SetColumnWidth(list,1,qMax(px(160),left-px(354)));
        ListView_SetColumnWidth(list,2,px(178));
    }
    void notify(NMHDR* header) {
        if (header->hwndFrom!=list) return;
        if (header->code==LVN_GETDISPINFOW) {
            auto& info=reinterpret_cast<NMLVDISPINFOW*>(header)->item;
            if ((info.mask&LVIF_TEXT) && size_t(info.iItem)<visible.size() && unsigned(info.iSubItem)<3)
                lstrcpynW(info.pszText,ptr(visible[info.iItem]->columns[info.iSubItem]),info.cchTextMax);
        } else if (header->code==LVN_ITEMCHANGED) {
            int index=ListView_GetNextItem(list,-1,LVNI_SELECTED);
            if (size_t(index)<visible.size()) {
                SetWindowTextW(detail,ptr(visible[index]->describe()));
            }
        }
    }
    static LRESULT CALLBACK dispatch(HWND w,UINT msg,WPARAM a,LPARAM b) {
        auto self=reinterpret_cast<Window*>(GetWindowLongPtrW(w,GWLP_USERDATA));
        if (msg==WM_NCCREATE) {
            self=static_cast<Window*>(reinterpret_cast<CREATESTRUCTW*>(b)->lpCreateParams);
            self->frame=w;
            SetWindowLongPtrW(w,GWLP_USERDATA,reinterpret_cast<LONG_PTR>(self));
        }
        if (self) switch (msg) {
        case WM_CREATE: self->initialize(); return 0;
        case WM_SIZE: self->layout(LOWORD(b),HIWORD(b));return 0;
        case WM_GETMINMAXINFO: reinterpret_cast<MINMAXINFO*>(b)->ptMinTrackSize={self->px(760),self->px(420)};return 0;
        case WM_COMMAND:
            if (LOWORD(a)==groupId && HIWORD(a)==CBN_SELCHANGE) self->filter();
            if (LOWORD(a)==searchId && HIWORD(a)==EN_CHANGE) SetTimer(w,1,180,nullptr);
            break;
        case WM_TIMER: KillTimer(w,1); self->filter(); return 0;
        case WM_NOTIFY: self->notify(reinterpret_cast<NMHDR*>(b));break;
        case WM_DESTROY: PostQuitMessage(0);return 0;
        }
        return DefWindowProcW(w,msg,a,b);
    }
public:
    explicit Window(const QJsonObject& data) : report(data) {}
    ~Window() { DeleteObject(normal);DeleteObject(title); }
    HWND create() {
        SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_SYSTEM_AWARE);
        dpi=int(GetDpiForSystem());
        INITCOMMONCONTROLSEX controls{sizeof(controls),ICC_LISTVIEW_CLASSES|ICC_STANDARD_CLASSES};
        InitCommonControlsEx(&controls);
        WNDCLASSW cls{};
        cls.lpfnWndProc=dispatch;
        cls.hInstance=GetModuleHandleW(nullptr);
        cls.lpszClassName=viewer;
        cls.hCursor=LoadCursorW(nullptr,IDC_ARROW);
        cls.hbrBackground=GetSysColorBrush(COLOR_WINDOW);
        check(RegisterClassW(&cls)!=0,"Cannot register viewer");
        const auto caption=tr("Vortex Bridge — saved report","Vortex Bridge — сохранённый отчёт");
        check(CreateWindowExW(0,viewer,ptr(caption),WS_OVERLAPPEDWINDOW|WS_CLIPCHILDREN,CW_USEDEFAULT,CW_USEDEFAULT,
            qMin(px(1260),GetSystemMetrics(SM_CXSCREEN)-px(40)),qMin(px(780),GetSystemMetrics(SM_CYSCREEN)-px(60)),
            nullptr,nullptr,cls.hInstance,this)!=nullptr,"Cannot create report window");
        return frame;
    }
    int show() {
        create();
        ShowWindow(frame,SW_SHOW);
        if (!IsWindowVisible(frame)) ShowWindow(frame,SW_SHOW);
        MSG m{};
        while (GetMessageW(&m,nullptr,0,0)>0) {
            if (m.message==WM_KEYDOWN && m.wParam=='F' && GetKeyState(VK_CONTROL)<0) { SetFocus(search);continue; }
            if (!IsDialogMessageW(frame,&m)) { TranslateMessage(&m); DispatchMessageW(&m); }
        }
        return 0;
    }
};
}

int openReport(QString path, QJsonObject (*read)(QFile&)) {
    try {
        if (path.isEmpty()) {
            wchar_t name[32768]{};
            OPENFILENAMEW dialog{};
            dialog.lStructSize=sizeof(dialog);
            dialog.lpstrFile=name;
            dialog.nMaxFile=std::size(name);
            dialog.lpstrFilter=L"Vortex Bridge (*.json)\0*.json\0\0";
            dialog.Flags=OFN_FILEMUSTEXIST|OFN_NOCHANGEDIR|OFN_EXPLORER;
            if (!GetOpenFileNameW(&dialog)) return CommDlgExtendedError() ? 1 : 0;
            path=QString::fromWCharArray(name);
        }
        QFile file(path);
        check(file.open(QIODevice::ReadOnly),"Cannot open report");
        const auto report=read(file);
        file.close();
        check(report.value("schema")=="vortex-bridge/report/1" && report.value("files").isArray(),
              "Expected a Vortex Bridge report");
        return Window(report).show();
    } catch (const std::exception& e) {
        MessageBoxW(nullptr,ptr(QString::fromUtf8(e.what())),L"Vortex Bridge",MB_ICONERROR|MB_OK);
        return 1;
    }
}
}
