// V0.7.5 page protocol. Displayed identity stays separate in App.
#pragma once
#include <cstdint>
namespace page_state {
constexpr uint32_t kResizeFlag=1, kNewSequenceFlag=2, kErrorFlag=4, kLoadingFlag=8;
constexpr unsigned kNavShift=4;
constexpr uint32_t kNavMax=(1u<<28)-1;
struct Cursor {
    uint32_t generation=0,epoch=0,serial=0,index=0,count=0;
    bool final=false;
    // New sequence can supersede outstanding local navigation. Otherwise
    // reject frames sent before the newest local navigation was acknowledged.
    bool accept(uint32_t g,uint32_t i,uint32_t n,uint32_t flags) {
        if(g<generation || i>n)return false;
        const bool fresh=(flags&kNewSequenceFlag)&&g!=epoch;
        const uint32_t ack=flags>>kNavShift;
        if(!fresh && (ack<serial || (g==generation&&final)))return false;
        if(fresh){epoch=g;serial=ack;}
        else if(ack>serial)serial=ack;
        generation=g;index=i;count=n;final=!(flags&kLoadingFlag);return true;
    }
    bool can(int direction) const {
        return serial<kNavMax && index>0 && (direction<0?index>1:index<count);
    }
    bool step(int direction) {
        if(!can(direction))return false;
        if(direction<0)--index;else ++index;
        ++serial;return true;
    }
};
}
