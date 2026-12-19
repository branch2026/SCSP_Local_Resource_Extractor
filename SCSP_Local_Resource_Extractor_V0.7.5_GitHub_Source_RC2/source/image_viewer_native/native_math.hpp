#pragma once
#include <algorithm>
#include <cmath>
struct Point { double x,y; };
struct State { double s; Point o; };
struct Geometry {
    Point size,vp;
    State clamp(State a) const {
        auto f=[&](double n,double v,double x){return n*a.s<=v?(v-n*a.s)/2:std::clamp(x,v-n*a.s,0.0);};
        a.o={f(size.x,vp.x,a.o.x),f(size.y,vp.y,a.o.y)};
        if(a.s==1.) a.o={std::round(a.o.x),std::round(a.o.y)};
        return a;
    }
    State fit() const {return clamp({std::min({1.,vp.x/size.x,vp.y/size.y}),{0,0}});}
    State wheel(State a,Point p,double factor) const {
        if(factor==1 || (factor<1 && a.s<=1))return a;
        double s=std::clamp(a.s*factor,1.,8.);
        if(s<=1+1e-9)s=1.;
        return clamp({s,{p.x-(p.x-a.o.x)*s/a.s,p.y-(p.y-a.o.y)*s/a.s}});
    }
};
struct Motion {
    State a,b; double t0; static constexpr double duration=.085;
    State value(double t,Geometry g) const {
        double f=std::clamp((t-t0)/duration,0.,1.);
        if(f>=1)return b;
        double u=1-(1-f)*(1-f);
        return g.clamp({a.s+(b.s-a.s)*u,{a.o.x+(b.o.x-a.o.x)*u,a.o.y+(b.o.y-a.o.y)*u}});
    }
};
inline Motion target(State current,State previous,Geometry g,Point p,double steps,double now){
    // Only the logical target accumulates wheel input. Never rebase it from the displayed frame.
    State goal=g.wheel(previous,p,std::pow(1.1,std::clamp(steps,-16.,16.)));
    if(current.s<1 && goal.s>=1)current=g.wheel(current,p,1/current.s);
    return {current,goal,now};
}
