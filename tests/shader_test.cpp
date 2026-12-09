#include <windows.h>
#include <d3dcompiler.h>
#include <wrl/client.h>
#include <iostream>
#include <utility>
int wmain(int argc,wchar_t** argv){
 if(argc!=2)return 2;
 const std::pair<const char*,const char*> entries[]={{"VS","vs_5_1"},{"PS","ps_5_1"}};
 for(auto e:entries){Microsoft::WRL::ComPtr<ID3DBlob> code,err;auto r=D3DCompileFromFile(argv[1],nullptr,nullptr,e.first,e.second,D3DCOMPILE_OPTIMIZATION_LEVEL3,0,&code,&err);if(FAILED(r)){if(err)std::cerr<<static_cast<const char*>(err->GetBufferPointer());return 1;}}
 std::cout<<"PASS: prediction shader VS and PS\n";return 0;
}
