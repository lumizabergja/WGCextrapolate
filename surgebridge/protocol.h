#pragma once
#include <cstdint>
#include <type_traits>
namespace bridge {
constexpr std::uint32_t magic=0x31424746u, version=1, slots=3;
constexpr std::uint32_t feature_bgra=1,feature_fence=2,feature_native=4;
constexpr std::uint32_t required=feature_bgra|feature_fence|feature_native;
enum Kind:std::uint32_t{hello=1,reply=2,offer=3,accept=4,frame=5};
#pragma pack(push,1)
struct Header{std::uint32_t magic_value,ver,kind,bytes;};
struct Hello{Header h;std::uint32_t producer_pid,source_pid;};
struct Reply{Header h;std::uint32_t flags,adapter_low;std::int32_t adapter_high;};
struct Offer{Header h;std::uint32_t width,height,pitch,source_pid;
    std::uint64_t capacity,allocation,qpc_frequency;std::uint16_t names[slots+2][96];};
struct Accept{Header h;std::uint32_t accepted;};
struct Frame{Header h;std::uint32_t slot,source_pid;std::uint64_t sequence,qpc;};
#pragma pack(pop)
template<class T> constexpr Header make(Kind k){return {magic,version,k,sizeof(T)};}
template<class T> constexpr bool valid(const T& m,Kind k){
    return m.h.magic_value==magic&&m.h.ver==version&&m.h.kind==k&&m.h.bytes==sizeof(T);
}
constexpr bool footprint(std::uint64_t capacity,std::uint32_t width,std::uint32_t height,std::uint32_t pitch){
    return width&&height&&pitch&&pitch>=std::uint64_t(width)*4&&pitch%4==0&&std::uint64_t(pitch)*height<=capacity;
}
static_assert(sizeof(Header)==16&&sizeof(Hello)==24&&sizeof(Reply)==28&&sizeof(Offer)==1016&&sizeof(Accept)==20&&sizeof(Frame)==40);
}
