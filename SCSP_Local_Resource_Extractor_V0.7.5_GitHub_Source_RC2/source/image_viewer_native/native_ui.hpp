// Fix3 presentation-only style, based on the application's own Fix1 Tk viewer.
// All distances are nominal 96-DPI physical pixels; image pixels are never scaled here.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <string>

namespace viewer_ui {
constexpr unsigned background=0x202020;
constexpr unsigned active=0x444444;
constexpr unsigned text=0xDDDDDD;
constexpr unsigned arrow=0xFFFFFF;
constexpr unsigned disabled=0x808080;
constexpr int arrow_points=22;
constexpr int status_points=9;
constexpr int message_points=11;
constexpr int side96=44;
constexpr int bar96=24;
constexpr int padding96=12;
inline int px(int nominal,int dpi) {
    return std::max(1,static_cast<int>(std::lround(nominal*std::max(1,dpi)/96.0)));
}
struct Chrome {
    int side,bar,pad;
};
inline Chrome chrome(int dpi) {
    return {px(side96,dpi),px(bar96,dpi),px(padding96,dpi)};
}
// Clamp for transient very small client sizes; normal windows are >=320x240.
struct Layout {int side,bar,pad,vw,vh;};
inline Layout layout(int w,int h,Chrome c) {
    int side=std::min(c.side,std::max(0,(w-1)/2));
    int bar=std::min(c.bar,std::max(0,h-1));
    int pad=std::min(c.pad,std::max(0,(w-1)/2));
    return {side,bar,pad,std::max(1,w-2*side),std::max(1,h-bar)};
}
inline std::wstring grouped(uint32_t n) {
    auto value=std::to_wstring(n);
    for(int i=static_cast<int>(value.size())-3;i>0;i-=3)value.insert(static_cast<size_t>(i),1,L',');
    return value;
}
inline std::wstring position(uint32_t index,uint32_t count) {
    return index?grouped(index)+L" / "+grouped(count):L"";
}
// Exact field sequence/separators from Fix1. Hardware diagnostics remain in the run log.
inline std::wstring status(unsigned w,unsigned h,double scale,uint32_t index,uint32_t count) {
    return std::to_wstring(w)+L" × "+std::to_wstring(h)+L"    "+
        std::to_wstring(static_cast<int>(std::lround(scale*100)))+L"%    "+position(index,count);
}
}
