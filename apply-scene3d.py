from pathlib import Path
root=Path("fg")
def once(s,a,b):
    if s.count(a)!=1: raise RuntimeError("Scene3D anchor mismatch: "+a[:150]+" count="+str(s.count(a)))
    return s.replace(a,b)
p=root/"source/ultra_native_framewarp.h"
s=p.read_text()
s=once(s,"Ptr<ID3D12PipelineState> blit_, generated_;","Ptr<ID3D12PipelineState> blit_, generated_, mesh_, meshBase_;\n    LONGLONG meshStamp_=0, meshFrequency_=0;")
s=once(s,"w_=w;h_=h;mw_=","LARGE_INTEGER hz{};QueryPerformanceFrequency(&hz);meshFrequency_=hz.QuadPart;\n        w_=w;h_=h;mw_=")
s=once(s,"dh.NumDescriptors=20;dh.Flags","dh.NumDescriptors=24;dh.Flags")
s=once(s,"range.NumDescriptors=5","range.NumDescriptors=6")
s=once(s,"foreground.Mask(1-i)}","foreground.Mask(1-i),depth_.Get()}")
s=once(s,"params[0].ShaderVisibility=D3D12_SHADER_VISIBILITY_PIXEL","params[0].ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL")
s=once(s,"params[1].ShaderVisibility=D3D12_SHADER_VISIBILITY_PIXEL","params[1].ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL")
s=once(s,"sampler.ShaderVisibility=D3D12_SHADER_VISIBILITY_PIXEL","sampler.ShaderVisibility=D3D12_SHADER_VISIBILITY_ALL")
mesh=r'''
Texture2D<float> SceneDepth:register(t5);
struct MeshVertex {
    float4 pos:SV_Position;
    float2 uv:TEXCOORD0;
    float z:TEXCOORD1;
};
MeshVertex MeshVS(uint id:SV_VertexID){
    const uint2 corners[6]={uint2(0,0),uint2(1,0),uint2(0,1),uint2(0,1),uint2(1,0),uint2(1,1)};
    uint cell=id/6;
    float2 uv=(float2(cell%128,cell/128)+corners[id%6])/float2(128,72);
    uint dw,dh;SceneDepth.GetDimensions(dw,dh);
    float d=SceneDepth.Load(int3(min(uint2(uv*float2(dw,dh)),uint2(dw-1,dh-1)),0));
    float z=clamp((100.0/999.9)/max(1000.0/999.9-d,0.0001),.1,1000);
    // Reconstruct a camera-space point. Invert the generated frame's late
    // target-to-source camera rotation to project each source vertex forward.
    float3 p=float3((2*uv-1)*tanHalf,1)*z;
    float sy,cy,sp,cp;sincos(angle.x,sy,cy);sincos(angle.y,sp,cp);
    p=float3(p.x,cp*p.y-sp*p.z,sp*p.y+cp*p.z);
    p=float3(cy*p.x-sy*p.z,p.y,sy*p.x+cy*p.z);
    MeshVertex o;o.pos=float4(p.x/tanHalf.x,-p.y/tanHalf.y,p.z*.5,p.z);
    o.uv=uv;o.z=z;return o;
}
[maxvertexcount(3)]
void MeshGS(triangle MeshVertex v[3],inout TriangleStream<MeshVertex> stream){
    float lo=min(v[0].z,min(v[1].z,v[2].z));
    float hi=max(v[0].z,max(v[1].z,v[2].z));
    // Do not connect foreground geometry to distant background.
    if(hi>lo*1.35||min(v[0].pos.w,min(v[1].pos.w,v[2].pos.w))<=.01)return;
    stream.Append(v[0]);stream.Append(v[1]);stream.Append(v[2]);stream.RestartStrip();
}
float4 MeshBasePS(float4 pos:SV_Position):SV_Target {
    return Warped.Load(int3(int2(pos.xy),0));
}
float4 MeshPS(MeshVertex v):SV_Target {
    float2 dst=v.pos.xy*invSize;
    if(any(v.uv<0)||any(v.uv>1))discard;
    // Keep original extrapolated color where temporal segmentation marks HUD,
    // viewmodel or independently moving foreground. Never freeze rectangles.
    float a=Mask.SampleLevel(linearClamp,dst,0);
    float b=Mask.SampleLevel(linearClamp,v.uv,0);
    if(max(a,b)>.48)discard;
    return Warped.SampleLevel(linearClamp,v.uv,0);
}
'''
s=once(s,')SHADER";',mesh+')SHADER";')
anchor='Check(dev->CreateGraphicsPipelineState(&p,IID_PPV_ARGS(&generated_)),"generated correction pipeline");'
s=once(s,anchor,anchor+r'''
        Ptr<ID3DBlob> meshVS,meshGS,meshPS,meshBasePS;
        error.Reset();Check(D3DCompile(shader,sizeof(shader)-1,nullptr,nullptr,nullptr,"MeshVS","vs_5_0",D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&meshVS,&error),"mesh VS");
        error.Reset();Check(D3DCompile(shader,sizeof(shader)-1,nullptr,nullptr,nullptr,"MeshGS","gs_5_0",D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&meshGS,&error),"mesh GS");
        error.Reset();Check(D3DCompile(shader,sizeof(shader)-1,nullptr,nullptr,nullptr,"MeshPS","ps_5_0",D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&meshPS,&error),"mesh PS");
        error.Reset();Check(D3DCompile(shader,sizeof(shader)-1,nullptr,nullptr,nullptr,"MeshBasePS","ps_5_0",D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&meshBasePS,&error),"mesh background");
        p.PS={meshBasePS->GetBufferPointer(),meshBasePS->GetBufferSize()};
        Check(dev->CreateGraphicsPipelineState(&p,IID_PPV_ARGS(&meshBase_)),"mesh background pipeline");
        p.VS={meshVS->GetBufferPointer(),meshVS->GetBufferSize()};
        p.GS={meshGS->GetBufferPointer(),meshGS->GetBufferSize()};
        p.PS={meshPS->GetBufferPointer(),meshPS->GetBufferSize()};
        Check(dev->CreateGraphicsPipelineState(&p,IID_PPV_ARGS(&mesh_)),"depth mesh pipeline");
''')
# Mesh consumes the last accepted depth plane, and only near its capture timestamp.
s=once(s,"if(!ai_.Apply(list,index,depth_.Get(),timestamp,sample)){","meshStamp_=0;\n        if(!ai_.Apply(list,index,depth_.Get(),timestamp,sample)){")
s=once(s,'        Barrier(list,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);','        meshStamp_=timestamp;\n        Barrier(list,back,D3D12_RESOURCE_STATE_PRESENT,D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);')
s=once(s,'        Check(slot.alloc->Reset(),"generated allocator");Check(l->Reset(slot.alloc.Get(),generated_.Get()),"generated list");',r'''
        LARGE_INTEGER now{};QueryPerformanceCounter(&now);
        const bool scene=meshStamp_>0 && now.QuadPart>=meshStamp_ &&
            now.QuadPart-meshStamp_<=meshFrequency_*50/1000 &&
            std::abs(yaw)+std::abs(pitch)<.08f;
        Check(slot.alloc->Reset(),"generated allocator");
        Check(l->Reset(slot.alloc.Get(),scene?meshBase_.Get():generated_.Get()),"generated list");''')
