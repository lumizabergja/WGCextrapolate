from pathlib import Path
root=Path("fg/source")
def sub(s,a,b):
    assert s.count(a)==1,"tensor native2 anchor mismatch: "+a[:160]
    return s.replace(a,b,1)
def edit(n,f):
    p=root/n;p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

# Learned linear residual layer: FP16 weights fitted to 200k synthetic
# noisy motion patches, with motion-boundary outliers and independent
# holdout seed. This is NOT DLSS or a trained game-scene reconstruction
# model. Gate each neighbor by <=2px, cap corrections at .5px per axis.
# Native OFA input and vector grid stay full-resolution; no frame history
# or CPU pixel transfer added. Model uses WMMA FP16 x FP16 -> FP32.
weights=[[13375,39989],[3309,13370],[13362,3604],[38820,13371],
         [13363,36734],[38280,13348],[13372,6013],[35413,13368]]
matrix=[weights[r][c] if r<8 and c<2 else 0 for c in range(16) for r in range(16)]
ptx=r'''
.version 6.4
.target sm_70
.address_size 64
.global .align 32 .b16 model[256]={WEIGHTS};
.visible .entry RefineMotion(
 .param .u64 in_ptr,.param .u64 out_ptr,
 .param .u32 pitch,.param .u32 w,.param .u32 h)
{
 .reg .pred %p<10>;
 .reg .b32 %r<48>;
 .reg .b64 %rd<16>;
 .reg .b16 %hh<4>;
 .reg .f32 %f<24>;
 .reg .b32 %a<8>,%b<8>;
 .reg .f32 %c<8>,%d<8>;
 .shared .align 32 .b8 features[2048];
 .shared .align 32 .b8 results[4096];
 ld.param.u64 %rd0,[in_ptr];
 ld.param.u64 %rd1,[out_ptr];
 ld.param.u32 %r0,[pitch];
 ld.param.u32 %r1,[w];
 ld.param.u32 %r2,[h];
 mov.u32 %r3,%tid.x;
 and.b32 %r4,%r3,31;
 shr.u32 %r5,%r3,5;
 and.b32 %r6,%r4,15;
 mov.u32 %r7,%ctaid.x;
 mad.lo.u32 %r8,%r7,64,%r6;
 mad.lo.u32 %r8,%r5,16,%r8;
 mul.lo.u32 %r9,%r1,%r2;
 setp.lt.u32 %p0,%r8,%r9;
 setp.lt.u32 %p1,%r4,16;
 and.pred %p2,%p0,%p1;
 sub.u32 %r10,%r9,1;
 min.u32 %r11,%r8,%r10;
 rem.u32 %r12,%r11,%r1;
 div.u32 %r13,%r11,%r1;
 mov.u32 %r14,features;
 mad.lo.u32 %r14,%r5,512,%r14;
 mad.lo.u32 %r15,%r6,32,%r14;
 mov.u32 %r16,results;
 mad.lo.u32 %r16,%r5,1024,%r16;
 @!%p1 bra FEATURES_DONE;
 // Clamp tail rows, which participate in collective WMMA but never write.
 mul.wide.u32 %rd2,%r13,%r0;
 mul.wide.u32 %rd3,%r12,4;
 add.u64 %rd4,%rd0,%rd2;
 add.u64 %rd4,%rd4,%rd3;
 ld.global.u32 %r17,[%rd4];
 shl.b32 %r18,%r17,16;
 shr.s32 %r18,%r18,16;
 shr.s32 %r19,%r17,16;
 NEIGHBORS
 mov.u32 %r26,0;
 st.shared.v4.u32 [%r15+16],{%r26,%r26,%r26,%r26};
 FEATURES_DONE:
 bar.sync 0;
 wmma.load.a.sync.aligned.row.m16n16k16.shared.f16 {%a0,%a1,%a2,%a3,%a4,%a5,%a6,%a7},[%r14],16;
 mov.u64 %rd8,model;
 wmma.load.b.sync.aligned.col.m16n16k16.global.f16 {%b0,%b1,%b2,%b3,%b4,%b5,%b6,%b7},[%rd8],16;
 ZERO
 wmma.mma.sync.aligned.row.col.m16n16k16.f32.f32 {%d0,%d1,%d2,%d3,%d4,%d5,%d6,%d7},{%a0,%a1,%a2,%a3,%a4,%a5,%a6,%a7},{%b0,%b1,%b2,%b3,%b4,%b5,%b6,%b7},{%c0,%c1,%c2,%c3,%c4,%c5,%c6,%c7};
 wmma.store.d.sync.aligned.row.m16n16k16.shared.f32 [%r16],{%d0,%d1,%d2,%d3,%d4,%d5,%d6,%d7},16;
 bar.sync 0;
 @!%p2 bra FINISH;
 // Preserve exact zero vectors, bound each learned correction.
 setp.eq.u32 %p3,%r17,0;
 @%p3 bra WRITE;
 mad.lo.u32 %r27,%r6,64,%r16;
 ld.shared.f32 %f0,[%r27];
 ld.shared.f32 %f1,[%r27+4];
 max.f32 %f0,%f0,-0.5;
 min.f32 %f0,%f0,0.5;
 max.f32 %f1,%f1,-0.5;
 min.f32 %f1,%f1,0.5;
 mul.f32 %f0,%f0,32.0;
 mul.f32 %f1,%f1,32.0;
 cvt.rni.s32.f32 %r28,%f0;
 cvt.rni.s32.f32 %r29,%f1;
 add.s32 %r28,%r28,%r18;
 add.s32 %r29,%r29,%r19;
 max.s32 %r28,%r28,-32768;
 min.s32 %r28,%r28,32767;
 max.s32 %r29,%r29,-32768;
 min.s32 %r29,%r29,32767;
 and.b32 %r28,%r28,65535;
 shl.b32 %r29,%r29,16;
 or.b32 %r17,%r28,%r29;
 WRITE:
 mul.wide.u32 %rd9,%r8,4;
 add.u64 %rd9,%rd9,%rd1;
 st.global.u32 [%rd9],%r17;
 FINISH:
 ret;
}
'''
# Four neighbors, each contributes a gated signed dx,dy in pixels.
parts=[]
for n,(dx,dy) in enumerate([(-1,0),(1,0),(0,-1),(0,1)]):
    parts.append(f"""
 add.s32 %r20,%r12,{dx};
 add.s32 %r21,%r13,{dy};
 max.s32 %r20,%r20,0;
 max.s32 %r21,%r21,0;
 sub.u32 %r22,%r1,1;
 sub.u32 %r23,%r2,1;
 min.u32 %r20,%r20,%r22;
 min.u32 %r21,%r21,%r23;
 mul.wide.u32 %rd5,%r21,%r0;
 mul.wide.u32 %rd6,%r20,4;
 add.u64 %rd7,%rd0,%rd5;
 add.u64 %rd7,%rd7,%rd6;
 ld.global.u32 %r24,[%rd7];
 shl.b32 %r25,%r24,16;
 shr.s32 %r25,%r25,16;
 shr.s32 %r24,%r24,16;
 sub.s32 %r25,%r25,%r18;
 sub.s32 %r24,%r24,%r19;
 abs.s32 %r30,%r25;
 abs.s32 %r31,%r24;
 max.s32 %r30,%r30,%r31;
 setp.le.s32 %p4,%r30,64;
 @!%p4 mov.u32 %r25,0;
 @!%p4 mov.u32 %r24,0;
 cvt.rn.f32.s32 %f2,%r25;
 cvt.rn.f32.s32 %f3,%r24;
 mul.f32 %f2,%f2,0.03125;
 mul.f32 %f3,%f3,0.03125;
 cvt.rn.f16.f32 %hh0,%f2;
 cvt.rn.f16.f32 %hh1,%f3;
 mov.b32 %r26,{{%hh0,%hh1}};
 st.shared.u32 [%r15+{n*4}],%r26;
""")
ptx=ptx.replace("WEIGHTS",",".join(str(x) for x in matrix)).replace("NEIGHBORS","\n".join(parts)).replace("ZERO","\n".join(f" mov.f32 %c{i},0f00000000;" for i in range(8)))
(root/"jf_tensor_refine.ptx").write_text(ptx,encoding="ascii")

