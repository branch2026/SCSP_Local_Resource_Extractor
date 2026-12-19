#include "native_math.hpp"
#include "frame_clock.hpp"
#include <cassert>
#include <iostream>
int main(){
    Geometry g{{4096,4096},{1920,1080}};auto a=g.fit();assert(a.s<1);
    assert(g.wheel(a,{500,500},.9).s==a.s);
    assert(g.wheel(a,{500,500},1.1).s==1.);
    Geometry small{{584,328},{600,400}};assert(small.fit().s==1.);
    for(double hz:{60.,165.})for(double gap:{.001,.03,.1}) {
        State current=g.clamp({2.,{-500,-250}}),logical=current;
        Motion m{current,current,0};double t=0;bool active=false;
        for(int cycle=0;cycle<100;cycle++){
            for(int j=0;j<12;j++){
                t+=gap;if(active)current=m.value(t,g);
                m=target(current,logical,g,{700.,400.},j<6?1:-1,t);
                logical=m.b;active=true;
                if(j==11){assert(std::abs(logical.s-2.)<1e-10);}
            }
            current=m.value(t+.1,g);assert(std::abs(current.s-2.)<1e-10);
        }
        double due=begin_frame_clock(0,false,0,hz);for(int i=0;i<200;i++){
            assert(begin_frame_clock(due,true,i*.0001,hz)==due);
            auto n=advance_deadline(due,due+.002,hz);assert(n>due+.002);due=n;
        }
    }
    State c=g.clamp({1.,{0,0}});for(int i=0;i<100;i++)c=g.wheel(c,{960,540},1.1);assert(c.s==8.);
    for(int i=0;i<100;i++){c=g.wheel(c,{960,540},1/1.1);}assert(c.s==1.);
    std::cout<<"PASS: 600 reversal cycles, fit/floor/cap, 1200 frame deadlines\n";
}
