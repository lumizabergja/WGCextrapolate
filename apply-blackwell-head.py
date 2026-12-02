from pathlib import Path
import sys
sys.stderr=sys.stdout
root=Path('fg')
p=root/'source/v117_extrapolation.h'
s=p.read_text(encoding='utf-8')
def sub(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b)
(root/'source/blackwell_tile_head.h').write_text(r'''#pragma once
#include <directml.h>
#include "tile_weights.h"
class BlackwellTileHead {
    ComPtr<IDMLDevice> dml_;
    ComPtr<IDMLCommandRecorder> recorder_;
    ComPtr<IDMLCompiledOperator> op_;
    ComPtr<IDMLBindingTable> table_;
    ComPtr<ID3D12DescriptorHeap> heap_;
    ComPtr<ID3D12Resource> input_,output_,weights_,persistent_,temp_;
    UINT64 bytes_{};
    static constexpr D3D12_RESOURCE_STATES readState=static_cast<D3D12_RESOURCE_STATES>(
        D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE|D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);
    static ComPtr<ID3D12Resource> Buffer(ID3D12Device* dev,UINT64 size,D3D12_HEAP_TYPE type,D3D12_RESOURCE_STATES state){
        D3D12_HEAP_PROPERTIES hp{};hp.Type=type;hp.CreationNodeMask=hp.VisibleNodeMask=1;
        D3D12_RESOURCE_DESC rd{};rd.Dimension=D3D12_RESOURCE_DIMENSION_BUFFER;rd.Width=(size+3)&~UINT64(3);
        rd.Height=1;rd.DepthOrArraySize=1;rd.MipLevels=1;rd.SampleDesc.Count=1;rd.Layout=D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
        rd.Flags=type==D3D12_HEAP_TYPE_DEFAULT?D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS:D3D12_RESOURCE_FLAG_NONE;
        ComPtr<ID3D12Resource> out;HR(dev->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&rd,state,nullptr,IID_PPV_ARGS(&out)),"Blackwell tile tensor buffer");return out;
    }
    static DML_BUFFER_BINDING Bind(ID3D12Resource* r){return {r,0,r?r->GetDesc().Width:0};}
    static DML_BINDING_DESC Desc(const DML_BUFFER_BINDING& b){return {b.Buffer?DML_BINDING_TYPE_BUFFER:DML_BINDING_TYPE_NONE,b.Buffer?&b:nullptr};}
    static void Uav(ID3D12GraphicsCommandList* list){
        D3D12_RESOURCE_BARRIER b{};b.Type=D3D12_RESOURCE_BARRIER_TYPE_UAV;b.UAV.pResource=nullptr;list->ResourceBarrier(1,&b);
    }
    static void State(ID3D12GraphicsCommandList* list,ID3D12Resource* r,D3D12_RESOURCE_STATES a,D3D12_RESOURCE_STATES b){
        D3D12_RESOURCE_BARRIER t{};t.Type=D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;t.Transition={r,D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES,a,b};list->ResourceBarrier(1,&t);
    }
public:
    ID3D12Resource* Output()const{return output_.Get();}
    D3D12_GPU_VIRTUAL_ADDRESS InputVA()const{return input_->GetGPUVirtualAddress();}
    UINT NumDwords()const{return UINT(bytes_/4);}
    void Init(ID3D12Device* dev,UINT n){
        // Keep the module loaded for the process lifetime, including all COM objects.
        static HMODULE module=LoadLibraryExW(L"DirectML.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);
        if(!module)throw std::runtime_error("Blackwell FP16 tile inference: DirectML unavailable; no fallback");
        auto create=reinterpret_cast<decltype(&DMLCreateDevice)>(GetProcAddress(module,"DMLCreateDevice"));
        if(!create)throw std::runtime_error("Blackwell FP16 tile inference: DirectML API unavailable");
        HR(create(dev,DML_CREATE_DEVICE_FLAG_NONE,IID_PPV_ARGS(&dml_)),"Blackwell DML device");
        HR(dml_->CreateCommandRecorder(IID_PPV_ARGS(&recorder_)),"Blackwell DML command recorder");
        bytes_=UINT64(n)*32;
        const UINT aSize[]={1,1,n,16},bSize[]={1,1,16,16};
        DML_BUFFER_TENSOR_DESC a{},b{},o{};
        a.DataType=b.DataType=o.DataType=DML_TENSOR_DATA_TYPE_FLOAT16;
        a.DimensionCount=b.DimensionCount=o.DimensionCount=4;
        a.Sizes=o.Sizes=aSize;b.Sizes=bSize;
        a.TotalTensorSizeInBytes=o.TotalTensorSizeInBytes=bytes_;b.TotalTensorSizeInBytes=sizeof(kTileWeights);
        DML_TENSOR_DESC at{DML_TENSOR_TYPE_BUFFER,&a},bt{DML_TENSOR_TYPE_BUFFER,&b},ot{DML_TENSOR_TYPE_BUFFER,&o};
        DML_GEMM_OPERATOR_DESC gemm{};gemm.ATensor=&at;gemm.BTensor=&bt;gemm.OutputTensor=&ot;
        gemm.TransA=DML_MATRIX_TRANSFORM_NONE;gemm.TransB=DML_MATRIX_TRANSFORM_NONE;gemm.Alpha=1;gemm.Beta=0;
        DML_OPERATOR_DESC desc{DML_OPERATOR_GEMM,&gemm};
        ComPtr<IDMLOperator> raw;HR(dml_->CreateOperator(&desc,IID_PPV_ARGS(&raw)),"Blackwell FP16 GEMM");
        HR(dml_->CompileOperator(raw.Get(),DML_EXECUTION_FLAG_ALLOW_HALF_PRECISION_COMPUTATION,IID_PPV_ARGS(&op_)),"Blackwell FP16 compile");
        ComPtr<IDMLOperatorInitializer> init;IDMLCompiledOperator* ops[]={op_.Get()};
        HR(dml_->CreateOperatorInitializer(1,ops,IID_PPV_ARGS(&init)),"Blackwell DML initializer");
        const auto ip=init->GetBindingProperties(),ep=op_->GetBindingProperties();
        D3D12_DESCRIPTOR_HEAP_DESC hd{};hd.Type=D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;
        hd.Flags=D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE;hd.NumDescriptors=std::max(1u,std::max(ip.RequiredDescriptorCount,ep.RequiredDescriptorCount));
        HR(dev->CreateDescriptorHeap(&hd,IID_PPV_ARGS(&heap_)),"Blackwell DML descriptors");
        input_=Buffer(dev,bytes_,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        output_=Buffer(dev,bytes_,D3D12_HEAP_TYPE_DEFAULT,readState);
        weights_=Buffer(dev,sizeof(kTileWeights),D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_COPY_DEST);
        auto upload=Buffer(dev,sizeof(kTileWeights),D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
        void* ptr=nullptr;D3D12_RANGE empty{0,0};HR(upload->Map(0,&empty,&ptr),"Blackwell weight map");
        std::memcpy(ptr,kTileWeights,sizeof(kTileWeights));upload->Unmap(0,nullptr);
        const UINT64 scratch=std::max(ip.TemporaryResourceSize,ep.TemporaryResourceSize);
        if(scratch)temp_=Buffer(dev,scratch,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        if(ep.PersistentResourceSize)persistent_=Buffer(dev,ep.PersistentResourceSize,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        DML_BINDING_TABLE_DESC tab{init.Get(),heap_->GetCPUDescriptorHandleForHeapStart(),heap_->GetGPUDescriptorHandleForHeapStart(),hd.NumDescriptors};
        HR(dml_->CreateBindingTable(&tab,IID_PPV_ARGS(&table_)),"Blackwell init binding table");
        auto tb=Bind(temp_.Get()),pb=Bind(persistent_.Get());auto td=Desc(tb),pd=Desc(pb);
        if(ip.TemporaryResourceSize)table_->BindTemporaryResource(&td);
        table_->BindInputs(0,nullptr);table_->BindOutputs(1,&pd);
        D3D12_COMMAND_QUEUE_DESC qd{};qd.Type=D3D12_COMMAND_LIST_TYPE_DIRECT;
        ComPtr<ID3D12CommandQueue> queue;ComPtr<ID3D12CommandAllocator> alloc;ComPtr<ID3D12GraphicsCommandList> list;ComPtr<ID3D12Fence> fence;
        HR(dev->CreateCommandQueue(&qd,IID_PPV_ARGS(&queue)),"Blackwell init queue");
        HR(dev->CreateCommandAllocator(qd.Type,IID_PPV_ARGS(&alloc)),"Blackwell init allocator");
        HR(dev->CreateCommandList(0,qd.Type,alloc.Get(),nullptr,IID_PPV_ARGS(&list)),"Blackwell init list");
        list->CopyBufferRegion(weights_.Get(),0,upload.Get(),0,sizeof(kTileWeights));
        State(list.Get(),weights_.Get(),D3D12_RESOURCE_STATE_COPY_DEST,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        ID3D12DescriptorHeap* heaps[]={heap_.Get()};list->SetDescriptorHeaps(1,heaps);
        recorder_->RecordDispatch(list.Get(),init.Get(),table_.Get());Uav(list.Get());
        HR(list->Close(),"Blackwell init close");ID3D12CommandList* lists[]={list.Get()};queue->ExecuteCommandLists(1,lists);
        HR(dev->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&fence)),"Blackwell init fence");
        HR(queue->Signal(fence.Get(),1),"Blackwell init signal");
        // Startup only; no CPU wait in the real-frame or generated-frame path.
        HR(fence->SetEventOnCompletion(1,nullptr),"Blackwell init wait");
        tab.Dispatchable=op_.Get();HR(table_->Reset(&tab),"Blackwell execution bindings");
        auto ib=Bind(input_.Get()),wb=Bind(weights_.Get()),ob=Bind(output_.Get());
        DML_BINDING_DESC inputs[]={Desc(ib),Desc(wb),{DML_BINDING_TYPE_NONE,nullptr}};
        auto od=Desc(ob);table_->BindInputs(3,inputs);table_->BindOutputs(1,&od);
        if(ep.TemporaryResourceSize)table_->BindTemporaryResource(&td);
        if(ep.PersistentResourceSize)table_->BindPersistentResource(&pd);
    }
    void Dispatch(ID3D12GraphicsCommandList* list){
        Uav(list);
        State(list,output_.Get(),readState,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        ID3D12DescriptorHeap* heaps[]={heap_.Get()};list->SetDescriptorHeaps(1,heaps);
        recorder_->RecordDispatch(list,op_.Get(),table_.Get());
        Uav(list);State(list,output_.Get(),D3D12_RESOURCE_STATE_UNORDERED_ACCESS,readState);
    }
};
''',encoding='utf-8')
sub('#include <cstring>','#include <cstring>\n#include "blackwell_tile_head.h"')
sub('pso_,cachePSO_,tilePSO_;','pso_,cachePSO_,tilePSO_,featurePSO_;\n    BlackwellTileHead neural_;')
sub('range.NumDescriptors=6;','range.NumDescriptors=7;')
sub('D3D12_ROOT_PARAMETER params[2]{};','D3D12_ROOT_PARAMETER params[3]{};')
sub('        D3D12_STATIC_SAMPLER_DESC sampler{};','''        params[2].ParameterType=D3D12_ROOT_PARAMETER_TYPE_UAV;
        params[2].Descriptor.ShaderRegister=0;params[2].ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL;
        D3D12_STATIC_SAMPLER_DESC sampler{};''')
