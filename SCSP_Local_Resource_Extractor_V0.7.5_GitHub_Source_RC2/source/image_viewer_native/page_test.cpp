#define ERROR 0
#define small char
#include "page_state.hpp"
#include <cassert>
#include <iostream>
using namespace page_state;
int main(){
    Cursor c;
    assert(!c.can(-1)&&!c.can(1));
    assert(c.accept(1,2,5,kNewSequenceFlag|kLoadingFlag|kResizeFlag));
    assert(c.epoch==1&&c.index==2&&c.serial==0&&!c.final);
    assert(c.accept(1,2,5,kNewSequenceFlag|kResizeFlag));
    assert(c.final);
    assert(!c.accept(1,2,5,kNewSequenceFlag|kLoadingFlag));
    assert(c.step(1)&&c.index==3&&c.serial==1);
    assert(c.step(1)&&c.index==4&&c.serial==2);
    assert(!c.accept(2,3,5,kLoadingFlag|(1u<<kNavShift)));
    assert(!c.accept(2,3,5,1u<<kNavShift));
    assert(c.accept(3,4,5,kLoadingFlag|(2u<<kNavShift)));
    assert(c.step(-1)&&c.index==3&&c.serial==3);
    assert(!c.accept(3,4,5,2u<<kNavShift));
    assert(c.accept(4,3,5,3u<<kNavShift));
    assert(c.final);
    assert(!c.accept(3,4,5,2u<<kNavShift));
    assert(c.step(-1)&&c.step(-1));
    assert(c.index==1&&!c.step(-1));
    assert(c.accept(7,1,5,kErrorFlag|(5u<<kNavShift)));
    assert(c.final&&c.can(1));
    assert(c.step(1));
    assert(c.accept(8,1,1,kNewSequenceFlag|kLoadingFlag|kResizeFlag));
    assert(c.epoch==8&&c.serial==0&&c.index==1);
    assert(!c.accept(7,2,5,6u<<kNavShift));
    assert(c.accept(8,1,1,kNewSequenceFlag|kResizeFlag));
    assert(!c.can(1)&&!c.can(-1));
    assert(!c.accept(9,2,1,0));
    assert(c.accept(10,0,0,kNewSequenceFlag|kLoadingFlag));
    assert(c.accept(10,0,0,kNewSequenceFlag|kErrorFlag));
    // Many rapid requests; every intermediate ACK must be rejected.
    Cursor d;assert(d.accept(1,1,2000,kNewSequenceFlag));
    for(uint32_t i=1;i<=1000;++i)assert(d.step(1));
    for(uint32_t i=1;i<1000;++i)assert(!d.accept(i+1,i+1,2000,i<<kNavShift));
    assert(d.accept(1001,1001,2000,1000u<<kNavShift));
    for(uint32_t i=1001;i<=2000;++i)assert(d.step(-1));
    assert(!d.step(-1));
    assert(d.accept(2001,1,2000,2000u<<kNavShift));
    std::cout<<"PASS cursor: loading/final, stale ACK, rapid reversal, missing, new snapshot, 2000 navigation steps\n";
}
