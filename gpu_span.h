#pragma once
// All event records/queries here belong to the renderer's work stream.
// Timing reads are made only after the end event reports completion.
struct GpuSpan {
    CUevent begin{},end{};
    bool pending{};
    void init(){
        check(cuEventCreate(&begin,CU_EVENT_DEFAULT));
        check(cuEventCreate(&end,CU_EVENT_DEFAULT));
    }
    void start(CUstream s){check(cuEventRecord(begin,s));}
    void finish(CUstream s){check(cuEventRecord(end,s));pending=true;}
    bool ready()const{
        if(!pending)return true;
        auto r=cuEventQuery(end);
        if(r==CUDA_ERROR_NOT_READY)return false;
        check(r);
        return true;
    }
    double take(){
        float ms{};
        check(cuEventElapsedTime(&ms,begin,end));
        pending=false;
        return double(ms)*.001;
    }
    ~GpuSpan(){
        if(end)cuEventDestroy(end);
        if(begin)cuEventDestroy(begin);
    }
};