sub('rs.NumParameters=2;rs.pParameters=params;','rs.NumParameters=3;rs.pParameters=params;')
sub('tileW_=(w+15)/16;tileH_=(h+15)/16;','tileW_=(w+15)/16;tileH_=(h+15)/16;neural_.Init(dev,tileW_*tileH_);')
sub('hd.NumDescriptors=4*DlssExperiment::kMaxInputSets*6;','hd.NumDescriptors=4*DlssExperiment::kMaxInputSets*7;')
sub('((pass*2+c)*DlssExperiment::kMaxInputSets+s)*6*stride_','((pass*2+c)*DlssExperiment::kMaxInputSets+s)*7*stride_')
sub('dev->CreateShaderResourceView(tileRisk_[pass?1-c:c].Get(),&sd,hnd);','''dev->CreateShaderResourceView(tileRisk_[pass?1-c:c].Get(),&sd,hnd);
            hnd.ptr+=stride_;D3D12_SHADER_RESOURCE_VIEW_DESC ns{};ns.ViewDimension=D3D12_SRV_DIMENSION_BUFFER;
            ns.Shader4ComponentMapping=D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;ns.Format=DXGI_FORMAT_R32_TYPELESS;
            ns.Buffer.NumElements=neural_.NumDwords();ns.Buffer.Flags=D3D12_BUFFER_SRV_FLAG_RAW;
            dev->CreateShaderResourceView(neural_.Output(),&ns,hnd);''')