def cuda(s):
    s=sub(s,"requestedGrid!=4||","requestedGrid!=2||")
    s=sub(s,"init.outGridSize=NV_OF_OUTPUT_VECTOR_GRID_SIZE_4;","init.outGridSize=NV_OF_OUTPUT_VECTOR_GRID_SIZE_2;")
    s=s.replace("native GRAY8, 4x4 FAST cost OFF","native GRAY8, 2x2 FAST cost OFF")
    s=sub(s,"void* halfModule{}; void* halfFunction{};","void* halfModule{}; void* halfFunction{}; void* refineModule{}; void* refineFunction{};")
    # Existing initialization already has the CUDA context current.
    anchor='            if(log_)log_(L"JustFlow: half-resolution CUDA kernel load failed");\n            break;\n        }'
    s=sub(s,anchor,anchor+'''
        // Experimental learned correction, explicitly reported if unavailable.
        // The strict native CUDA OFA backend is not changed by this option.
        wchar_t disableRefine[8]{};
        if(!GetEnvironmentVariableW(L"FG_DISABLE_TENSOR_REFINE",disableRefine,8)){
            static const char refinePtx[]=R"JFTENSOR('''+ptx+''')JFTENSOR";
            if(c.moduleLoad(&c.refineModule,refinePtx)==0 &&
               c.moduleGet(&c.refineFunction,c.refineModule,"RefineMotion")==0){
                if(log_)log_(L"FP16 Tensor Core learned motion refinement enabled (synthetic-trained residual model).");
            }else{
                c.refineFunction=nullptr;
                if(c.refineModule){c.moduleUnload(c.refineModule);c.refineModule=nullptr;}
                if(log_)log_(L"Experimental Tensor Core refinement unavailable; native 2x2 OFA remains active.");
            }
        }''')
    s=sub(s,"        } else if(cudaOutputPitches_[flowSlot]==flowRowBytes) {",
      """        } else if(c.refineFunction && grid_==2) {
            // Direct OFA pitched input -> existing shared packed flow output.
            // Replaces the packing copy; ordered before the original flow fence.
            uint64_t src=cudaOutputPointers_[flowSlot],dst=cudaFlowPointers_[flowSlot];
            UINT pitch=UINT(cudaOutputPitches_[flowSlot]),w=flowW_,h=flowH_;
            void* args[]={&src,&dst,&pitch,&w,&h};
            if(c.launch(c.refineFunction,(w*h+63)/64,1,1,128,1,1,0,cudaOutputStream_,args,nullptr)!=0)break;
        } else if(cudaOutputPitches_[flowSlot]==flowRowBytes) {""")
    s=sub(s,"            c.halfModule=c.halfFunction=nullptr;",
      """            c.halfModule=c.halfFunction=nullptr;
            if(c.refineModule&&c.moduleUnload)c.moduleUnload(c.refineModule);
            c.refineModule=c.refineFunction=nullptr;""")
    return s
