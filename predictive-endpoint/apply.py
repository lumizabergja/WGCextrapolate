from pathlib import Path
import hashlib
import zipfile
import shutil

root = Path(__file__).resolve().parent.parent
archive = root / 'FG-RTX5060Ti-V133-Source.zip'
expected = 'fea09eda8bac77d2c1f316b2f727bf633ae00c77e8ea5f5f86d2ba4a9ad98fd5'
assert hashlib.sha256(archive.read_bytes()).hexdigest() == expected, 'Unexpected V133 source'
fg = root / 'fg'
if fg.exists():
    shutil.rmtree(fg)
with zipfile.ZipFile(archive) as z:
    z.extractall(fg)
source = fg / 'source'

def replace(text, old, new):
    n = text.count(old)
    if n != 1:
        raise RuntimeError(f'Expected one anchor, found {n}: {old[:160]}')
    return text.replace(old,new,1)

def edit(path, fn):
    text = path.read_text(encoding='utf-8-sig')
    path.write_text(fn(text),encoding='utf-8')

# CPU descriptor for clearing an output is separate from shader-visible descriptor.
header = (root/'predictive-endpoint'/'native_predictive_endpoint.h').read_text(encoding='utf-8')
header = replace(header,'ComPtr<ID3D12DescriptorHeap> heap_;','ComPtr<ID3D12DescriptorHeap> heap_,clearHeap_;')
header = replace(header,'uav(out_.Get(),9);','uav(out_.Get(),9);\n        hd.NumDescriptors=1;hd.Flags=D3D12_DESCRIPTOR_HEAP_FLAG_NONE;HR(dev_->CreateDescriptorHeap(&hd,IID_PPV_ARGS(&clearHeap_)),"Predictive NGX clear descriptor");D3D12_UNORDERED_ACCESS_VIEW_DESC clearDesc{};clearDesc.Format=DXGI_FORMAT_R8G8B8A8_UNORM;clearDesc.ViewDimension=D3D12_UAV_DIMENSION_TEXTURE2D;dev_->CreateUnorderedAccessView(out_.Get(),nullptr,&clearDesc,clearHeap_->GetCPUDescriptorHandleForHeapStart());')
header = replace(header,'gpu(9),cpu(9),out_.Get()','gpu(9),clearHeap_->GetCPUDescriptorHandleForHeapStart(),out_.Get()')
header = replace(header,'if(log_.is_open())log_<<"session_end native_generated_recorded="<<generated_<<std::endl;','if(log_.is_open()){log_<<"session_end native_generated_recorded="<<generated_<<std::endl;log_.close();}')
(source/'native_predictive_endpoint.h').write_text(header,encoding='utf-8')

def predictor(s):
    s=replace(s,'#include <cstring>','#include <cstring>\n#include "native_predictive_endpoint.h"')
    s=replace(s,'class V117Extrapolator {','class V117Extrapolator {\n    NativePredictiveEndpoint nativeFG_;')
    s=replace(s,'public:\n    void Init(','''public:
    void InitNativeFG(ID3D12Device* d,ID3D12CommandQueue* q){nativeFG_.Init(d,q,w_,h_);}
    void ShutdownNativeFG() noexcept {nativeFG_.Shutdown();}
    void DrawNative(ID3D12GraphicsCommandList* l,ID3D12CommandAllocator* a,ID3D12RootSignature* root,ID3D12Resource* back,
                    D3D12_CPU_DESCRIPTOR_HANDLE rtv,UINT outW,UINT outH,UINT color,UINT set,
                    ID3D12Resource* motion,float alpha,UINT mw,UINT mh,float priorScale,bool fastMode){
        const float endpointHorizon=2.0f*alpha;
        Draw(l,root,back,rtv,outW,outH,color,set,motion,endpointHorizon,mw,mh,priorScale,fastMode);
        nativeFG_.Generate(l,a,color_[color].Get(),back,flowHistory_[color].Get(),rtv,endpointHorizon,mw,mh);
    }
    void Init(''')
    return s
edit(source/'v117_extrapolation.h',predictor)