sub('Texture2D<float> tileRisk:register(t5);','Texture2D<float> tileRisk:register(t5);\nByteAddressBuffer learnedTile:register(t6);\nRWByteAddressBuffer tileFeatures:register(u0);')
sub('float riskAt(float2 uv){','''// Produce FP16 input tensor directly on the GPU, one row per tile.
[numthreads(8,8,1)] void FeatureCS(uint3 id:SV_DispatchThreadID){
    uint2 extent=(uint2(round(1.0/motionInv))+15u)/16u;
    if(any(id.xy>=extent))return;
    float2 uv=clamp((float2(id.xy)*16.0+8.0)*motionInv,.5*motionInv,1-.5*motionInv);
    float2 d=6.0*motionInv,v=flow(uv);
    float r[5],m[4];r[0]=tileProbe(uv,v);
    float2 offsets[4]={float2(d.x,d.y),float2(-d.x,d.y),float2(d.x,-d.y),-d};
    float high=r[0],low=r[0],sum=r[0],ms=0,mb=0;
    [unroll] for(uint k=0;k<4;k++){
        float2 q=clamp(uv+offsets[k],.5*motionInv,1-.5*motionInv);
        r[k+1]=tileProbe(q,v);m[k]=saturate(length(flow(q)-v)/.015);
        high=max(high,r[k+1]);low=min(low,r[k+1]);sum+=r[k+1];ms+=m[k];mb+=m[k]>.4?1:0;
    }
    float mean=sum*.2,spread=high-low;
    float f[16]={r[0],r[1],r[2],r[3],r[4],high,mean,low,spread,ms*.25,
                  saturate(length(v)/.05),mb*.25,saturate(r[0]-mean+.5),mean*mean,high*spread,1};
    uint base=(id.y*extent.x+id.x)*32;
    [unroll] for(uint j=0;j<8;j++)tileFeatures.Store(base+j*4,f32tof16(f[j*2])|(f32tof16(f[j*2+1])<<16));
}
float2 learnedAt(float2 uv){
    uint w,h;tileRisk.GetDimensions(w,h);
    uint2 t=min(uint2(saturate(uv)/motionInv)/16u,uint2(w-1,h-1));
    uint packed=learnedTile.Load((t.y*w+t.x)*32);
    float2 z=float2(f16tof32(packed&65535u),f16tof32(packed>>16));
    return 1.0/(1.0+exp(-clamp(z,-12.0,12.0)));
}
float riskAt(float2 uv){''')
sub('[branch] if(confidence<.58 && i.scene<.25 && riskAt(uv)>.30){','''[branch] if(confidence<.58 && i.scene<.25){
        float2 learned=learnedAt(uv);
        [branch] if(riskAt(uv)>lerp(.43,.23,learned.x)){''')