edit("nvof_cuda_bridge.cpp",cuda)
edit("dlss_bridge.cpp",lambda s:sub(s,
 'if (nvofGrid!=4) throw std::runtime_error("JustFlow FG requires native NvOFA 4x4 FAST.");',
 'if (nvofGrid!=2) throw std::runtime_error("JustFlow FG requires native NvOFA 2x2 FAST.");'))
edit("v117_extrapolation.h",lambda s:sub(s,"/float2(mw,mh)/4-.5;","/float2(mw,mh)/2-.5;"))
def main(s):
    s=sub(s,"UINT nvofGrid_{4};","UINT nvofGrid_{2};")
    s=sub(s,"warp=0,grid=4;","warp=0,grid=2;")
    s=sub(s,"warp>1 || grid!=4","warp>1 || grid!=2")
    s=sub(s,"nvofGrid_=4; // Full native GRAY8, 4x4 FAST.","nvofGrid_=2; // Full native GRAY8, 2x2 FAST.")
    s=sub(s,'+L" 4 "+engineStopEventName_;','+L" 2 "+engineStopEventName_;')
    return s.replace("4x4 FAST","2x2 FAST")
edit("main.cpp",main)
print("Native 2x2 FAST plus optional Tensor Core FP16 learned residual packing kernel. No game-scene training or hardware test.")
