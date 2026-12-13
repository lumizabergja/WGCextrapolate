#pragma once
// Experimental raster-timed tearing presents. Full frames, not front-buffer writes.
// Public D3DKMT ABI, resolved dynamically to avoid requiring the WDK.
struct Beam {
    struct Open {HDC hDc; UINT hAdapter; LUID luid; UINT source;};
    struct Scan {UINT hAdapter,source; BOOLEAN blank; UINT line;};
    struct Close {UINT hAdapter;};
    using OpenFn=LONG (WINAPI*)(Open*);
    using ScanFn=LONG (WINAPI*)(Scan*);
    using CloseFn=LONG (WINAPI*)(Close*);
    ScanFn scan=nullptr;
    CloseFn close=nullptr;
    UINT adapter=0,source=0,height=0,hz=0;
    int slices=4,errors=0,slow=0;
    bool active=false;
    double lineSec=0,prevTime=0;
    UINT prevLine=0;
    unsigned long long probes=0,aligned=0,submitted=0;
    std::ofstream log;
    void init(HWND game, bool requested, bool tearing){
        if(!requested)return;
        log.open("Beam-Status.txt",std::ios::trunc);
        if(!tearing){log<<"No DXGI tearing support; normal V13 pacing.\n";return;}
        MONITORINFOEXW mi{};mi.cbSize=sizeof mi;
        if(!GetMonitorInfoW(MonitorFromWindow(game,MONITOR_DEFAULTTONEAREST),reinterpret_cast<MONITORINFO*>(&mi))){
            log<<"Monitor lookup failed.\n";return;
        }
        DEVMODEW dm{};dm.dmSize=sizeof dm;
        if(!EnumDisplaySettingsW(mi.szDevice,ENUM_CURRENT_SETTINGS,&dm)||
           dm.dmDisplayFrequency<50||dm.dmDisplayFrequency>1000||!dm.dmPelsHeight||
           dm.dmDisplayOrientation!=DMDO_DEFAULT){
            log<<"Unsupported display mode; normal pacing.\n";return;
        }
        auto dll=GetModuleHandleW(L"gdi32.dll");
        if(!dll)return;
        auto open=reinterpret_cast<OpenFn>(GetProcAddress(dll,"D3DKMTOpenAdapterFromHdc"));
        scan=reinterpret_cast<ScanFn>(GetProcAddress(dll,"D3DKMTGetScanLine"));
        close=reinterpret_cast<CloseFn>(GetProcAddress(dll,"D3DKMTCloseAdapter"));
        if(!open||!scan||!close){log<<"D3DKMT functions unavailable.\n";return;}
        HDC dc=CreateDCW(L"DISPLAY",mi.szDevice,nullptr,nullptr);
        if(!dc){log<<"Display DC unavailable.\n";return;}
        Open op{};op.hDc=dc;
        LONG rc=open(&op);DeleteDC(dc);
        if(rc!=0){log<<"OpenAdapter failed "<<rc<<"\n";return;}
        adapter=op.hAdapter;source=op.source;
        height=dm.dmPelsHeight;hz=dm.dmDisplayFrequency;
        lineSec=1.0/(hz*height*1.04);
        Scan s{adapter,source,FALSE,0};
        rc=scan(&s);
        if(rc!=0){log<<"GetScanLine failed "<<rc<<"\n";return;}
        active=true;
        log<<"Experimental raster-timed full-frame presents; direct scanout NOT verified.\n"
           <<"Refresh="<<hz<<" activeHeight="<<height<<" requestedBands=4\n"<<std::flush;
    }
    int target(int normal)const{return active?int(hz)*slices:normal;}
    // Estimate the next active-scanout band from the current measured raster line.
    // The active-line duration is refined only from same-scan monotonic samples.
    bool align(double nominal,double& show){
        if(!active)return false;
        Scan s{adapter,source,FALSE,0};
        double a=clockSec();
        LONG rc=scan(&s);
        double b=clockSec(),t=(a+b)*.5;
        ++probes;
        if(rc!=0){
            if(++errors>=8){active=false;log<<"Scanline query failed repeatedly; normal pacing.\n";}
            return false;
        }
        errors=0;
        if(s.blank||s.line>=height){prevTime=0;return false;}
        if(prevTime>0&&s.line>prevLine&&t-prevTime>.00008&&t-prevTime<.5/hz){
            double est=(t-prevTime)/(s.line-prevLine);
            double base=1.0/(hz*height*1.04);
            if(est>base*.75&&est<base*1.25)lineSec=.90*lineSec+.10*est;
        }
        prevTime=t;prevLine=s.line;
        if(b-a>.00020)return false;
        double band=double(height)/slices;
        double phase=band*.20; // avoid blanking and exact wrap
        double pos=s.line+std::max(0.0,nominal-t)/lineSec;
        double total=1.0/(hz*lineSec);
        double cycle=std::floor(pos/total);
        double inCycle=pos-cycle*total;
        double edge=phase+std::max(0.0,std::ceil((inCycle-phase)/band))*band;
        if(edge>=height){cycle+=1;edge=phase;}
        show=t+(cycle*total+edge-s.line)*lineSec;
        if(show<b-.00003||show-b>2.0/hz)return false;
        ++aligned;
        return true;
    }
    void observe(double work,double present){
        ++submitted;
        if(!active||slices!=4)return;
        if(work+present>.70/(hz*4.0))++slow;else slow=std::max(0,slow-1);
        if(slow>=12){
            slices=2;
            log<<"Reduced to two bands: observed GPU/host cost exceeded budget.\n"<<std::flush;
        }
    }
    ~Beam(){
        if(log.is_open())log<<"Probes="<<probes<<" alignedPlans="<<aligned
            <<" generatedPresents="<<submitted<<" finalBands="<<slices<<"\n";
        if(adapter&&close){Close c{adapter};close(&c);}
    }
};