sub('if(best>max(.72,confidence+.18) && (best-second>.08 || colorError(chosen.rgb,runner.rgb)<.045))','if(best>max(lerp(.70,.81,learned.y),confidence+.18) && (best-second>lerp(.06,.14,learned.y) || colorError(chosen.rgb,runner.rgb)<.045))')
sub('    return selectColor(base,next,saturate(confidence));','    }\n    return selectColor(base,next,saturate(confidence));')
sub('HR(dev->CreateGraphicsPipelineState(&p,IID_PPV_ARGS(&tilePSO_)),"Tile risk PSO");','''HR(dev->CreateGraphicsPipelineState(&p,IID_PPV_ARGS(&tilePSO_)),"Tile risk PSO");
        ComPtr<ID3DBlob> feature;compile("FeatureCS","cs_5_0",feature);
        D3D12_COMPUTE_PIPELINE_STATE_DESC fp{};fp.pRootSignature=pureRoot_.Get();fp.CS={feature->GetBufferPointer(),feature->GetBufferSize()};
        HR(dev->CreateComputePipelineState(&fp,IID_PPV_ARGS(&featurePSO_)),"Blackwell tile feature PSO");''')
sub('((2+color)*DlssExperiment::kMaxInputSets+set)*6*stride_','((2+color)*DlssExperiment::kMaxInputSets+set)*7*stride_')
sub('(color*DlssExperiment::kMaxInputSets+set)*6*stride_','(color*DlssExperiment::kMaxInputSets+set)*7*stride_')
sub('Transition(list,tile,D3D12_RESOURCE_STATE_RENDER_TARGET,kFlowRead);','''Transition(list,tile,D3D12_RESOURCE_STATE_RENDER_TARGET,kFlowRead);
        // All work remains on the admitted speculative queue. No generated-frame inference.
        list->SetPipelineState(featurePSO_.Get());list->SetComputeRootSignature(pureRoot_.Get());
        list->SetComputeRootDescriptorTable(0,handle);list->SetComputeRoot32BitConstants(1,12,args,0);
        list->SetComputeRootUnorderedAccessView(2,neural_.InputVA());
        list->Dispatch((tileW_+7)/8,(tileH_+7)/8,1);
        neural_.Dispatch(list);''')
