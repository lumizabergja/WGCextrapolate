#pragma once
#include <string>
#include <cwctype>
inline int selectProfile(std::wstring title,int selected){
    if(selected>0 && selected<=5) return selected;
    for(auto& c:title)c=static_cast<wchar_t>(std::towlower(c));
    if(title.find(L"counter-strike 2")!=std::wstring::npos || title==L"cs2") return 3;
    if(title.find(L"league of legends")!=std::wstring::npos)return 2;
    return 1;
}
