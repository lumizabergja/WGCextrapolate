#pragma once
#include <cmath>
inline unsigned char pattern(int x,int y){
    unsigned n=unsigned(x)*0x9e3779b1u+unsigned(y)*0x85ebca77u;
    n^=n>>16;n*=0x7feb352du;n^=n>>15;
    return static_cast<unsigned char>(n);
}
inline bool testHud(int x,int y,int w,int h){
    return (std::abs(x-w/2)<=2&&std::abs(y-h/2)<=12)||
           (std::abs(x-w/2)<=12&&std::abs(y-h/2)<=2);
}
inline void makeScene(unsigned* image,int w,int h,int stride,int mode,int frame){
        const double yaw=std::atan(8./(.5*w)),pitch=std::atan(4./(h*2./3.));
        const double cy=std::cos(yaw),sy=std::sin(yaw),cp=std::cos(pitch),sp=std::sin(pitch);
        for(int y=0;y<h;y++)for(int x=0;x<w;x++){
            int u=x,v=y;
            if(frame){
                if(mode==2){u-=8;v-=4;}
                else{
                    double a=(x-(w-1)*.5)/(.5*w),b=(y-(h-1)*.5)/(h*2./3.);
                    double z=b*sp+cp,d=z*cy+a*sy;
                    u=int(std::lround((w-1)*.5+w*.5*(a*cy-z*sy)/d));
                    v=int(std::lround((h-1)*.5+(h*2./3.)*(b*cp-sp)/d));
                }
            }
            unsigned gray=testHud(x,y,w,h)?255:pattern(u,v);
            image[size_t(y)*stride+x]=0xff000000u+gray*0x010101u;
        }
}
