from pathlib import Path
import hashlib
def edit(path, pairs):
 p=Path('fg')/path
 s=p.read_bytes()
 crlf=b'\r\n' in s
 s=s.decode().replace('\r\n','\n')
 for a,b in pairs:
  assert s.count(a)==1,(path,a,s.count(a))
  s=s.replace(a,b)
 p.write_bytes(s.replace('\n','\r\n' if crlf else '\n').encode())
ptx=r'''        static const char downsample[]=R"PTX(.version 6.4
.target sm_70
.address_size 64
.visible .entry Downsample32(
 .param .u64 src, .param .u64 dst,
 .param .u32 sp, .param .u32 dp, .param .u32 sw, .param .u32 sh)
{
 .reg .b32 %r<40>;
 .reg .b64 %d<8>;
 .reg .pred %p<2>;
 ld.param.u64 %d0,[src];
 ld.param.u64 %d1,[dst];
 ld.param.u32 %r0,[sp];
 ld.param.u32 %r1,[dp];
 ld.param.u32 %r2,[sw];
 ld.param.u32 %r3,[sh];
 mov.u32 %r4,%ctaid.x;
 mov.u32 %r5,%tid.x;
 mad.lo.u32 %r6,%r4,8,%r5;
 mov.u32 %r4,%ctaid.y;
 mov.u32 %r5,%tid.y;
 mad.lo.u32 %r7,%r4,8,%r5;
 mov.u32 %r8,0;
 mov.u32 %r9,0;
 mov.u32 %r10,0;
 mov.u32 %r11,0;
 mov.u32 %r12,0;
Lsample:
 and.b32 %r13,%r12,3;
 shr.u32 %r14,%r12,2;
 mad.lo.u32 %r15,%r6,4,%r13;
 mad.lo.u32 %r16,%r7,4,%r14;
 mad.lo.u32 %r15,%r15,2,1;
 mad.lo.u32 %r16,%r16,2,1;
 mul.lo.u32 %r15,%r15,%r2;
 mul.lo.u32 %r16,%r16,%r3;
 shr.u32 %r15,%r15,8;
 shr.u32 %r16,%r16,8;
 shl.b32 %r15,%r15,2;
 mad.lo.u32 %r17,%r16,%r0,%r15;
 cvt.u64.u32 %d2,%r17;
 add.u64 %d3,%d0,%d2;
 ld.global.u32 %r18,[%d3];
 and.b32 %r19,%r18,255;
 bfe.u32 %r20,%r18,8,8;
 bfe.u32 %r21,%r18,16,8;
 bfe.u32 %r22,%r18,24,8;
 add.u32 %r8,%r8,%r19;
 add.u32 %r9,%r9,%r20;
 add.u32 %r10,%r10,%r21;
 add.u32 %r11,%r11,%r22;
 add.u32 %r12,%r12,1;
 setp.lt.u32 %p0,%r12,16;
 @%p0 bra Lsample;
 shr.u32 %r8,%r8,4;
 shr.u32 %r9,%r9,4;
 shr.u32 %r10,%r10,4;
 shr.u32 %r11,%r11,4;
 shl.b32 %r9,%r9,8;
 shl.b32 %r10,%r10,16;
 shl.b32 %r11,%r11,24;
 or.b32 %r8,%r8,%r9;
 or.b32 %r8,%r8,%r10;
 or.b32 %r8,%r8,%r11;
 shl.b32 %r23,%r6,2;
 mad.lo.u32 %r23,%r7,%r1,%r23;
 cvt.u64.u32 %d4,%r23;
 add.u64 %d5,%d1,%d4;
 st.global.u32 [%d5],%r8;
 ret;
}
)PTX";
        if(c.moduleLoad(&cudaDownsampleModule_,downsample)!=0 ||
           c.moduleGet(&cudaDownsampleFunction_,cudaDownsampleModule_,"Downsample32")!=0) {
            if(log_)log_(L"32x32 CUDA downsample kernel load failed.");break;
        }
'''
edit('source/nvof_cuda_bridge.cpp',[
 ('captureWidth_=width_=captureWidth;captureHeight_=height_=captureHeight;', 'captureWidth_=captureWidth;captureHeight_=captureHeight;\n    width_=height_=32; // Fixed experimental OFA image extent, not the capture extent.'),
 ('!width_||!height_||requestedGrid!=4||\n       rawPitchBytes<uint64_t(width_)*4', '!captureWidth_||!captureHeight_||requestedGrid!=4||\n       rawPitchBytes<uint64_t(captureWidth_)*4'),
 ('invalid native-100 input or context','invalid 32x32 input or context'),
 ('    if(!creator||!c.push', '''    c.moduleLoad=Function<CudaApi::CuModuleLoad>(cudaLibrary_,"cuModuleLoadData");
    c.moduleGet=Function<CudaApi::CuModuleGet>(cudaLibrary_,"cuModuleGetFunction");
    c.moduleUnload=Function<CudaApi::CuModuleUnload>(cudaLibrary_,"cuModuleUnload");
    c.launch=Function<CudaApi::CuLaunch>(cudaLibrary_,"cuLaunchKernel");
    if(!c.moduleLoad||!c.moduleGet||!c.moduleUnload||!c.launch||!creator||!c.push'''),
 ('        if(c.fn.nvOFInit(h,&init)!=NV_OF_SUCCESS)break;', '''        st=c.fn.nvOFInit(h,&init);
        if(st!=NV_OF_SUCCESS) {
            if(log_)log_(L"NvOFA 32x32 initialization rejected, status="+std::to_wstring(static_cast<int>(st)));
            break;
        }
'''+ptx),
 ('V55 CUDA-ONLY NVOFA ACTIVE: native 100%, 4x4 FAST cost OFF;', 'CUDA-ONLY NVOFA ACTIVE: 32x32 input, 8x8 vectors, 4x4 FAST cost OFF;'),
 ('!v102::NativeImageFits(maxBytes,width_,height_,pitch)', '!v102::NativeImageFits(maxBytes,captureWidth_,captureHeight_,pitch)'),
 ('    if(dedicatedHistory_||pitch!=cudaRawPitch_)', '''    // Scaled OFA allocations must never be bound to native NvFBC writes.
    // V133 independent history retains the native RAW allocation and downsamples on the prep stream.
    if(width_!=captureWidth_||height_!=captureHeight_) {
        if(activate){reason=L"Cannot alias 32x32 OFA buffers to native capture.";return false;}
        if(pitch!=cudaRawPitch_){reason=L"Native RAW pitch mismatch.";return false;}
        reason=L"32x32 CUDA OFA with independent native RAW capture and downsampled history";
        return true;
    }
    if(dedicatedHistory_||pitch!=cudaRawPitch_)'''),
 ('    if(cudaSourcePointers_[index]==cudaRawPointers_[index] &&', '''    if(width_!=captureWidth_||height_!=captureHeight_) {
        uint64_t src=cudaRawPointers_[index],dst=cudaSourcePointers_[index];
        UINT sp=cudaRawPitch_,dp=cudaSourcePitches_[index],sw=captureWidth_,sh=captureHeight_;
        void* params[]={&src,&dst,&sp,&dp,&sw,&sh};
        if(!cudaDownsampleFunction_ || cudaApi_->launch(cudaDownsampleFunction_,4,4,1,8,8,1,0,
            RawPrepStream(),params,nullptr)!=0)return false;
    } else if(cudaSourcePointers_[index]==cudaRawPointers_[index] &&'''),
 ('            if(cudaMotionModule_&&c.moduleUnload)', '''            if(cudaDownsampleModule_&&c.moduleUnload)c.moduleUnload(cudaDownsampleModule_);
            cudaDownsampleModule_=cudaDownsampleFunction_=nullptr;
            if(cudaMotionModule_&&c.moduleUnload)'''),
 ])
