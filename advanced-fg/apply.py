from pathlib import Path
import base64, hashlib, io, zipfile
root=Path("FG/Source")
data=base64.b64decode(Path("FG-V1-Round10-CI-payload.txt").read_text())
assert hashlib.sha256(data).hexdigest()=="80dfdb36de93e00660282a9da29efede2449cdde61be2a35f49276a74673a69b"
with zipfile.ZipFile(io.BytesIO(data)) as z:
    assert z.testzip() is None
    z.extractall(".")
def edit(file, old, new):
    p=root/file
    s=p.read_text(encoding="utf-8")
    if s.count(old)!=1: raise RuntimeError(f"{file}: unexpected anchor {old[:100]!r} ({s.count(old)})")
    p.write_text(s.replace(old,new,1),encoding="utf-8")
(root/"optical.h").write_text(Path("advanced-fg/optical.h").read_text(),encoding="utf-8")
with (root/"kernels.cu").open("a",encoding="utf-8") as f:
    f.write("\n"+Path("advanced-fg/predict.cuh").read_text())
edit("flow.h",'#include "neural.h"','#include "neural.h"\n#include "optical.h"')
edit("flow.h","    bool recover=false;",'''    bool recover=false;
    Optical ofa;
    CUfunction advInput{},advStats{},advPredict{};
    CUdeviceptr realHistory[2]{},statHistory[2]{};
    bool advanced=false;int pairCount=0;
    double previousGap=0;float priorScale=0;
    bool advancedReady()const{return advanced&&pairCount>0;}
''')
edit("flow.h","        std::fill(result,result+7,0);",'''        std::fill(result,result+7,0);
        try {
            ofa.init(w,h,stream);
            check(cuModuleGetFunction(&advInput,module,"advancedInput"));
            check(cuModuleGetFunction(&advStats,module,"advancedStats"));
            check(cuModuleGetFunction(&advPredict,module,"advancedPredict"));
            for(int i=0;i<2;++i){
                check(cuMemAlloc(&realHistory[i],size_t(w)*h*4));
                check(cuMemAlloc(&statHistory[i],32));
            }
            advanced=true;
        } catch(...) { advanced=false; }
''')
edit("flow.h","void prepare(CUdeviceptr color,bool continuous){","void prepare(CUdeviceptr color,bool continuous,double seconds=1./60.){")
edit("flow.h","        if(!continuous)valid=0;","        if(!continuous){valid=0;pairCount=0;previousGap=0;priorScale=0;}")
edit("flow.h","        launch(prep,args);",'''        launch(prep,args);
        if(advanced){
            try{
                ofa.index^=1;int ci=ofa.index,pi=ci^1;
                void* copy[]={&planes[0],&ofa.input[ci],&ofa.pitch[ci],&w,&h};
                launch(advInput,copy);
                if(valid){
                    ofa.run(pairCount==0);
                    priorScale=pairCount&&previousGap>0?float(std::clamp(seconds/previousGap,.25,4.)):0.f;
                    void* st[]={&ofa.field[ci],&ofa.fieldPitch[ci],&ofa.gw,&ofa.gh,&color,&stride,&realHistory[pi],&w,&h,&statHistory[ci]};
                    check(cuLaunchKernel(advStats,1,1,1,1,1,1,0,stream,st,nullptr));
                    ++pairCount;previousGap=seconds;
                }
                void* save[]={&color,&stride,&realHistory[ci],&w,&w,&h};
                launch(align,save);
            }catch(...){advanced=false;pairCount=0;}
        }''')
edit("flow.h","        void* args[]={&color,&stride,&dest,&pitch,&w,&h,&fraction,&shift,&mask,&fx,&fy};",'''        if(advancedReady()){
            int ci=ofa.index,pi=ci^1;
            void* a[]={&color,&stride,&dest,&pitch,&w,&h,&fraction,&ofa.field[ci],&ofa.fieldPitch[ci],&ofa.field[pi],&ofa.fieldPitch[pi],&ofa.gw,&ofa.gh,&realHistory[pi],&statHistory[ci],&statHistory[pi],&priorScale,&mask};
            launch(advPredict,a);return;
        }
        void* args[]={&color,&stride,&dest,&pitch,&w,&h,&fraction,&shift,&mask,&fx,&fy};''')
edit("flow.h","        if(mask)cuMemFree(mask);",'''        ofa.close();
        for(auto p:realHistory)if(p)cuMemFree(p);
        for(auto p:statHistory)if(p)cuMemFree(p);
        if(mask)cuMemFree(mask);''')
edit("present_loop.h","flow.prepare(cap.color[current],continuous);","flow.prepare(cap.color[current],continuous,delta);")
edit("present_loop.h","||!flow.result[4]||(!flow.result[0]&&!flow.result[1])","||(!flow.advancedReady()&&(!flow.result[4]||(!flow.result[0]&&!flow.result[1])))")
edit("build.cmd",'/I"%CUDA_PATH%\\include"','/I"%CUDA_PATH%\\include" /I"%NVOF_PATH%"')
edit("controls.inl","L\"FG V1   |   Round 10 Neural\"","L\"FG V1   |   Original FG Advanced\"")
edit("controls.inl","SendMessageW(neuralToggle,BM_SETCHECK,BST_CHECKED,0);","SendMessageW(neuralToggle,BM_SETCHECK,BST_UNCHECKED,0);")
# Keep the neural alternative from the recovered source disabled by default, not on the advanced path.
# Verify new kernels are actually exported by offline compilation.
edit("compile_gpu.py","'nnNative','nnHud']","'nnNative','nnHud','advancedInput','advancedStats','advancedPredict']")
print("V1 source reconstructed and original FG advanced CUDA adaptation applied.")
