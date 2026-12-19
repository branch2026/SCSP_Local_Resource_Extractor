// SCSP Local Resource Extractor V0.7.5; preserve Fix1 UI and Direct2D zoom, optimize page changes.
#define NOMINMAX
#include <windows.h>
#include <windowsx.h>
#include <d2d1.h>
#include <wrl/client.h>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdint>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>
#include <limits>
#include "native_math.hpp"
#include "frame_clock.hpp"
#include "native_ui.hpp"
#include "page_state.hpp"
#ifndef CREATE_WAITABLE_TIMER_HIGH_RESOLUTION
#define CREATE_WAITABLE_TIMER_HIGH_RESOLUTION 0x00000002
#endif
using Microsoft::WRL::ComPtr;
using Clock=std::chrono::steady_clock;
static double now(){return std::chrono::duration<double>(Clock::now().time_since_epoch()).count();}
static constexpr UINT INPUT_READY=WM_APP+1, PIPE_END=WM_APP+2;
static constexpr uint64_t MAX_PIXELS=16777216;
static constexpr uint32_t MAGIC=0x33565343; // CSV3 little endian
struct Header {uint32_t magic,kind,generation,w,h,index,count,flags,titleSize;};
static_assert(sizeof(Header)==36);
struct Packet {Header h{};std::wstring title;std::vector<uint8_t> pixels;};
static void event(const char* s){std::puts(s);std::fflush(stdout);}
static std::wstring wide(const std::string& text){
    if(text.empty())return L"";
    int n=MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,text.data(),(int)text.size(),nullptr,0);
    if(n<=0)return L"Invalid UTF-8";
    std::wstring result(n,L'\0');MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,text.data(),(int)text.size(),result.data(),n);return result;
}
static COLORREF uiColor(unsigned rgb){return RGB((rgb>>16)&255,(rgb>>8)&255,rgb&255);}
static int windowDpi(){HDC dc=GetDC(nullptr);if(!dc)return 96;int dpi=GetDeviceCaps(dc,LOGPIXELSX);ReleaseDC(nullptr,dc);return dpi>0?dpi:96;}
static HFONT uiFont(int points,int dpi,const wchar_t* face){
    return CreateFontW(-MulDiv(points,dpi,72),0,0,0,FW_NORMAL,FALSE,FALSE,FALSE,
                       DEFAULT_CHARSET,OUT_DEFAULT_PRECIS,CLIP_DEFAULT_PRECIS,CLEARTYPE_QUALITY,
                       DEFAULT_PITCH|FF_DONTCARE,face);
}
static HICON ownerIcon(HWND owner,bool requestSmallIcon){
    HWND root=GetAncestor(owner,GA_ROOT);if(!root)root=owner;if(!IsWindow(root))return nullptr;
    // Tk's feather icon belongs to the top-level wrapper, not always winfo_id().
    // Copy it rather than taking ownership; bound any cross-process message wait.
    DWORD_PTR result=0;
    WPARAM requests[2]={static_cast<WPARAM>(requestSmallIcon?ICON_SMALL:ICON_BIG),static_cast<WPARAM>(requestSmallIcon?ICON_SMALL2:ICON_SMALL)};
    for(WPARAM request:requests){
        result=0;
        if(SendMessageTimeoutW(root,WM_GETICON,request,0,SMTO_ABORTIFHUNG|SMTO_BLOCK,100,&result)&&result)
            if(auto icon=CopyIcon(reinterpret_cast<HICON>(result)))return icon;
    }
    auto icon=reinterpret_cast<HICON>(GetClassLongPtrW(root,requestSmallIcon?GCLP_HICONSM:GCLP_HICON));
    return icon?CopyIcon(icon):nullptr;
}
struct App {
    HWND hwnd=nullptr,view=nullptr,prev=nullptr,nextButton=nullptr,status=nullptr,owner=nullptr;
    int dpi=96; viewer_ui::Chrome chrome=viewer_ui::chrome(96);
    HBRUSH chromeBrush=nullptr;HFONT arrowFont=nullptr,statusFont=nullptr,messageFont=nullptr;
    HICON smallIcon=nullptr,largeIcon=nullptr;
    void initChrome(){
        dpi=windowDpi();chrome=viewer_ui::chrome(dpi);
        chromeBrush=CreateSolidBrush(uiColor(viewer_ui::background));
        arrowFont=uiFont(viewer_ui::arrow_points,dpi,L"Arial");
        statusFont=uiFont(viewer_ui::status_points,dpi,L"Segoe UI");
        messageFont=uiFont(viewer_ui::message_points,dpi,L"Microsoft YaHei UI");
    }
    HFONT font(HFONT f)const{return f?f:(HFONT)GetStockObject(DEFAULT_GUI_FONT);}
    void applyIcons(){
        smallIcon=ownerIcon(owner,true);largeIcon=ownerIcon(owner,false);
        if(!smallIcon&&largeIcon)smallIcon=CopyIcon(largeIcon);
        if(!largeIcon&&smallIcon)largeIcon=CopyIcon(smallIcon);
        if(smallIcon)SendMessageW(hwnd,WM_SETICON,ICON_SMALL,(LPARAM)smallIcon);
        if(largeIcon)SendMessageW(hwnd,WM_SETICON,ICON_BIG,(LPARAM)largeIcon);
    }
    void releaseChrome(){
        for(HFONT f:{arrowFont,statusFont,messageFont})if(f)DeleteObject(f);
        if(smallIcon)DestroyIcon(smallIcon);if(largeIcon)DestroyIcon(largeIcon);
        // The registered parent class owns its background brush until class/process exit.
    }
    void drawNavigation(const DRAWITEMSTRUCT& item){
        auto dc=item.hDC; auto r=item.rcItem; int saved=SaveDC(dc);
        bool off=(item.itemState&ODS_DISABLED)!=0;
        bool pressed=!off&&(item.itemState&(ODS_SELECTED|ODS_HOTLIGHT))!=0;
        SetDCBrushColor(dc,uiColor(pressed?viewer_ui::active:viewer_ui::background));
        FillRect(dc,&r,(HBRUSH)GetStockObject(DC_BRUSH));
        SetBkMode(dc,TRANSPARENT);SetTextColor(dc,uiColor(off?viewer_ui::disabled:viewer_ui::arrow));
        auto old=SelectObject(dc,font(arrowFont));
        wchar_t label[2]={item.CtlID==1?L'‹':L'›',L'\0'};
        DrawTextW(dc,label,-1,&r,DT_CENTER|DT_VCENTER|DT_SINGLELINE|DT_NOPREFIX);
        SelectObject(dc,old);if(saved)RestoreDC(dc,saved);
    }
    ComPtr<ID2D1Factory> factory;ComPtr<ID2D1HwndRenderTarget> rt;ComPtr<ID2D1Bitmap> bitmap;
    Geometry geom{{1,1},{1,1}}; State state{1,{0,0}}; Motion motion{};
    std::vector<uint8_t> pixels; std::wstring title=L"图片查看器",message=L"正在读取原图…";
    page_state::Cursor page;
    uint32_t index=0,count=0,paintGeneration=0,reportedGeneration=0;bool anim=false,drag=false,fit=true,failed=false,shown=false;
    Point dragStart{},dragOrigin{}; double due=0,frameHz=60;
    std::vector<double> draws,gaps;double lastDraw=0;unsigned uploads=0;
    void metrics(){
        if(draws.empty())return;
        auto pct=[](std::vector<double>& v){if(v.empty())return 0.;std::sort(v.begin(),v.end());return v[(size_t)std::ceil(v.size()*.95)-1];};
        double draw95=pct(draws),gap95=pct(gaps);
        std::printf("METRICS frames=%zu gaps=%zu draw_p95_ms=%.3f gap_p95_ms=%.3f target_pct=%.3f hz=%.0f uploads=%u\n",draws.size(),gaps.size(),draw95,gap95,state.s*100,frameHz,uploads);
        std::fflush(stdout);draws.clear();gaps.clear();lastDraw=0;
    }
    std::mutex mutex;std::unique_ptr<Packet> pending;bool notified=false;std::atomic<bool> stopped{false};std::thread reader;
    void fail(HRESULT hr,const char* stage){
        if(failed)return;failed=true;std::printf("FAIL %s 0x%08lX\n",stage,(unsigned long)hr);std::fflush(stdout);
        if(hwnd&&IsWindow(hwnd))DestroyWindow(hwnd);
    }
    void measureHz(){
        MONITORINFOEXW mi{};mi.cbSize=sizeof(mi);DEVMODEW dm{};dm.dmSize=sizeof(dm);
        if(GetMonitorInfoW(MonitorFromWindow(hwnd,MONITOR_DEFAULTTONEAREST),reinterpret_cast<MONITORINFO*>(&mi))&&EnumDisplaySettingsW(mi.szDevice,ENUM_CURRENT_SETTINGS,&dm))
            frameHz=dm.dmDisplayFrequency>=24?std::clamp((double)dm.dmDisplayFrequency,24.,360.):60.;
    }
    void buttons(){
        EnableWindow(prev,page.can(-1));EnableWindow(nextButton,page.can(1));
        // Restore Fix1 field order and spacing. READY HARDWARE / METRICS remain in the log.
        std::wstring s=message.empty()?viewer_ui::status((unsigned)geom.size.x,(unsigned)geom.size.y,
            (anim?motion.b.s:state.s),index,count):
            (message==L"正在读取原图…"?message:viewer_ui::position(index,count));
        SetWindowTextW(status,s.c_str());
    }
    HRESULT upload(){
        bitmap.Reset();if(pixels.empty())return S_OK;
        if(geom.size.x>rt->GetMaximumBitmapSize()||geom.size.y>rt->GetMaximumBitmapSize())return E_INVALIDARG;
        auto props=D2D1::BitmapProperties(D2D1::PixelFormat(DXGI_FORMAT_B8G8R8A8_UNORM,D2D1_ALPHA_MODE_PREMULTIPLIED),96,96);
        HRESULT hr=rt->CreateBitmap(D2D1::SizeU((UINT)geom.size.x,(UINT)geom.size.y),pixels.data(),(UINT)geom.size.x*4,&props,bitmap.ReleaseAndGetAddressOf());if(SUCCEEDED(hr))++uploads;return hr;
    }
    HRESULT ensure(){
        if(rt)return S_OK;
        RECT rc{};GetClientRect(view,&rc);if(rc.right<=0||rc.bottom<=0)return S_FALSE;
        auto props=D2D1::RenderTargetProperties(D2D1_RENDER_TARGET_TYPE_HARDWARE,D2D1::PixelFormat(),96,96);
        HRESULT hr=factory->CreateHwndRenderTarget(props,D2D1::HwndRenderTargetProperties(view,D2D1::SizeU(rc.right,rc.bottom)),rt.ReleaseAndGetAddressOf());
        if(SUCCEEDED(hr))hr=upload();return hr;
    }
    bool paint(){
        if(!view||IsIconic(hwnd)||failed)return false;
        const double firstStart=paintGeneration!=reportedGeneration?now():0.;
        HRESULT hr=ensure();if(hr==S_FALSE)return false;if(FAILED(hr)){fail(hr,"hardware_target/upload");return false;}
        rt->BeginDraw();rt->Clear(D2D1::ColorF(32.f/255,32.f/255,32.f/255,1.f));
        if(bitmap){auto r=D2D1::RectF((float)state.o.x,(float)state.o.y,(float)(state.o.x+geom.size.x*state.s),(float)(state.o.y+geom.size.y*state.s));
            rt->DrawBitmap(bitmap.Get(),r,1.f,D2D1_BITMAP_INTERPOLATION_MODE_LINEAR);}
        hr=rt->EndDraw();
        if(hr==D2DERR_RECREATE_TARGET){bitmap.Reset();rt.Reset();InvalidateRect(view,nullptr,FALSE);}
        else if(FAILED(hr))fail(hr,"EndDraw");
        if(SUCCEEDED(hr)&&bitmap&&paintGeneration!=reportedGeneration){
            reportedGeneration=paintGeneration;
            std::printf("PAGE_DRAW %u draw_ms=%.3f\n",reportedGeneration,(now()-firstStart)*1000);std::fflush(stdout);
        }
        return SUCCEEDED(hr);
    }
    void layout(){
        if(!view||!prev||!nextButton||!status)return;
        RECT r{};GetClientRect(hwnd,&r);int w=r.right,h=r.bottom;if(w<=0||h<=0)return;
        auto l=viewer_ui::layout(w,h,chrome);
        MoveWindow(prev,0,0,l.side,l.vh,TRUE);MoveWindow(nextButton,w-l.side,0,l.side,l.vh,TRUE);
        MoveWindow(status,l.pad,h-l.bar,std::max(1,w-2*l.pad),l.bar,TRUE);
        MoveWindow(view,l.side,0,l.vw,l.vh,TRUE);
        // Paint the exposed status padding when a resized child leaves an old rectangle.
        RECT barRect{0,h-l.bar,w,h};InvalidateRect(hwnd,&barRect,TRUE);
    }
    void resize(UINT w,UINT h){
        if(!w||!h)return;metrics();geom.vp={(double)w,(double)h};
        if(anim){state=motion.b;anim=false;}
        state=fit?geom.fit():geom.clamp(state);
        if(rt){auto hr=rt->Resize(D2D1::SizeU(w,h));if(hr==D2DERR_RECREATE_TARGET){bitmap.Reset();rt.Reset();}
            else if(FAILED(hr)){fail(hr,"Resize");return;}}
        InvalidateRect(view,nullptr,FALSE);if(status)buttons();
    }
    void initialSize(){
        if(IsZoomed(hwnd))return;
        MONITORINFO mi{};mi.cbSize=sizeof(mi);
        HMONITOR mon=MonitorFromWindow(shown?hwnd:owner,MONITOR_DEFAULTTONEAREST);
        if(!GetMonitorInfoW(mon,&mi))return;
        RECT work=mi.rcWork,r{0,0,std::max<LONG>(320,(LONG)geom.size.x+2*chrome.side),std::max<LONG>(240,(LONG)geom.size.y+chrome.bar)};
        AdjustWindowRectEx(&r,WS_OVERLAPPEDWINDOW|WS_CLIPCHILDREN,FALSE,0);
        int w=std::min(r.right-r.left,work.right-work.left),h=std::min(r.bottom-r.top,work.bottom-work.top);
        SetWindowPos(hwnd,nullptr,work.left+(work.right-work.left-w)/2,work.top+(work.bottom-work.top-h)/2,w,h,SWP_NOZORDER|SWP_NOACTIVATE);
        measureHz();
    }
    void accept(){
        std::unique_ptr<Packet> p;{std::lock_guard<std::mutex> lock(mutex);p=std::move(pending);notified=false;}
        if(!p||failed||!page.accept(p->h.generation,p->h.index,p->h.count,p->h.flags))return;
        // Loading is a cursor acknowledgement only. Keep the prior texture,
        // title, size, zoom and displayed page identity until a valid new frame.
        if(p->h.flags&page_state::kLoadingFlag){
            if(pixels.empty()){
                message=p->title;buttons();InvalidateRect(view,nullptr,FALSE);
            }else buttons();
            return;
        }
        metrics();index=p->h.index;count=p->h.count;
        anim=drag=false;fit=true;if(GetCapture()==view)ReleaseCapture();
        if(p->h.kind==1){
            double start=now();
            pixels=std::move(p->pixels);geom.size={(double)p->h.w,(double)p->h.h};title=p->title;message.clear();
            state=geom.fit();
            {auto hr=rt?upload():ensure();if(FAILED(hr)){fail(hr,"image_upload");return;}}
            paintGeneration=p->h.generation;
            double uploadMs=(now()-start)*1000;
            SetWindowTextW(hwnd,title.c_str());buttons();
            if(p->h.flags&page_state::kResizeFlag)initialSize();
            state=geom.fit();
            std::printf("PAGE_UPLOAD %u upload_ms=%.3f\n",paintGeneration,uploadMs);std::fflush(stdout);
            if(!shown){ShowWindow(hwnd,SW_SHOWNORMAL);shown=true;}
            if(p->h.flags&page_state::kResizeFlag){ShowWindow(hwnd,IsZoomed(hwnd)?SW_SHOWMAXIMIZED:SW_SHOWNORMAL);SetForegroundWindow(hwnd);SetFocus(view);}
            std::printf("IMAGE %u\n",paintGeneration);std::fflush(stdout);
        }else{
            // Actual failure, not a loading notification: discard old image.
            bitmap.Reset();pixels.clear();paintGeneration=0;
            message=p->title;title=L"图片查看器";
            if(!shown&&(p->h.flags&page_state::kErrorFlag)){ShowWindow(hwnd,SW_SHOWNORMAL);shown=true;}
        }
        SetWindowTextW(hwnd,title.c_str());buttons();InvalidateRect(view,nullptr,FALSE);
    }
    void wheel(Point point,double steps){
        if(pixels.empty()||failed||steps==0)return;
        bool was=anim;double t=now();State last=anim?motion.b:state;
        auto m=target(state,last,geom,point,steps,t);
        // Don't cancel/restart a pending motion when a bound has already been reached.
        if(m.b.s==last.s&&m.b.o.x==last.o.x&&m.b.o.y==last.o.y)return;
        fit=false;motion=m;anim=true;due=begin_frame_clock(due,was,t,frameHz);buttons();
    }
    void tick(){
        if(!anim||failed)return;double t=now();if(t<due)return;
        State next=motion.value(t,geom);bool changed=next.s!=state.s||next.o.x!=state.o.x||next.o.y!=state.o.y;
        state=next;due=advance_deadline(due,t,frameHz);if(t>=motion.t0+Motion::duration)anim=false;
        if(changed&&!IsIconic(hwnd)){
            double start=now();ValidateRect(view,nullptr);bool ok=paint();double done=now();
            if(failed)return;
            if(ok){if(draws.size()<4096){draws.push_back((done-start)*1000);if(lastDraw>0)gaps.push_back((done-lastDraw)*1000);}lastDraw=done;}
        }
        if(!anim)metrics();
    }
    void nav(int direction){
        if(page.step(direction)){
            std::printf("NAV %u %u %u\n",page.epoch,page.serial,page.index);std::fflush(stdout);
            buttons();
        }
    }
    bool readExact(void* data,size_t len){
        auto p=(uint8_t*)data;HANDLE in=GetStdHandle(STD_INPUT_HANDLE);
        while(len&&!stopped){DWORD read=0;DWORD n=(DWORD)std::min<size_t>(len,1<<20);
            if(!ReadFile(in,p,n,&read,nullptr)||!read)return false;p+=read;len-=read;}
        return len==0;
    }
    void readLoop(){
        try{while(!stopped){
            auto p=std::make_unique<Packet>();if(!readExact(&p->h,sizeof(Header)))break;
            const auto& h=p->h;
            if(h.magic!=MAGIC||(h.kind!=1&&h.kind!=2)||h.titleSize>16384||h.index>h.count||
                (h.kind==1&&(!h.w||!h.h||uint64_t(h.w)*h.h>MAX_PIXELS))||(h.kind==2&&(h.w||h.h))||(h.kind==1&&(h.flags&(page_state::kLoadingFlag|page_state::kErrorFlag))))break;
            std::string name(h.titleSize,'\0');if(!readExact(name.data(),name.size()))break;p->title=wide(name);
            if(h.kind==1){
                double start=now();p->pixels.resize(size_t(h.w)*h.h*4);if(!readExact(p->pixels.data(),p->pixels.size()))break;
                double received=now();
                // Convert straight RGBA to premultiplied BGRA, exactly once per image.
                for(size_t i=0;i<p->pixels.size();i+=4){auto* q=&p->pixels[i];unsigned a=q[3],r=q[0],g=q[1],b=q[2];
                    q[0]=(uint8_t)((b*a+127)/255);q[1]=(uint8_t)((g*a+127)/255);q[2]=(uint8_t)((r*a+127)/255);}
                std::printf("PAGE_RX %u read_ms=%.3f bgra_ms=%.3f\n",h.generation,(received-start)*1000,(now()-received)*1000);std::fflush(stdout);}
            {std::lock_guard<std::mutex> lock(mutex);pending=std::move(p);
                if(!notified){notified=true;if(!PostMessageW(hwnd,INPUT_READY,0,0))break;}}
        }}catch(...){}
        if(!stopped)PostMessageW(hwnd,PIPE_END,0,0);
    }
};
static App* app(HWND h){return reinterpret_cast<App*>(GetWindowLongPtrW(h,GWLP_USERDATA));}
static void setApp(HWND h,LPARAM lp){SetWindowLongPtrW(h,GWLP_USERDATA,reinterpret_cast<LONG_PTR>(reinterpret_cast<CREATESTRUCTW*>(lp)->lpCreateParams));}
static bool key(App* a,WPARAM w){
    if(w==VK_ESCAPE){event("CLOSE");DestroyWindow(a->hwnd);return true;}
    if(w==VK_LEFT||w==VK_UP||w==VK_RIGHT||w==VK_DOWN){a->nav(w==VK_LEFT||w==VK_UP?-1:1);return true;}return false;
}
static LRESULT CALLBACK canvas(HWND h,UINT msg,WPARAM wp,LPARAM lp){
    if(msg==WM_NCCREATE)setApp(h,lp);auto a=app(h);if(!a)return DefWindowProcW(h,msg,wp,lp);
    switch(msg){
    case WM_PAINT:{
        PAINTSTRUCT ps{};HDC dc=BeginPaint(h,&ps);
        if(a->pixels.empty()){
            RECT r{};GetClientRect(h,&r);
            FillRect(dc,&r,a->chromeBrush);SetBkMode(dc,TRANSPARENT);SetTextColor(dc,uiColor(viewer_ui::arrow));
            auto old=SelectObject(dc,a->font(a->messageFont));
            InflateRect(&r,-a->chrome.pad,-a->chrome.pad);
            if(r.right>r.left&&r.bottom>r.top){
                RECT measure=r;constexpr UINT flags=DT_CENTER|DT_WORDBREAK|DT_NOPREFIX;
                DrawTextW(dc,a->message.data(),-1,&measure,flags|DT_CALCRECT);
                r.top+=std::max<LONG>(0,((r.bottom-r.top)-(measure.bottom-measure.top))/2);
                DrawTextW(dc,a->message.data(),-1,&r,flags);
            }
            SelectObject(dc,old);EndPaint(h,&ps);
        }else{EndPaint(h,&ps);a->paint();}
        return 0;}
    case WM_ERASEBKGND:return 1;
    case WM_SIZE:if(a->view)a->resize(LOWORD(lp),HIWORD(lp));return 0;
    case WM_MOUSEWHEEL:{POINT p{GET_X_LPARAM(lp),GET_Y_LPARAM(lp)};ScreenToClient(h,&p);a->wheel({(double)p.x,(double)p.y},GET_WHEEL_DELTA_WPARAM(wp)/120.);return 0;}
    case WM_LBUTTONDOWN:
        a->metrics();SetFocus(h);if(!a->pixels.empty()){if(a->anim){a->state=a->motion.b;a->anim=false;}a->drag=true;a->dragStart={(double)GET_X_LPARAM(lp),(double)GET_Y_LPARAM(lp)};a->dragOrigin=a->state.o;SetCapture(h);InvalidateRect(h,nullptr,FALSE);}return 0;
    case WM_MOUSEMOVE:if(a->drag){a->state.o={a->dragOrigin.x+GET_X_LPARAM(lp)-a->dragStart.x,a->dragOrigin.y+GET_Y_LPARAM(lp)-a->dragStart.y};a->state=a->geom.clamp(a->state);InvalidateRect(h,nullptr,FALSE);}return 0;
    case WM_LBUTTONUP:a->drag=false;ReleaseCapture();return 0;
    case WM_CAPTURECHANGED:a->drag=false;return 0;
    case WM_KEYDOWN:if(key(a,wp))return 0;break;
    }return DefWindowProcW(h,msg,wp,lp);
}
static LRESULT CALLBACK wnd(HWND h,UINT msg,WPARAM wp,LPARAM lp){
    if(msg==WM_NCCREATE){setApp(h,lp);app(h)->hwnd=h;}auto a=app(h);if(!a)return DefWindowProcW(h,msg,wp,lp);
    switch(msg){
    case WM_SIZE:a->layout();return 0;
    case WM_GETMINMAXINFO:{auto p=reinterpret_cast<MINMAXINFO*>(lp);p->ptMinTrackSize={320,240};return 0;}
    case WM_MOVE:case WM_DISPLAYCHANGE:a->measureHz();break;
    case WM_SETFOCUS:if(a->view)SetFocus(a->view);return 0;
    case WM_MOUSEWHEEL:if(a->view)SendMessageW(a->view,msg,wp,lp);return 0;
    case WM_KEYDOWN:if(key(a,wp))return 0;break;
    case WM_DRAWITEM:{
        auto item=reinterpret_cast<const DRAWITEMSTRUCT*>(lp);
        if(item&&item->CtlType==ODT_BUTTON&&(item->CtlID==1||item->CtlID==2)){
            a->drawNavigation(*item);return TRUE;
        }
        break;}
    case WM_CTLCOLORSTATIC:
        if(reinterpret_cast<HWND>(lp)==a->status){
            auto dc=reinterpret_cast<HDC>(wp);SetTextColor(dc,uiColor(viewer_ui::text));
            SetBkColor(dc,uiColor(viewer_ui::background));SetBkMode(dc,OPAQUE);
            return reinterpret_cast<LRESULT>(a->chromeBrush);
        }
        break;
    case WM_COMMAND:if(HIWORD(wp)==BN_CLICKED){if(LOWORD(wp)==1)a->nav(-1);if(LOWORD(wp)==2)a->nav(1);SetFocus(a->view);return 0;}break;
    case INPUT_READY:a->accept();return 0;
    case PIPE_END:a->fail(E_FAIL,"pipe_closed");return 0;
    case WM_CLOSE:event("CLOSE");DestroyWindow(h);return 0;
    case WM_DESTROY:PostQuitMessage(0);return 0;
    }return DefWindowProcW(h,msg,wp,lp);
}
static int run(App& a){
    HANDLE timer=CreateWaitableTimerExW(nullptr,nullptr,CREATE_WAITABLE_TIMER_HIGH_RESOLUTION,TIMER_MODIFY_STATE|SYNCHRONIZE);
    bool highres=timer!=nullptr;
    if(!timer)timer=CreateWaitableTimerExW(nullptr,nullptr,0,TIMER_MODIFY_STATE|SYNCHRONIZE);
    if(!timer){a.fail(HRESULT_FROM_WIN32(GetLastError()),"timer");return 1;}
    std::printf("INFO timer_highres=%d pid=%lu\n",highres?1:0,(unsigned long)GetCurrentProcessId());std::fflush(stdout);
    bool quit=false;
    while(!quit&&IsWindow(a.hwnd)){
        MSG msg{};for(int i=0;i<64&&PeekMessageW(&msg,nullptr,0,0,PM_REMOVE);++i){
            if(msg.message==WM_QUIT){quit=true;break;}TranslateMessage(&msg);DispatchMessageW(&msg);}
        if(quit||!IsWindow(a.hwnd))break;a.tick();if(!IsWindow(a.hwnd))break;DWORD result;
        if(a.anim){LARGE_INTEGER rel{};rel.QuadPart=-static_cast<LONGLONG>(std::ceil(std::max(.0002,a.due-now())*1e7));
            if(!SetWaitableTimer(timer,&rel,0,nullptr,nullptr,FALSE)){a.fail(HRESULT_FROM_WIN32(GetLastError()),"SetWaitableTimer");break;}
            result=MsgWaitForMultipleObjectsEx(1,&timer,INFINITE,QS_ALLINPUT,MWMO_INPUTAVAILABLE);}
        else{CancelWaitableTimer(timer);result=MsgWaitForMultipleObjectsEx(0,nullptr,INFINITE,QS_ALLINPUT,MWMO_INPUTAVAILABLE);}
        if(result==WAIT_FAILED){a.fail(HRESULT_FROM_WIN32(GetLastError()),"wait");break;}
    }
    a.metrics();CancelWaitableTimer(timer);CloseHandle(timer);return a.failed?1:0;
}
int wmain(int argc,wchar_t** argv){
    SetProcessDPIAware();if(FAILED(CoInitializeEx(nullptr,COINIT_APARTMENTTHREADED)))return 2;App a;if(argc>1)a.owner=(HWND)(uintptr_t)_wcstoui64(argv[1],nullptr,10);
    auto hr=D2D1CreateFactory(D2D1_FACTORY_TYPE_SINGLE_THREADED,a.factory.GetAddressOf());if(FAILED(hr)){a.fail(hr,"factory");return 1;}
    HINSTANCE inst=GetModuleHandleW(nullptr);
    a.initChrome();if(!a.chromeBrush)return 2;
    WNDCLASSW wc{};wc.hInstance=inst;wc.hCursor=LoadCursorW(nullptr,IDC_ARROW);wc.lpfnWndProc=wnd;wc.lpszClassName=L"SCSPFix3Viewer";wc.hbrBackground=a.chromeBrush;
    if(!RegisterClassW(&wc))return 2;wc.lpfnWndProc=canvas;wc.lpszClassName=L"SCSPFix3Canvas";wc.hbrBackground=nullptr;if(!RegisterClassW(&wc))return 2;
    HWND h=CreateWindowExW(0,L"SCSPFix3Viewer",L"图片查看器",WS_OVERLAPPEDWINDOW|WS_CLIPCHILDREN,CW_USEDEFAULT,CW_USEDEFAULT,640,420,nullptr,nullptr,inst,&a);if(!h)return 2;
    a.applyIcons();
    std::printf("INFO ui_style=Fix1 dpi=%d side=%d bar=%d inherited_icon=%d\n",a.dpi,a.chrome.side,a.chrome.bar,(a.smallIcon||a.largeIcon)?1:0);std::fflush(stdout);
    a.view=CreateWindowExW(0,L"SCSPFix3Canvas",L"",WS_CHILD|WS_VISIBLE,0,0,1,1,h,nullptr,inst,&a);
    a.prev=CreateWindowExW(0,L"BUTTON",L"‹",WS_CHILD|WS_VISIBLE|BS_OWNERDRAW,0,0,1,1,h,(HMENU)(INT_PTR)1,inst,nullptr);
    a.nextButton=CreateWindowExW(0,L"BUTTON",L"›",WS_CHILD|WS_VISIBLE|BS_OWNERDRAW,0,0,1,1,h,(HMENU)(INT_PTR)2,inst,nullptr);
    a.status=CreateWindowExW(0,L"STATIC",L"",WS_CHILD|WS_VISIBLE|SS_CENTERIMAGE,0,0,1,1,h,nullptr,inst,nullptr);
    if(!a.view||!a.prev||!a.nextButton||!a.status)return 2;
    for(HWND c:{a.prev,a.nextButton})SendMessageW(c,WM_SETFONT,(WPARAM)a.font(a.arrowFont),TRUE);
    SendMessageW(a.status,WM_SETFONT,(WPARAM)a.font(a.statusFont),TRUE);
    a.layout();a.measureHz();a.buttons();
    hr=a.ensure();if(FAILED(hr)){a.fail(hr,"hardware_target");return 1;}
    event("READY HARDWARE");
    a.reader=std::thread([&]{a.readLoop();});int rc=run(a);
    // Reader may be blocked on the pipe. Signal stop before process teardown.
    a.stopped=true;
    // ExitProcess closes the input handle and terminates the reader atomically; do not let
    // a blocked pipe read prevent closing the viewer. Release GPU objects first.
    a.bitmap.Reset();a.rt.Reset();a.factory.Reset();a.releaseChrome();CoUninitialize();
    ExitProcess((UINT)rc);
}