edit('source/nvof_bridge.h',[('    void* cudaMotionModule_{};', '    void* cudaDownsampleModule_{};\n    void* cudaDownsampleFunction_{};\n    void* cudaMotionModule_{};')])
edit('source/main.cpp',[
 ('confidence cost OFF; native 100% only.', 'confidence cost OFF; fixed 32x32 OFA input.'),
 ('L"V52 DIRECT-100: CUDA optical flow operates on "+std::to_wstring(width)+L"x"+\n                   std::to_wstring(height)+L" native captured pixels; no resolution scaler or DX12 OFA path exists."', 'L"32x32 CUDA OFA experiment: native capture "+std::to_wstring(width)+L"x"+\n                   std::to_wstring(height)+L"; 32x32 optical flow input; no DX12 fallback."'),
 ('if(gDLSS.MotionAnalysisWidth()!=width || gDLSS.MotionAnalysisHeight()!=height)\n            throw std::runtime_error("V52 CUDA NvOFA input was not native 100%; no fallback.");', 'if(gDLSS.MotionAnalysisWidth()!=32 || gDLSS.MotionAnalysisHeight()!=32)\n            throw std::runtime_error("32x32 CUDA NvOFA input not active; no fallback.");'),
 ('gDLSS.SetNativePack(d.independentCudaHistory && gV111NativePack);', 'gDLSS.SetNativePack(false); // scaled OFA: never use native-only packing'),
 ('native 100% NvOFA. No intermediate full-frame color transfer.', '32x32 NvOFA. No intermediate full-frame color transfer.') # handled below separately
 ][:-1])
