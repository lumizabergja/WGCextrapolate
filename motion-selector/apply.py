from pathlib import Path
import sys
root=Path(sys.argv[1])
def edit(name,old,new):
    p=root/name
    s=p.read_text(encoding="utf-8")
    assert s.count(old)==1,(name,old,s.count(old))
    p.write_text(s.replace(old,new,1),encoding="utf-8")
(root/"optical.h").write_text(Path("motion-selector/optical.h").read_text(),encoding="utf-8")
with (root/"kernels.cu").open("a",encoding="utf-8") as f:
    f.write("\n#ifndef CPU_TEST\n"+Path("motion-selector/optical.cuh").read_text()+"\n#endif\n")
edit("flow.h",'#include "neural.h"','#include "neural.h"\n#include "optical.h"')
edit("flow.h","    bool recover=false;",'''    bool recover=false;
    Optical optical;
    bool useOptical=false;
    int opticalPairs=0;
    CUfunction opticalInput{},opticalShift{},opticalPredict{};''')
edit("flow.h","        if((mode&255)==3){fx=w*.5f;fy=h*(2.f/3.f);}",'''        useOptical=(mode&512)!=0;
        if(!useOptical&&(mode&255)==3){fx=w*.5f;fy=h*(2.f/3.f);}''')
edit("flow.h","        std::fill(result,result+7,0);",'''        std::fill(result,result+7,0);
        if(useOptical){
            optical.init(w,h,stream);
            check(cuModuleGetFunction(&opticalInput,module,"ofInput2"));
            check(cuModuleGetFunction(&opticalShift,module,"ofHudShift"));
            check(cuModuleGetFunction(&opticalPredict,module,"ofPredict2"));
        }''')
edit("flow.h","        if(!continuous){valid=0;previousInterval=0;}","        if(!continuous){valid=0;previousInterval=0;opticalPairs=0;}")
edit("flow.h","        launch(prep,args);",'''        launch(prep,args);
        if(useOptical){
            optical.index^=1;
            int c=optical.index;
            void* copy[]={&planes[0],&optical.input[c],&optical.pitch[c],&w,&h};
            launch(opticalInput,copy);
            if(valid){
                optical.run(opticalPairs==0);
                void* summary[]={&optical.field[c],&optical.fieldPitch[c],&optical.gw,&optical.gh,&w,&h,&shift};
                check(cuLaunchKernel(opticalShift,1,1,1,1,1,1,0,stream,summary,nullptr));
                opticalPairs=std::min(3,opticalPairs+1);
            }
        }''')
edit("flow.h","        for(int stage=0;stage<2;stage++){","        if(!useOptical)for(int stage=0;stage<2;stage++){")
edit("flow.h","        void* args[]={&color,&stride,&dest,&pitch,&w,&h,&fraction,&shift,&mask,&fx,&fy,&temporal,&planes[0],&planes[1]};",'''        if(useOptical&&opticalPairs>0){
            int c=optical.index,p=c^1,prior=opticalPairs>1;
            void* a[]={&color,&stride,&dest,&pitch,&w,&h,&fraction,&optical.field[c],&optical.fieldPitch[c],&optical.field[p],&optical.fieldPitch[p],&optical.gw,&optical.gh,&mask,&planes[0],&planes[1],&temporal,&prior};
            launch(opticalPredict,a);return;
        }
        void* args[]={&color,&stride,&dest,&pitch,&w,&h,&fraction,&shift,&mask,&fx,&fy,&temporal,&planes[0],&planes[1]};''')
edit("flow.h","        for(auto p:planes)if(p)cuMemFree(p);","        optical.close();\n        for(auto p:planes)if(p)cuMemFree(p);")
edit("build.cmd",'/I"%CUDA_PATH%\\include"','/I"%CUDA_PATH%\\include" /I"%NVOF_PATH%"')
edit("compile_gpu.py","'advancedHistory','advancedPredict']","'advancedHistory','advancedPredict','ofInput2','ofHudShift','ofPredict2']")
# Replace the old inactive neural checkbox with a real native combobox.
edit("controls.inl","EnableWindow(neuralToggle,FALSE);","EnableWindow(neuralToggle,!active);")
edit("controls.inl","    bool nn=neuralToggle&&SendMessageW(neuralToggle,BM_GETCHECK,0,0)==BST_CHECKED;\n","")
edit("controls.inl","session.start(ui,current.hwnd,current.pid,current.mode,rate1000);","session.start(ui,current.hwnd,current.pid,current.mode|(SendMessageW(neuralToggle,CB_GETCURSEL,0,0)==1?512:0),rate1000);")
edit("controls.inl",'neuralToggle=CreateWindowExW(0,L"BUTTON",L"Round 10 Neural (experimental)",WS_CHILD|WS_VISIBLE|WS_TABSTOP|BS_AUTOCHECKBOX,0,0,1,1,w,(HMENU)(INT_PTR)114,GetModuleHandleW(nullptr),nullptr);','neuralToggle=CreateWindowExW(0,L"COMBOBOX",L"",WS_CHILD|WS_VISIBLE|WS_TABSTOP|WS_VSCROLL|CBS_DROPDOWNLIST|CBS_HASSTRINGS,0,0,1,1,w,(HMENU)(INT_PTR)114,GetModuleHandleW(nullptr),nullptr);')
edit("controls.inl","        SendMessageW(neuralToggle,BM_SETCHECK,BST_UNCHECKED,0);",'''        SendMessageW(neuralToggle,CB_ADDSTRING,0,(LPARAM)L"Global Motion (CUDA)");
        SendMessageW(neuralToggle,CB_ADDSTRING,0,(LPARAM)L"NVOFA 2x2 FAST");
        SendMessageW(neuralToggle,CB_SETCURSEL,0,0);''')
edit("controls.inl","L\"FG V1   |   Round 10 Neural\"","L\"FG V1   |   320 FPS\"")
edit("controls.inl","    case WM_COMMAND:\n","    case WM_COMMAND:\n        if(LOWORD(a)==114&&HIWORD(a)==CBN_SELCHANGE){resolve(true);return 0;}\n")
edit("controls.inl","        int failed=0;","        int failed=0;\n        if(SendMessageW(neuralToggle,CB_GETCOUNT,0,0)!=2||SendMessageW(neuralToggle,CB_GETCURSEL,0,0)!=0)failed++;\n        SendMessageW(neuralToggle,CB_SETCURSEL,1,0);\n        if(SendMessageW(neuralToggle,CB_GETCURSEL,0,0)!=1)failed++;\n        SendMessageW(neuralToggle,CB_SETCURSEL,0,0);")
edit("ui.h",'(fallback||SendMessageW(neuralToggle,BM_GETCHECK,0,0)==BST_CHECKED)?L"Target":L"Auto"','L"Target"')
edit("ui.h","        box(dc,25,199,462,106,12,surface,line);","        write(dc,L\"Motion engine\",26,160,140,30,Label,ink);\n        box(dc,25,199,462,106,12,surface,line);")
edit("ui.h","move(neuralToggle,25,160,462,30);","move(neuralToggle,170,160,317,112);")
print("Motion-engine dropdown and NVOFA 2x2 FAST CUDA prediction added; global path preserved.")