p.write_bytes(s.encode('utf-8'))
p=root/'tests/compile_shaders.cpp'
s=p.read_text(encoding='utf-8')
sub('for(const char* entry : {"VS","PS","CachePS","TilePS"})','for(const char* entry : {"VS","PS","CachePS","TilePS","FeatureCS"})')
sub('entry[0]==\'V\'?"vs_5_0":"ps_5_0",D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&errors);\n        if(errors) std::fwrite(errors->GetBufferPointer(),1,errors->GetBufferSize(),stderr);\n        if(FAILED(hr))return 1;\n        std::printf("Compiled V117','entry[0]==\'V\'?"vs_5_0":(entry[0]==\'F\'?"cs_5_0":"ps_5_0"),D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&errors);\n        if(errors) std::fwrite(errors->GetBufferPointer(),1,errors->GetBufferSize(),stderr);\n        if(FAILED(hr))return 1;\n        std::printf("Compiled V117')
p.write_bytes(s.encode('utf-8'))
(root/'START-HERE.txt').write_text('FG Blackwell ExtraSS + GFFE + FP16 learned tile confidence experimental. Offline testing only. NvFBC CUDA / NvOFA 4x4 FAST / Reflex + Boost. DirectML FP16 learned confidence head runs once per admitted real-frame pair; GFFE and motion hypotheses perform pixel repair. Trained on synthetic features, not game images. DirectML may choose Tensor Core or shader execution; no hardware utilization or latency claim. DirectML initialization failure stops FG; uncertain pixels may retain real color. No alternate capture/synthesis path. Extract all files and run FG.exe.\n',encoding='utf-8')
print('Blackwell FP16 confidence head added; no CPU readback or per-generated-frame inference.')
