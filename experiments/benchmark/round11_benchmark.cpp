// Benchmark the actual V1 Round 11 kernels on CPU using the existing CUDA mock.
// This measures quality and host execution time, NOT GPU latency.
#define main original_fixture_main
#include "neural_test.cpp"
#undef main

int main(int argc,char** argv){
 if(argc!=6){std::cerr<<"usage: benchmark input.bgra output.bgra width height fraction\n";return 2;}
 int w=atoi(argv[3]),h=atoi(argv[4]);float t=std::stof(argv[5]);
 if(w<1||h<1||t<=0||t>=1)return 2;
 size_t n=size_t(w)*h;
 std::vector<uchar4> frames(3*n),dst(n);
 std::ifstream f(argv[1],std::ios::binary);
 f.read(reinterpret_cast<char*>(frames.data()),frames.size()*sizeof(uchar4));if(!f)return 2;
 Neural model;model.init(0,0,w,h,w,w);
 auto start=std::chrono::steady_clock::now();
 for(int j=0;j<3;j++)model.prepare((uintptr_t)(frames.data()+j*n),j>0);
 auto ready=std::chrono::steady_clock::now();
 model.generate((uintptr_t)(frames.data()+2*n),(uintptr_t)dst.data(),t);
 auto end=std::chrono::steady_clock::now();
 std::ofstream out(argv[2],std::ios::binary);out.write(reinterpret_cast<char*>(dst.data()),n*sizeof(uchar4));
 if(!out)return 2;
 std::cout<<std::chrono::duration<double,std::milli>(ready-start).count()/2<<" "
          <<std::chrono::duration<double,std::milli>(end-ready).count()<<"\n";
}
