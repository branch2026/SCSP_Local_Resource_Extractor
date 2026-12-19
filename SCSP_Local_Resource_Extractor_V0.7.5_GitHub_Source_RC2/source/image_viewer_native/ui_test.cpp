// Independent portable tests of the exact presentation model used by the Win32 window.
#include "native_ui.hpp"
#include <cassert>
#include <iostream>

int main(){
    using namespace viewer_ui;
    assert(background==0x202020 && active==0x444444);
    assert(text==0xDDDDDD && arrow==0xFFFFFF && disabled==0x808080);
    assert(arrow_points==22 && status_points==9 && message_points==11);
    auto c=chrome(96);assert(c.side==44 && c.bar==24 && c.pad==12);
    c=chrome(120);assert(c.side==55 && c.bar==30 && c.pad==15);
    c=chrome(144);assert(c.side==66 && c.bar==36 && c.pad==18);
    c=chrome(192);assert(c.side==88 && c.bar==48 && c.pad==24);
    unsigned layouts=0;
    for(int dpi:{96,120,144,192})for(int w:{320,640,2008,2560,3840})for(int h:{240,420,1104,1440,2160}){
        auto l=layout(w,h,chrome(dpi));
        assert(l.vw+2*l.side==w && l.vh+l.bar==h && l.pad*2<w);
        assert(l.vw>0 && l.vh>0);
        ++layouts;
    }
    for(int dpi:{96,192})for(int w:{1,2,3,10,40})for(int h:{1,2,3,10,20}){
        auto l=layout(w,h,chrome(dpi));assert(l.vw+2*l.side==w && l.vh+l.bar==h);++layouts;
    }
    auto nominal=layout(2008,1104,chrome(96));assert(nominal.vw==1920 && nominal.vh==1080);
    assert(status(1920,1080,1,136,354)==L"1920 × 1080    100%    136 / 354");
    assert(status(4096,4096,8,1,54772)==L"4096 × 4096    800%    1 / 54,772");
    assert(status(4096,4096,.25,2,1000)==L"4096 × 4096    25%    2 / 1,000");
    assert(position(0,354).empty());
    assert(position(19334,54772)==L"19,334 / 54,772");
    assert(grouped(4294967295u)==L"4,294,967,295");
    std::cout<<"PASS: palette, typography, DPI, "<<layouts<<" layout cases, format, grouping\n";
}
