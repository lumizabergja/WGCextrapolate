#pragma once
#include <nvapi.h>
#include <fstream>
struct Reflex {
    IUnknown* device=nullptr;
    bool initialized=false,configured=false,markerError=false;
    NvU64 frame=0,sleeps=0;
    double sleepTotal=0,sleepMax=0;
    std::ofstream log;
    static void require(NvAPI_Status s,const char* op){
        if(s==NVAPI_OK)return;
        NvAPI_ShortString msg{};
        NvAPI_GetErrorMessage(s,msg);
        throw std::runtime_error(std::string("Reflex ")+op+": "+msg+" ("+std::to_string(int(s))+")");
    }
    void status(){
        NV_GET_SLEEP_STATUS_PARAMS p{};
        p.version=NV_GET_SLEEP_STATUS_PARAMS_VER;
        auto rc=NvAPI_D3D_GetSleepStatus(device,&p);
        log<<"GetSleepStatus="<<int(rc);
        if(rc==NVAPI_OK)log<<" lowLatencyMode="<<int(p.bLowLatencyMode);
        log<<" (Boost requested; clocks not verified)"<<std::endl;
    }
    void start(ID3D11Device* dev){
        log.open("Reflex-Status.txt",std::ios::trunc);
        require(NvAPI_Initialize(),"Initialize");
        initialized=true;
        device=dev;
        NV_SET_SLEEP_MODE_PARAMS p{};
        p.version=NV_SET_SLEEP_MODE_PARAMS_VER;
        p.bLowLatencyMode=1;
        p.bLowLatencyBoost=1;
        p.minimumIntervalUs=0;
        // Only FG output markers are available, not the game timeline.
        p.bUseMarkersToOptimize=0;
        auto rc=NvAPI_D3D_SetSleepMode(device,&p);
        log<<"SetSleepMode="<<int(rc)<<" lowLatency=1 boost=1 minimumIntervalUs=0"<<std::endl;
        require(rc,"SetSleepMode");
        configured=true;
        status();
    }
    void mark(NV_LATENCY_MARKER_TYPE type){
        if(!configured)return;
        NV_LATENCY_MARKER_PARAMS p{};
        p.version=NV_LATENCY_MARKER_PARAMS_VER;
        p.frameID=frame;
        p.markerType=type;
        auto rc=NvAPI_D3D_SetLatencyMarker(device,&p);
        if(rc!=NVAPI_OK&&!markerError){
            markerError=true;
            log<<"Latency marker error: "<<int(rc)<<" type="<<int(type)<<std::endl;
        }
    }
    void begin(){
        double before=clockSec();
        require(NvAPI_D3D_Sleep(device),"Sleep");
        double elapsed=clockSec()-before;
        sleepTotal+=elapsed;
        sleepMax=std::max(sleepMax,elapsed);
        ++sleeps;
        ++frame;
        // FG output preparation, not game simulation.
        mark(SIMULATION_START);
    }
    void afterPresent(){if(frame==120)status();}
    ~Reflex(){
        if(configured){
            NV_SET_SLEEP_MODE_PARAMS p{};
            p.version=NV_SET_SLEEP_MODE_PARAMS_VER;
            auto rc=NvAPI_D3D_SetSleepMode(device,&p);
            log<<"Stop SetSleepMode="<<int(rc)<<" sleeps="<<sleeps
               <<" sleep_mean_ms="<<(sleeps?1000*sleepTotal/double(sleeps):0)
               <<" sleep_max_ms="<<1000*sleepMax<<std::endl;
        }
        if(initialized)NvAPI_Unload();
    }
};
