from pathlib import Path
import re
root=Path('FG/Source')
def edit(s,old,new):
    assert s.count(old)==1,(old,s.count(old))
    return s.replace(old,new)
p=root/'controls.inl';s=p.read_text()
s=edit(s,'EnableWindow(neuralToggle,!active);','')
s=edit(s,'bool nn=neuralToggle&&SendMessageW(neuralToggle,BM_GETCHECK,0,0)==BST_CHECKED;','')
s=edit(s,'rate1000=(fallback||nn)?320000:int(hz*1000+.5);','rate1000=320000;')
s=edit(s,'current.mode|(SendMessageW(neuralToggle,BM_GETCHECK,0,0)==BST_CHECKED?256:0)','current.mode|256')
s,n=re.subn(r'        neuralToggle=CreateWindowExW[^\n]*\n','',s);assert n==1
s=edit(s,'||!neuralToggle','')
s=edit(s,'        SendMessageW(neuralToggle,BM_SETCHECK,BST_CHECKED,0);\n','')
s=edit(s,'        case 114:resolve(true);return 0;\n','')
s=s.replace('FG V1   |   Global 1x1 R3 Frozen 320','FG V1   |   Tear-free 320')
p.write_text(s,encoding='utf8',newline='\n')
p=root/'ui.h';s=p.read_text()
s=edit(s,',neuralToggle{}','')
s=edit(s,'(fallback||SendMessageW(neuralToggle,BM_GETCHECK,0,0)==BST_CHECKED)?L"Target":L"Auto"','L"Target"')
assert s.count('bool nn=SendMessageW(neuralToggle,BM_GETCHECK,0,0)==BST_CHECKED;')==2
s=s.replace('bool nn=SendMessageW(neuralToggle,BM_GETCHECK,0,0)==BST_CHECKED;','constexpr bool nn=true;')
s=edit(s,'    move(neuralToggle,25,160,462,30);SendMessageW(neuralToggle,WM_SETFONT,(WPARAM)faces[Body],TRUE);','')
s=edit(s,'        box(dc,25,199,462,106,12,surface,line);','        write(dc,L"Frozen model  |  Tear-free  |  Latest frame first",26,160,460,30,Note,muted);\n        box(dc,25,199,462,106,12,surface,line);')
assert 'neuralToggle' not in s
p.write_text(s,encoding='utf8',newline='\n')
p=root/'display.h';s=p.read_text()
a=s.index('        ComPtr<IDXGIFactory5> f5;BOOL tearing=FALSE;')
b=s.index('        ComPtr<IDXGISwapChain1> chain;',a)
s=s[:a]+'        // VSync, with one outstanding present; no tearing flag.\n        flags=0;\n'+s[b:]
s=edit(s,'swap->Present(0,flags)','swap->Present(1,0)')
p.write_text(s,encoding='utf8',newline='\n')
p=root/'neural_loop.h';s=p.read_text()
# Capture priority only when analysis owns no unfinished model buffers.
s=edit(s,'    auto admit=[&](double deadline){','    bool preempted=false;\n    auto freshReal=[&](){return pump.mailbox.pending()&&(!have||(readyAnalysis()&&readyEndpoint()));};\n    auto admit=[&](double deadline,bool real){')
s=edit(s,'        waitUntil(std::max(deadline,lastSubmit+.00240));','''        // Real images may enter the next available VSync slot immediately.
        // A generated image waits for its nominal slot, but yields to fresh capture.
        if(!real)while(running()&&secondsNow()<std::max(deadline,lastSubmit+.00240)){
            if(freshReal()){preempted=true;return false;}
            timer.idle(std::max(deadline,lastSubmit+.00240),pump.wake.value);
        }''')
s=edit(s,'        while(running()&&!clock.expired(secondsNow())){','        while(running()&&!clock.expired(secondsNow())){\n            if(!real&&freshReal()){preempted=true;return false;}\n')
s=edit(s,'auto submit=[&](Surface& picture,double deadline,double& submitted){','auto submit=[&](Surface& picture,double deadline,double& submitted,bool real){')
s=edit(s,'if(!admit(deadline))','if(!admit(deadline,real))')
s=edit(s,'waitUntil(deadline-budget.issueLead());','while(running()&&!freshReal()&&secondsNow()<deadline-budget.issueLead())timer.idle(deadline-budget.issueLead(),pump.wake.value);')
s,n=re.subn(r'collect\(0\);collect\(1\);\s*bool ok=false;', 'collect(0);collect(1);bool ok=false;preempted=false;', s);assert n==1
s=edit(s,'submit(*src,deadline,submitted)','submit(*src,deadline,submitted,true)')
s=edit(s,'submit(dst,deadline,submitted)','submit(dst,deadline,submitted,false)')
s=edit(s,'        double now=secondsNow();int skipped=clock.advance(now);','        // No slot consumed: reconsider the newly arrived real image.\n        if(preempted&&!clock.expired(secondsNow()))continue;\n        double now=secondsNow();int skipped=clock.advance(now);')
assert 'flow.neural->renderScaled(' in s and 'cuEventRecord(anchorReady,flow.direct)' in s
assert 'matchForecast' not in s and 'enableLearning' not in s
p.write_text(s,encoding='utf8',newline='\n')
p=Path('FG/START-HERE.txt');s=p.read_text();p.write_text(s+'\nTear-free: DXGI VSync, one outstanding present, newest real image prioritized before generated submission. The trained model is always on; no live learning. 320 actual refreshes require a 320 Hz display and sufficient GPU throughput.\n',encoding='utf8')
print('Tear-free and capture UI source checks PASS')
