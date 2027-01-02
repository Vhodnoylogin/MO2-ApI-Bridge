#include "mo2_archive.h"
#include <QCoreApplication>
#include <QFile>
#include <QDir>
#include <QScopeGuard>
#include <Windows.h>
#include <wrl/client.h>
#include <initguid.h>
#include <7zip/Archive/IArchive.h>
#pragma comment(lib,"ole32.lib")
#pragma comment(lib,"oleaut32.lib")

namespace bridge::install {
namespace {
void check(bool valid) {
    if (!valid) throw std::invalid_argument("Unsupported archive or unsafe member");
}

// A fresh stream per request. The caller keeps the physical archive read-locked.
class Input final : public IInStream {
    LONG refs = 1;
    QDeadlineTimer limit;
public:
    QFile file;
    Input(const QString& path, QDeadlineTimer timer): limit(timer),file(path) {
        check(file.open(QIODevice::ReadOnly));
    }
    STDMETHODIMP QueryInterface(REFIID id, void** out) noexcept override {
        if (!out) return E_POINTER;
        *out = nullptr;
        if (id != IID_IUnknown && id != IID_IInStream && id != IID_ISequentialInStream) return E_NOINTERFACE;
        *out = static_cast<IInStream*>(this);
        AddRef();
        return S_OK;
    }
    STDMETHODIMP_(ULONG) AddRef() noexcept override { return InterlockedIncrement(&refs); }
    STDMETHODIMP_(ULONG) Release() noexcept override {
        const auto n = InterlockedDecrement(&refs);
        if (!n) delete this;
        return n;
    }
    STDMETHODIMP Read(void* buffer, UInt32 size, UInt32* done) noexcept override {
        if (done) *done = 0;
        if (limit.hasExpired()) return E_ABORT;
        const auto n = file.read(static_cast<char*>(buffer),size);
        if (n < 0) return E_FAIL;
        if (done) *done = UInt32(n);
        return S_OK;
    }
    STDMETHODIMP Seek(Int64 offset, UInt32 origin, UInt64* pos) noexcept override {
        const auto base = origin == 0 ? 0 : origin == 1 ? file.pos() : file.size();
        if (origin > 2 || base < 0 || offset < -base || offset > INT64_MAX-base ||
            !file.seek(base + offset)) return E_INVALIDARG;
        if (pos) *pos = UInt64(base + offset);
        return S_OK;
    }
};
struct Property : PROPVARIANT {
    Property(IInArchive* reader, PROPID key, UInt32 index = UINT32_MAX) : PROPVARIANT{} {
        const auto hr = index == UINT32_MAX ? reader->GetArchiveProperty(key,this) :
                                              reader->GetProperty(index,key,this);
        if (hr != S_OK) { PropVariantClear(this); check(false); }
    }
    Property(const Property&) = delete;
    ~Property() { PropVariantClear(this); }
    quint64 number(quint64 fallback=0) const {
        if (vt == VT_EMPTY) return fallback;
        if (vt == VT_UI4) return ulVal;
        if (vt == VT_UI8) return uhVal.QuadPart;
        if (vt == VT_BOOL) return boolVal != VARIANT_FALSE;
        check(false);
        return 0;
    }
    QString name() const {
        check(vt == VT_BSTR && bstrVal && SysStringLen(bstrVal) <= 32767);
        return QString::fromWCharArray(bstrVal,SysStringLen(bstrVal)).replace('\\','/');
    }
};
}

archives::Inventory inspectProperties(const QString& path, const QDeadlineTimer& deadline) {
    const auto dll = QDir::toNativeSeparators(QCoreApplication::applicationDirPath()+"/dlls/7z.dll");
    const auto handle = GetModuleHandleW(dll.toStdWString().c_str());
    check(handle != nullptr);
    const auto create = reinterpret_cast<Func_CreateObject>(GetProcAddress(handle,"CreateObject"));
    check(create != nullptr);
    Microsoft::WRL::ComPtr<Input> stream;
    stream.Attach(new Input(path,deadline));
    const auto prefix = stream->file.peek(8);
    // Handler IDs in the MO2 2.5.2 codec. Do not open nested or split formats.
    const Byte id = prefix.startsWith("PK") ? 1 : prefix.startsWith("7z\xBC\xAF\x27\x1C") ? 7 :
        prefix.startsWith(QByteArray("Rar!\x1A\x07\x00",7)) ? 3 :
        prefix.startsWith(QByteArray("Rar!\x1A\x07\x01\x00",8)) ? 0xcc : 0;
    check(id != 0);
    const GUID cls = {k_7zip_GUID_Data1,k_7zip_GUID_Data2,k_7zip_GUID_Data3_Common,
                      {0x10,0,0,1,0x10,id,0,0}};
    Microsoft::WRL::ComPtr<IInArchive> arc;
    check(create(&cls,&IID_IInArchive,reinterpret_cast<void**>(arc.GetAddressOf())) == S_OK && arc);
    const UInt64 start = 0;
    check(arc->Open(stream.Get(),&start,nullptr) == S_OK);
    auto close = qScopeGuard([&]{ arc->Close(); });
    for (auto key : {kpidIsVolume,kpidEncrypted,kpidErrorFlags,kpidNumErrors})
        check(!Property(arc.Get(),key).number());
    check(Property(arc.Get(),kpidNumVolumes).number(1) == 1);
    UInt32 total = 0;
    check(arc->GetNumberOfItems(&total) == S_OK && total && total <= 150000);
    archives::Inventory entries;
    qsizetype chars = 0;
    for (UInt32 i=0;i<total;++i) {
        check(!deadline.hasExpired());
        for (auto key : {kpidEncrypted,kpidSplitBefore,kpidSplitAfter,kpidIsAltStream,kpidIsAnti,kpidIsDeleted})
            check(!Property(arc.Get(),key,i).number());
        for (auto key : {kpidSymLink,kpidHardLink,kpidCopyLink,kpidNtReparse})
            check(Property(arc.Get(),key,i).vt == VT_EMPTY);
        if (id == 3 || id == 0xcc) check(Property(arc.Get(),kpidVolumeIndex,i).vt == VT_EMPTY);
        const auto attr = Property(arc.Get(),kpidAttrib,i).number();
        const auto mode = Property(arc.Get(),kpidPosixAttrib,i).number();
        // A Windows ZIP can carry just the source file's 0x420 attributes
        // (observed on HairColourSyncNG). The pinned MO2 callback only writes
        // an ordinary stream. Link properties and Unix link modes still fail,
        // and the materialized file must pass the independent NTFS check.
        if (attr & FILE_ATTRIBUTE_REPARSE_POINT)
            check(id == 1 && attr == (FILE_ATTRIBUTE_ARCHIVE | FILE_ATTRIBUTE_REPARSE_POINT) &&
                  !mode && !Property(arc.Get(),kpidIsDir,i).number());
        check((mode & 0170000) != 0120000 && ((attr >> 16) & 0170000) != 0120000);
        const auto name = Property(arc.Get(),kpidPath,i).name();
        chars += name.size();
        const bool dir = Property(arc.Get(),kpidIsDir,i).number() != 0;
        const auto size = Property(arc.Get(),kpidSize,i).number(dir ? 0 : UINT64_MAX);
        check(size <= INT64_MAX && chars <= (32 << 20));
        entries.append(archives::Entry{name,qint64(size),dir});
    }
    return entries;
}
}
