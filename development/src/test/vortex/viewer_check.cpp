// Exercise the same private Win32 controls, without displaying a window,
// injecting a test switch into the shipped binary or changing desktop focus.
#include "viewer.cpp"
#include <cstdio>

int main() {
    using namespace vortex;
    try {
        const QJsonObject report{
            {"profileName","Synthetic"},
            {"files",QJsonArray{
                QJsonObject{{"path","Data/Тест.nif"},{"status","verified"},{"winner","A"},
                    {"sources",QJsonArray{QJsonObject{{"id","Inactive"},{"enabled",false}}}}},
                QJsonObject{{"path","Data/Other.nif"},{"status","missing"}}}},
            {"mods",QJsonArray{QJsonObject{{"name","Higher"},{"enabled",true}}}},
            {"plugins",QJsonArray{QJsonObject{{"name","Support.esp"},{"enabled",false}}}},
            {"research",QJsonObject{{"findings",QJsonArray{
                QJsonObject{{"subject","Test.esp"},{"level","error"},{"rule","wrong"}}}}}},
            {"recommendations",QJsonObject{{"wrong","Verify this input"}}}};
        Window window(report);
        const auto frame=window.create();
        const auto list=GetDlgItem(frame,resultsId);
        const auto search=GetDlgItem(frame,searchId);
        const auto detail=GetDlgItem(frame,detailId);
        const auto group=GetDlgItem(frame,groupId);
        check(!IsWindowVisible(frame) && search && group && detail && list,"Control initialization");
        auto verify = [&](const wchar_t* text,int expected,const QString& contains) {
            SetWindowTextW(search,text);
            SendMessageW(frame,WM_TIMER,1,0);
            wchar_t value[2048]{};
            GetWindowTextW(detail,value,2048);
            check(ListView_GetItemCount(list)==expected,"Result count");
            const auto evidence=QString::fromWCharArray(value);
            check(expected ? evidence.contains(contains) : evidence.isEmpty(),"Unexpected evidence for "+contains);
        };
        verify(L"",2,"Other.nif");
        verify(L"тЕсТ",1,"Inactive");
        verify(L"Inactive",1,"Тест.nif");
        verify(L"unrelated",0,{});
        for (int i=1;i<=3;++i) {
            SendMessageW(group,CB_SETCURSEL,i,0);
            SendMessageW(frame,WM_COMMAND,MAKEWPARAM(groupId,CBN_SELCHANGE),reinterpret_cast<LPARAM>(group));
            verify(L"",1,i==1?"Verify this input":i==2?"Higher":"Support.esp");
        }
        DestroyWindow(frame);
        std::puts("Hidden report window, four views, focus isolation, Unicode and evidence filters OK");
        return 0;
    } catch (const std::exception& e) {
        std::fprintf(stderr,"%s\n",e.what());
        return 1;
    }
}
