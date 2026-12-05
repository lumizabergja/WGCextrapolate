from pathlib import Path
p=Path("fg/source/dlss_bridge.cpp")
s=p.read_text(encoding="utf-8")
anchor='    module=LoadLibraryExW((dir+L"\\\\sl.interposer.dll").c_str(),nullptr,LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR|LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);\n    if(!module) throw std::runtime_error("Cannot load sl.interposer.dll; extract the entire ZIP first.");'
replacement=r'''    const auto interposerPath=std::filesystem::path(dir)/L"sl.interposer.dll";
    if(!std::filesystem::is_regular_file(interposerPath))
        throw std::runtime_error("sl.interposer.dll absent beside FG.exe (not the working directory).");
    // The existing loader already used an absolute path. Keep secure search
    // flags and include the app directory and System32 for dependencies.
    module=LoadLibraryExW(interposerPath.c_str(),nullptr,
        LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR|LOAD_LIBRARY_SEARCH_APPLICATION_DIR|LOAD_LIBRARY_SEARCH_SYSTEM32|LOAD_LIBRARY_SEARCH_USER_DIRS);
    if(!module) {
        const DWORD code=GetLastError();
        std::string detail="sl.interposer.dll exists, Windows LoadLibraryExW error "+std::to_string(code);
        if(code==ERROR_MOD_NOT_FOUND) detail+=" (a dependent DLL may be missing; install Microsoft Visual C++ x64 runtime)";
        else if(code==ERROR_BAD_EXE_FORMAT) detail+=" (wrong architecture or damaged binary)";
        else if(code==ERROR_ACCESS_DENIED || code==ERROR_INVALID_IMAGE_HASH) detail+=" (Windows access or code integrity policy)";
        else if(code==ERROR_DLL_INIT_FAILED) detail+=" (DLL initialization failed)";
        else if(code==ERROR_PROC_NOT_FOUND) detail+=" (dependency export missing)";
        throw std::runtime_error(detail);
    }'''
if s.count(anchor)!=1: raise RuntimeError("Streamline loader anchor mismatch")
p.write_text(s.replace(anchor,replacement),encoding="utf-8")
print("Streamline absolute-path loader diagnostics applied; signature checks unchanged")
