#pragma once
#include <algorithm>
#include <cmath>
// Absolute deadlines, independent of input arrival. No replay of missed ticks.
inline double advance_deadline(double due,double now,double hz){
    const double period=1./hz;
    if(now<due)return due;
    const double ticks=std::floor((now-due)/period)+1.;
    double next=due+ticks*period;
    if(next<=now+1e-9)next+=period;
    return next;
}
inline double begin_frame_clock(double oldDue,bool wasAnimating,double now,double hz){
    return wasAnimating?oldDue:now+1./hz;
}