s=once(s,'        l->DrawInstanced(3,1,0,0);\n        Barrier(l,back,D3D12_RESOURCE_STATE_RENDER_TARGET,D3D12_RESOURCE_STATE_PRESENT);',r'''
        l->DrawInstanced(3,1,0,0);
        if(scene && (std::abs(yaw)+std::abs(pitch)>1e-6f)){
            l->SetPipelineState(mesh_.Get());
            l->DrawInstanced(128*72*6,1,0,0);
        }
        Barrier(l,back,D3D12_RESOURCE_STATE_RENDER_TARGET,D3D12_RESOURCE_STATE_PRESENT);''')
# SceneDepth is sampled only by VS, already in NON_PIXEL_SHADER_RESOURCE.
p.write_text(s)
p=root/"tests/compile_shaders.cpp"
s=p.read_text()
s=once(s,'{"VS","PS","PSGenerated"}','{"VS","PS","PSGenerated","MeshVS","MeshGS","MeshPS","MeshBasePS"}')
s=once(s,'entry[0]==\'V\'?"vs_5_0":"ps_5_0"','(std::string(entry)=="VS"||std::string(entry)=="MeshVS")?"vs_5_0":(std::string(entry)=="MeshGS"?"gs_5_0":"ps_5_0")')
s='#include <string>\n'+s
p.write_text(s)
print("Scene3D depth mesh, temporal foreground preservation and shader validation patched")