# Raw flow vectors are in the *analysis* pixel space. Keep color dimensions and aspect unchanged.
edit('source/v117_extrapolation.h',[('1.0f/w_,1.0f/h_,0.12f','1.0f/32.0f,1.0f/32.0f,0.12f')])
# Hash assertions continue to pin all the untouched scheduler/capture/INI files.
p=Path('fg/tests/fg_5060_preserve.mjs')
s=p.read_text()
for name in ['source/main.cpp','source/nvof_cuda_bridge.cpp']:
 import re
 s=re.sub(r'("'+re.escape(name)+r'": ")[0-9a-f]+(")',lambda m:m[1]+hashlib.sha256((Path('fg')/name).read_bytes()).hexdigest()+m[2],s)
s=s.replace('V133 scheduler, capture, flow, Reflex and supplied INI are byte-identical','V133 source hashes pin the 32x32 experiment and unchanged capture, Reflex and INI')
p.write_text(s)
edit('source/main.cpp',[
 ('V52 CUDA-ONLY 100% NvOFA starting.', 'CUDA-ONLY 32x32 NvOFA starting.'),
 ('NvFBC CUDA + native 4x4 FAST cost OFF; no DX12 optical-flow backend or scaled motion modes.', 'NvFBC CUDA + 32x32 4x4 FAST cost OFF; no DX12 optical-flow backend.'),
 ('V64 CUDA RAW direct CopyTextureRegion -> DXGI backbuffer, native 100% NvOFA.', 'V64 CUDA RAW direct CopyTextureRegion -> DXGI backbuffer, 32x32 NvOFA.'),
 ('V64 CUDA RAW bilinear stretch -> DXGI backbuffer, 4:3->16:9 supported, native 100% NvOFA.', 'V64 CUDA RAW bilinear stretch -> DXGI backbuffer, 4:3->16:9 supported, 32x32 NvOFA.')
])
# Update source-test fingerprint for changed source only.
p=Path('fg/tests/fg_5060_preserve.mjs')
s=p.read_text()
s=re.sub(r'("source/main.cpp": ")[0-9a-f]+(")',lambda m:m[1]+hashlib.sha256(Path('fg/source/main.cpp').read_bytes()).hexdigest()+m[2],s)
p.write_text(s)
p=Path('fg/START-HERE.txt')
p.write_text('EXPERIMENT: NVOFA 32x32 pixel input, 4x4 FAST, cost OFF; 8x8 motion vectors. Native NvFBC capture and output remain as before. No fallback if driver rejects the size. Use the original FG folder/runtime if necessary. No live GPU validation.\n\n'+p.read_text())
p=Path('fg/tests/nvofa32.mjs')
p.write_text("""import {test} from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
const c=fs.readFileSync('source/nvof_cuda_bridge.cpp','utf8');
const e=fs.readFileSync('source/v117_extrapolation.h','utf8');
test('32 pixels, 4x4 grid, CUDA scaler, native RAW ownership',()=>{
 assert.match(c,/width_=height_=32/);
 assert.match(c,/cudaApi_->launch\\(cudaDownsampleFunction_,4,4,1,8,8,1/);
 assert.match(c,/NativeImageFits\\(maxBytes,captureWidth_,captureHeight_,pitch\\)/);
 assert.match(c,/if\\(activate\\)\\{reason=L"Cannot alias 32x32 OFA buffers/);
 assert.match(c,/RawPrepStream\\(\\),params,nullptr/);
 assert.match(e,/1.0f\\/32.0f,1.0f\\/32.0f/);
 assert.equal(32/4,8);
});
test('sample coordinates always in native RAW bounds, even odd source extents',()=>{
 for(const w of [1,31,32,1279,1280,1440,1920,4096]) for(let x=0;x<32;x++) for(let j=0;j<4;j++){
   const p=Math.floor(((x*4+j)*2+1)*w/256);
   assert.ok(p>=0 && p<w);
 }
});
""")