def main(s):
    s=replace(s,'HR(d.device->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&d.v129SpecFence)),"V129 speculative fence");',
    '''HR(d.device->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&d.v129SpecFence)),"V129 speculative fence");
             if(d.width!=d.sourceWidth || d.height!=d.sourceHeight)throw std::runtime_error("Predictive DLSS-G requires native_resolution_present=1 and a native-sized swapchain.");
             d.extrapolator.InitNativeFG(d.device.Get(),d.v129SpecQueue.Get());
             gLog.Write(L"Predictive DLSS-G: native signed NGX output only; synthetic endpoint never presented.");''')
    s=replace(s,'d.extrapolator.Draw(d.v129SpecList.Get(),d.rootSignature.Get(),d.v129Surface.Get(),specRtv,',
              'd.extrapolator.DrawNative(d.v129SpecList.Get(),d.v129SpecAllocator.Get(),d.rootSignature.Get(),d.v129Surface.Get(),specRtv,')
    s=replace(s,'''                    if(!newRealReady() && !nearReal(finalNow.QuadPart)) {
                        ID3D12CommandList* lists[]={d.v129SpecList.Get()};''','''                    // Direct NGX history has been primed. Submit this evaluation even if superseded;
                    // the existing real-frame priority and sequence check still decide what is presented.
                    {
                        ID3D12CommandList* lists[]={d.v129SpecList.Get()};''')
    s=replace(s,'    d.motionAlign.Shutdown();','    d.extrapolator.ShutdownNativeFG();\n    d.motionAlign.Shutdown();')
    s=replace(s,'''                if(real) {
                    specSequence=0;''','''                if(real) {
                    gDLSS.PrepareFrame(true);
                    gDLSS.Marker(sl::PCLMarker::eRenderSubmitStart);
                    specSequence=0;''')
    s=replace(s,'                    d.queue->ExecuteCommandLists(1,direct);\n                    // V127:', '''                    d.queue->ExecuteCommandLists(1,direct);
                    gDLSS.Marker(sl::PCLMarker::eRenderSubmitEnd);
                    // V127:''')
    s=replace(s,'''                HR(d.swapchain->Present(sync,flags),"V120 Present");credit=false;''','''                if(real)gDLSS.Marker(sl::PCLMarker::ePresentStart);
                HR(d.swapchain->Present(sync,flags),"V120 Present");credit=false;
                if(real){gDLSS.Marker(sl::PCLMarker::ePresentEnd);gDLSS.AfterPresent();}''')
    return s
edit(source/'main.cpp',main)

def bridge(s):
    s=replace(s,'Check(init(p,sl::kSDKVersion),"slInit");initialized=true;',
    '''Check(init(p,sl::kSDKVersion),"slInit");initialized=true;
    // Direct NGX takes native D3D12 objects; keep Streamline only for explicit Reflex/PCL.
    factory=&::CreateDXGIFactory1;createDevice=&::D3D12CreateDevice;''')
    s=replace(s,'log(L"Streamline 2.14.16 initialized without DLSS-G; native extrapolation presentation.");',
              'log(L"Streamline initialized for Reflex/PCL only; direct NGX owns predictive frame evaluation.");')
    s=replace(s,'''    if(fg) {
        Check(supported(sl::kFeatureDLSS_G,ai),"DLSS Frame Generation support");''',
    '''    if(!fg && multiplier!=1) {
        Check(supported(sl::kFeatureReflex,ai),"Reflex support");
        Feature(reflexOptions,sl::kFeatureReflex,"slReflexSetOptions");Feature(reflexSleep,sl::kFeatureReflex,"slReflexSleep");
        Feature(marker,sl::kFeaturePCL,"slPCLSetMarker");
        sl::ReflexOptions ro{};ro.mode=reflexTiming==0?sl::ReflexMode::eOff:sl::ReflexMode::eLowLatencyWithBoost;
        Check(reflexOptions(ro),"Configure predictive presenter Reflex");
        log(reflexTiming?L"Predictive presenter Reflex On + Boost":L"Predictive presenter Reflex Off");
    }
    if(fg) {
        Check(supported(sl::kFeatureDLSS_G,ai),"DLSS Frame Generation support");''')
    s=replace(s,'if(fg&&token&&marker) Check(marker(m,*token),"Reflex frame marker");','if(token&&marker) Check(marker(m,*token),"Reflex frame marker");')
    s=replace(s,'void DlssExperiment::PrepareFrame(bool sleepNow) {\n    if(!fg)return;','void DlssExperiment::PrepareFrame(bool sleepNow) {\n    if(!reflexSleep)return;')
    s=replace(s,'if(!fg || frameSlept || !framePrepared || !token) return;','if(!reflexSleep || frameSlept || !framePrepared || !token) return;')
    s=replace(s,'void DlssExperiment::AfterPresent() {\n    if (!fg) return;','void DlssExperiment::AfterPresent() {\n    if (!fg) {framePrepared=false;frameSlept=false;token=nullptr;return;}')
    return s
edit(source/'dlss_bridge.cpp',bridge)

# The successful isolated native probe used the static NGX loader.
def build(s):
    s=replace(s,'/MD /EHsc','/MT /EHsc')
    assert s.count('nvsdk_ngx_d.lib') == 2, 'Expected library check and link argument'
    s=s.replace('nvsdk_ngx_d.lib','nvsdk_ngx_s.lib')
    s=replace(s,'windowsapp.lib ','windowsapp.lib shlwapi.lib version.lib advapi32.lib ')
    return s
edit(fg/'build-v64.cmd',build)
print('Applied strict predictive endpoint DLSS-G integration; verified all source anchors.')
