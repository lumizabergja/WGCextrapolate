import sys, traceback
# Keep Python errors on stdout so Windows PowerShell cannot hide traceback details.
sys.stderr = sys.stdout
from pathlib import Path
import hashlib, zipfile
archive=Path('FG-RTX5060Ti-V133-Source.zip')
assert hashlib.sha256(archive.read_bytes()).hexdigest()=='fea09eda8bac77d2c1f316b2f727bf633ae00c77e8ea5f5f86d2ba4a9ad98fd5'
with zipfile.ZipFile(archive) as z: z.extractall('fg')
root=Path('fg')
p=root/'source/v117_extrapolation.h'
s=p.read_text(encoding='utf-8')
s=s.replace('pso_,fastPSO_;','pso_;')
start=s.index('#ifndef FG_FAST_PATH')
end=s.index(')HLSL";', start)
s=s[:start]+'''struct V{float4 p:SV_Position;float2 uv:TEXCOORD0;nointerpolation float2 globalMotion:TEXCOORD1;nointerpolation float2 priorGlobal:TEXCOORD2;nointerpolation float2 gradX:TEXCOORD3;nointerpolation float2 gradY:TEXCOORD4;nointerpolation float scene:TEXCOORD5;};
float2 flow(float2 uv){return backwardFlow.SampleLevel(samp,uv,0)*motionInv;}
float2 oldFlow(float2 uv){return priorFlow.SampleLevel(samp,uv,0)*motionInv*priorScale;}
float2 med3(float2 a,float2 b,float2 c){return a+b+c-min(a,min(b,c))-max(a,max(b,c));}
// Screen-space global motion, robust to one moving object. No input or camera pose inference.
float2 globalNow(){
    return med3(med3(flow(float2(.20,.27)),flow(float2(.50,.27)),flow(float2(.80,.27))),
                med3(flow(float2(.20,.49)),flow(float2(.50,.49)),flow(float2(.80,.49))),
                med3(flow(float2(.20,.71)),flow(float2(.50,.71)),flow(float2(.80,.71))));
}
float2 globalOld(){
    return med3(med3(oldFlow(float2(.20,.27)),oldFlow(float2(.50,.27)),oldFlow(float2(.80,.27))),
                med3(oldFlow(float2(.20,.49)),oldFlow(float2(.50,.49)),oldFlow(float2(.80,.49))),
                med3(oldFlow(float2(.20,.71)),oldFlow(float2(.50,.71)),oldFlow(float2(.80,.71))));
}
float cutSample(float2 uv){float2 q=uv+flow(uv);if(any(q<0)||any(q>1))return 0;return dot(abs(currentFrame.SampleLevel(samp,uv,0).rgb-previousFrame.SampleLevel(samp,q,0).rgb),float3(.333333,.333333,.333333));}
V VS(uint id:SV_VertexID){
    V o;float2 p=float2(id==2?3.0:-1.0,id==1?3.0:-1.0);
    o.p=float4(p,0,1);o.uv=float2((p.x+1)*0.5,1-(p.y+1)*0.5);
    // Only three fullscreen vertices evaluate uniform global statistics, never per pixel.
    o.globalMotion=0;o.priorGlobal=0;o.gradX=0;o.gradY=0;o.scene=0;
    [branch] if(horizon>0.00001){float e=cutSample(float2(.2,.3))+cutSample(float2(.8,.3))+cutSample(float2(.5,.5))+cutSample(float2(.2,.7))+cutSample(float2(.8,.7));o.scene=smoothstep(.19,.32,e*.2);}
    [branch] if(horizon>0.00001 && fastMode<0.5){o.globalMotion=globalNow();
        float2 l=med3(flow(float2(.2,.27)),flow(float2(.2,.49)),flow(float2(.2,.71)));
        float2 r=med3(flow(float2(.8,.27)),flow(float2(.8,.49)),flow(float2(.8,.71)));
        float2 t=med3(flow(float2(.2,.27)),flow(float2(.5,.27)),flow(float2(.8,.27)));
        float2 b=med3(flow(float2(.2,.71)),flow(float2(.5,.71)),flow(float2(.8,.71)));
        o.gradX=clamp((r-l)/.6,-.04,.04);o.gradY=clamp((b-t)/.44,-.04,.04);
        if(priorScale>0)o.priorGlobal=globalOld();}
    return o;
}
float2 boundedChange(float2 change,float2 velocity,float cap){
    float limit=min(cap,0.5*length(velocity)+0.001);
    return change*min(1.0,limit/max(length(change),0.00001));
}
// External ExtraSS-inspired screen-space candidate selection. No engine G-buffer.
// Reject uncertain candidates rather than blending unrelated foreground/background colors.
bool inside(float2 q){return all(q>=0.0)&&all(q<=1.0);}
float colorError(float3 a,float3 b){return dot(abs(a-b),float3(.333333,.333333,.333333));}
float4 selectColor(float4 base,float4 candidate,float confidence){
    // High-contrast edges must use a single source to prevent double images.
    float difference=colorError(base.rgb,candidate.rgb);
    float weight=smoothstep(.48,.86,confidence);
    if(difference>.065)weight=confidence>=.72?1.0:0.0;
    return lerp(base,candidate,weight);
}
float4 PS(V i):SV_Target {
    float2 uv=i.uv;float4 base=currentFrame.SampleLevel(samp,uv,0);
    [branch] if(horizon<=0.00001 || i.scene>0.9 || uv.y<=top || uv.y>=1-bottom || length((uv-.5)*float2(aspect,1))<=centerRadius)return base;
    float2 v=flow(uv),q=uv+horizon*v;
    if(!inside(q))return base;
    float2 mv=flow(q);
    // Refine inverse warp once. Limit the correction at motion discontinuities.
    float2 update=horizon*(mv-v);
    if(fastMode<.5)q+=boundedChange(update,v,.018);
    if(!inside(q))return base;
    mv=flow(q);
    float2 old=q+mv;
    float4 next=currentFrame.SampleLevel(samp,q,0);
    float residual=1.0,confidence=0.0;
    if(inside(old)&&length(mv)<=maxMotion){
        float3 prev=previousFrame.SampleLevel(samp,old,0).rgb;
        residual=colorError(next.rgb,prev);
        float cycle=length((q-horizon*mv)-uv);
        confidence=(1-smoothstep(.035,.16,residual))*(1-smoothstep(.0015,.012,cycle));
        // Tiny bounded shading correction only on matched, reliable samples.
        // Temporal extrapolation of shading is deliberately disabled on strong edges.
        if(fastMode<.5 && confidence>.80 && residual<.055 && colorError(base.rgb,next.rgb)<.065){
            float3 delta=clamp(next.rgb-prev,-.025,.025);
            next.rgb=saturate(next.rgb+delta*(.30*horizon));
        }
    }
    // Historical recovery: previous real color is eligible only if the source has
    // coherent old flow and is now plausibly covered by a different-motion surface.
    // This is an RGB/flow visibility proxy, not geometric depth or learned inpainting.
    [branch] if(fastMode<.5 && priorScale>0.0 && confidence<.42 && i.scene<.25){
        float2 seed=uv+(1.0+horizon)*v;
        if(inside(seed)){
            float2 hv=oldFlow(seed);
            float2 hp=uv+(1.0+horizon)*hv;
            if(inside(hp)){
                hv=oldFlow(hp);
                float2 mapped=hp-hv;
                float2 stepUV=float2(4.0*motionInv.x,4.0*motionInv.y);
                if(inside(mapped)&&length(hv)<=maxMotion && all(hp>stepUV)&&all(hp<1.0-stepUV)){
                    float2 vx=oldFlow(hp+float2(stepUV.x,0));
                    float2 vy=oldFlow(hp+float2(0,stepUV.y));
                    float coherence=max(length(vx-hv),length(vy-hv));
                    float historyCycle=length(hp-(1.0+horizon)*hv-uv);
                    float2 observed=flow(mapped);
                    float cover=length(observed-hv);
                    float4 historical=previousFrame.SampleLevel(samp,hp,0);
                    float mismatch=colorError(historical.rgb,currentFrame.SampleLevel(samp,mapped,0).rgb);
                    if(coherence<.0025 && historyCycle<.0025 && cover>.006 && mismatch>.07 && length(v-hv)>.004){
                        // Single historical sample, never a blend of occluding surfaces.
                        return historical;
                    }
                }
            }
        }
    }
    return selectColor(base,next,saturate(confidence));
}
'''+s[end:]
s=s.replace('const char* target,const D3D_SHADER_MACRO* defines,ComPtr<ID3DBlob>& out','const char* target,ComPtr<ID3DBlob>& out')
s=s.replace('nullptr,defines,nullptr,entry,target','nullptr,nullptr,nullptr,entry,target')
a=s.index('        const D3D_SHADER_MACRO fullPath[]')
b=s.index('        D3D12_GRAPHICS_PIPELINE_STATE_DESC p{};',a)
s=s[:a]+'        compile("VS","vs_5_0",vs);compile("PS","ps_5_0",ps);\n'+s[b:]
a=s.index('        HR(dev->CreateGraphicsPipelineState(&p,IID_PPV_ARGS(&pso_)),"V117 full extrapolation PSO");')
b=s.index('\n    }\n    void CopyReal',a)
s=s[:a]+'        HR(dev->CreateGraphicsPipelineState(&p,IID_PPV_ARGS(&pso_)),"V117 extrapolation PSO");'+s[b:]
s=s.replace('fastMode?fastPSO_.Get():pso_.Get()','pso_.Get()')
p.write_bytes(s.encode('utf-8'))
assert hashlib.sha256(p.read_bytes()).hexdigest()=='f6fd884b8c7cc3eb62bc0a3f83b8ccd886010efd5f3dc527071e5a43d051dc78', 'ExtraSS shader header differs from delivered source'
assert hashlib.sha256((root/'source/main.cpp').read_bytes()).hexdigest()=='50aa389cd8ac79a8a4154086451110c877dd050d3b3062762f32a51f6ac89990', 'Presenter differs'
p=root/'build-v64.cmd'
p.write_bytes(p.read_text(encoding='utf-8').replace('/O2 /GL /MD','/O2 /MD').replace('/link /LTCG /SUBSYSTEM','/link /SUBSYSTEM').encode('utf-8'))
p=root/'FrameWarp.ini'
p.write_bytes(p.read_text(encoding='utf-8').encode())
assert hashlib.sha256(p.read_bytes()).hexdigest()=='15f088832438ba7edbb45a90c4f02e2647ed72ddcb65c3e10208562348d711ce', 'FrameWarp.ini hash mismatch: '+hashlib.sha256(p.read_bytes()).hexdigest()
p=root/'tests/compile_shaders.cpp'
s=p.read_text(encoding='utf-8')
a=s.index('    for(const char* value : {"0.0","1.0"})')
b=s.index('    for(const char* entry : {"VS","PSMask","PSWarp"})',a)
s=s[:a]+'''    for(const char* entry : {"VS","PS"}) {
        Microsoft::WRL::ComPtr<ID3DBlob> code,errors;
        HRESULT hr=D3DCompileFromFile(L"shader-check/v117_extrapolation.hlsl",nullptr,nullptr,entry,
            entry[0]=='V'?"vs_5_0":"ps_5_0",D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&errors);
        if(errors) std::fwrite(errors->GetBufferPointer(),1,errors->GetBufferSize(),stderr);
        if(FAILED(hr))return 1;
        std::printf("Compiled V117 %s\\n",entry);
    }
'''+s[b:]
p.write_bytes(s.encode('utf-8'))
(root/'START-HERE.txt').write_text('FG RTX 2060 ExtraSS-inspired experimental build. Extract all files and launch FG.exe. Select game, multiplier Off/2x-6x/Dynamic and Start. NvFBC CUDA + NvOFA 4x4 FAST, Reflex + Boost. No official ExtraSS neural model, no live GPU validation. Test offline first.\n')
print('Verified exact delivered ExtraSS shader and original presenter.')
