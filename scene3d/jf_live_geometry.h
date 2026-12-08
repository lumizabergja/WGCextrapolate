#pragma once
#include "jf_scene_replay.h"
#include <memory>
#include <fstream>
#include <sstream>

namespace jf_live {
inline bool Enabled(){wchar_t v[8]{};return GetEnvironmentVariableW(L"FG_LIVE_DA3",v,8)==1&&v[0]==L'1';}
class Geometry {
    using State=D3D12_RESOURCE_STATES;
    struct Frame {
        jf_scene::Uploaded depth,motion;
        std::array<float,16> projection{},source{},target{};
    };
    ComPtr<ID3D12Device> device_;
    std::shared_ptr<Frame> current_,slots_[4];
    std::filesystem::path folder_;
    HANDLE process_=nullptr,job_=nullptr;
    UINT64 serial_=0;
    static void Write(const std::filesystem::path& p,const void* data,size_t size){
        std::ofstream f(p,std::ios::binary|std::ios::trunc);
        jf_scene::Need(bool(f.write(static_cast<const char*>(data),std::streamsize(size))),"DA3 input write failed");
    }
    void CheckWorker(){
        if(std::filesystem::exists(folder_/L"error.txt")){
            std::ifstream f(folder_/L"error.txt");std::ostringstream s;s<<f.rdbuf();
            throw std::runtime_error("DA3 worker: "+s.str());
        }
        if(WaitForSingleObject(process_,0)!=WAIT_TIMEOUT)throw std::runtime_error("DA3 worker exited; check Python/CUDA/model installation");
    }
    template<class Predicate> void Await(Predicate pred,DWORD timeout){
        const auto begin=GetTickCount64();
        while(!pred()){
            CheckWorker();
            if(GetTickCount64()-begin>timeout)throw std::runtime_error("DA3 worker timed out");
            Sleep(1);
        }
        CheckWorker();
    }
    void Start(){
        if(process_)return;
        wchar_t python[32768]{};
        const DWORD n=GetEnvironmentVariableW(L"FG_DA3_PYTHON",python,DWORD(sizeof(python)/sizeof(*python)));
        jf_scene::Need(n>0&&n<sizeof(python)/sizeof(*python),"Set FG_DA3_PYTHON to the CUDA-enabled Python executable");
        const std::filesystem::path py(python);
        jf_scene::Need(std::filesystem::is_regular_file(py),"DA3 Python executable missing");
        wchar_t exe[32768]{};GetModuleFileNameW(nullptr,exe,DWORD(sizeof(exe)/sizeof(*exe)));
        const auto script=std::filesystem::path(exe).parent_path()/L"Scene3D"/L"live_da3_worker.py";
        jf_scene::Need(std::filesystem::is_regular_file(script),"DA3 worker script missing");
        folder_=std::filesystem::temp_directory_path()/(L"FG-DA3-"+std::to_wstring(GetCurrentProcessId())+L"-"+std::to_wstring(GetTickCount64()));
        std::filesystem::create_directories(folder_);
        job_=CreateJobObjectW(nullptr,nullptr);jf_scene::Need(job_!=nullptr,"DA3 job create failed");
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION info{};info.BasicLimitInformation.LimitFlags=JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        jf_scene::Need(SetInformationJobObject(job_,JobObjectExtendedLimitInformation,&info,sizeof(info))!=0,"DA3 job setup failed");
        std::wstring cmd=L"\""+py.wstring()+L"\" -u \""+script.wstring()+L"\" \""+folder_.wstring()+L"\" 504";
        STARTUPINFOW si{};si.cb=sizeof(si);PROCESS_INFORMATION pi{};
        jf_scene::Need(CreateProcessW(py.c_str(),cmd.data(),nullptr,nullptr,FALSE,CREATE_NO_WINDOW|CREATE_SUSPENDED,nullptr,nullptr,&si,&pi)!=0,"DA3 worker start failed");
        process_=pi.hProcess;
        if(!AssignProcessToJobObject(job_,process_)){TerminateProcess(process_,1);CloseHandle(pi.hThread);throw std::runtime_error("DA3 worker job assignment failed");}
        ResumeThread(pi.hThread);CloseHandle(pi.hThread);
        Await([&]{return std::filesystem::exists(folder_/L"ready");},600000);
    }
public:
    ~Geometry(){Stop();}
    bool Active()const{return device_.Get()!=nullptr;}
    void Init(ID3D12Device* d){if(Enabled())device_=d;}
    void Stop()noexcept{
        if(job_){CloseHandle(job_);job_=nullptr;}
        if(process_){WaitForSingleObject(process_,2000);CloseHandle(process_);process_=nullptr;}
        if(!folder_.empty()){std::error_code ec;std::filesystem::remove_all(folder_,ec);}
    }
    void Reset(){current_.reset();if(process_)Stop();serial_=0;}
    // Called only for a fresh real/generated anchor, after its color copy
    // has been recorded. Split the list to read precisely that anchor.
    void Acquire(ID3D12GraphicsCommandList* l,ID3D12CommandAllocator* alloc,
                 ID3D12CommandQueue* q,ID3D12Resource* color,UINT slot,bool fresh){
        if(!Active())return;
        slots_[slot].reset(); // compositor already checked this slot's fence
        if(fresh||!current_){
            Start();
            const auto desc=color->GetDesc();
            const UINT w=UINT(desc.Width),h=desc.Height;
            const bool bgra=desc.Format==DXGI_FORMAT_B8G8R8A8_UNORM||desc.Format==DXGI_FORMAT_B8G8R8A8_UNORM_SRGB;
            jf_scene::Need(bgra||desc.Format==DXGI_FORMAT_R8G8B8A8_UNORM||desc.Format==DXGI_FORMAT_R8G8B8A8_UNORM_SRGB,"Unsupported DA3 color format");
            D3D12_PLACED_SUBRESOURCE_FOOTPRINT layout{};UINT rows=0;UINT64 row=0,total=0;
            device_->GetCopyableFootprints(&desc,0,1,0,&layout,&rows,&row,&total);
            jf_scene::Need(rows==h&&row==UINT64(w)*4,"DA3 readback extent mismatch");
            auto rb=jf_scene::Buffer(device_.Get(),total,D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
            jf_scene::ReplayTransition(l,color,D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE,D3D12_RESOURCE_STATE_COPY_SOURCE);
            D3D12_TEXTURE_COPY_LOCATION src{};src.pResource=color;src.Type=D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
            D3D12_TEXTURE_COPY_LOCATION dst{};dst.pResource=rb.Get();dst.Type=D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;dst.PlacedFootprint=layout;
            l->CopyTextureRegion(&dst,0,0,0,&src,nullptr);
            jf_scene::ReplayTransition(l,color,D3D12_RESOURCE_STATE_COPY_SOURCE,D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);
            HR(l->Close(),"DA3 split close");ID3D12CommandList* lists[]={l};q->ExecuteCommandLists(1,lists);jf_scene::Wait(device_.Get(),q);
            void* ptr=nullptr;D3D12_RANGE range{0,SIZE_T(total)};HR(rb->Map(0,&range,&ptr),"DA3 readback map");
            std::vector<unsigned char> rgba(size_t(w)*h*4);
            for(UINT y=0;y<h;++y)memcpy(rgba.data()+size_t(y)*w*4,static_cast<const unsigned char*>(ptr)+layout.Offset+UINT64(y)*layout.Footprint.RowPitch,size_t(row));
            D3D12_RANGE none{0,0};rb->Unmap(0,&none);
            if(bgra)for(size_t i=0;i<rgba.size();i+=4)std::swap(rgba[i],rgba[i+2]);
            Write(folder_/L"image.rgba",rgba.data(),rgba.size());
            const auto tag=++serial_;const auto req=std::to_string(tag)+" "+std::to_string(w)+" "+std::to_string(h);
            Write(folder_/L"request.tmp",req.data(),req.size());
            jf_scene::Need(MoveFileExW((folder_/L"request.tmp").c_str(),(folder_/L"request.txt").c_str(),MOVEFILE_REPLACE_EXISTING)!=0,"DA3 request publish failed");
            Await([&]{std::ifstream f(folder_/L"done.txt");UINT64 got=0;return bool(f>>got)&&got==tag;},120000);
            auto depth=jf_scene::Read(folder_/L"depth.f32",size_t(w)*h*4);
            auto motion=jf_scene::Read(folder_/L"motion.f16x2",size_t(w)*h*4);
            auto matrices=jf_scene::Read(folder_/L"matrices.f32",32*sizeof(float));
            auto frame=std::make_shared<Frame>();
            memcpy(frame->projection.data(),matrices.data(),16*sizeof(float));
            memcpy(frame->source.data(),matrices.data()+16*sizeof(float),16*sizeof(float));
            // Previous list completed; reset the list for uploads and NGX.
            HR(l->Reset(alloc,nullptr),"DA3 split reset");
            frame->depth=jf_scene::Texture(device_.Get(),l,w,h,DXGI_FORMAT_R32_FLOAT,4,depth);
            frame->motion=jf_scene::Texture(device_.Get(),l,w,h,DXGI_FORMAT_R16G16_FLOAT,4,motion);
            current_=std::move(frame);
        }
        slots_[slot]=current_;
    }
    JfNativeLatewarp::SceneInput Input(float yaw,float pitch){
        jf_scene::Need(current_!=nullptr,"No matching DA3 geometry");
        auto& f=*current_;const float cy=cosf(yaw),sy=sinf(yaw),cp=cosf(pitch),sp=sinf(pitch);
        const float r[16]={cy,sy*sp,sy*cp,0,0,cp,-sp,0,-sy,cy*sp,cy*cp,0,0,0,0,1};
        for(int i=0;i<4;++i)for(int j=0;j<4;++j){
            float x=0;for(int k=0;k<4;++k)x+=f.source[i*4+k]*r[k*4+j];f.target[i*4+j]=x;
        }
        return {f.depth.tex.Get(),f.motion.tex.Get(),f.projection.data(),f.source.data(),f.target.data()};
    }
};
}
