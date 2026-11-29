from pathlib import Path
import hashlib
root=Path('source')
def edit(name, pairs):
    p=root/name
    s=p.read_bytes().decode('utf-8')
    for a,b in pairs:
        if s.count(a)!=1: raise RuntimeError((name,a,s.count(a)))
        s=s.replace(a,b,1)
    p.write_bytes(s.encode('utf-8'))
p=root/'src/main.cpp'
s=p.read_bytes().decode('utf-8')
a=s.index('RECT client_on_display(')
b=s.index('void play(',a)
s=s[:a]+s[b:]
a=s.index('\n\nclass Launcher {')
b=s.index('\n}\n\nint wmain',a)
s=s[:a]+s[b:]
p.write_bytes(s.encode('utf-8'))
edit('src/main.cpp',[
('#include <vector>\n#include <dwmapi.h>\n',''),
('    HWND window = nullptr;\n    RECT source_bounds{};\n',''),
('void play(const Options& config, DesktopCapture* capture, const OutputInfo& destination,\n          const bool* stop = nullptr)','void play(const Options& config, DesktopCapture* capture, const OutputInfo& destination)'),
('    RECT previous_region{};\n    auto last_frame = start;\n',''),
('if (events.close || (stop && *stop))','if (events.close)'),
('        if (config.window && (!IsWindow(config.window) || IsIconic(config.window) || !IsWindowVisible(config.window)))\n            throw std::runtime_error("Selected window closed, minimized or hidden.");\n',''),
('        if (capture && !renderer.ready() && now - last_frame > 5s)\n            throw std::runtime_error("NvFBC did not deliver a GPU frame within five seconds.");\n',''),
('                    RECT region{0, 0, static_cast<LONG>(frame->width), static_cast<LONG>(frame->height)};\n                    if (config.window)\n                        region = client_on_display(config.window, config.source_bounds);\n                    const bool changed = frame->discontinuity || !EqualRect(&previous_region, &region);\n                    previous_region = region;\n                    last_frame = now;\n                    if (changed) {','                    if (frame->discontinuity) {'),
('                    renderer.accept(frame->texture(), static_cast<unsigned>(region.right - region.left),\n                                    static_cast<unsigned>(region.bottom - region.top), changed,\n                                    static_cast<unsigned>(region.left), static_cast<unsigned>(region.top));','                    renderer.accept(frame->texture(), frame->width, frame->height, frame->discontinuity);'),
('    }\n\n\n}\n\n}\n\nint wmain','    }\n\n    if (capture && !renderer.ready())\n        std::wcerr << L"NvFBC did not deliver a frame. Use --probe for a capture-only test.\\n";\n}\n\n}\n\nint wmain'),
('        if (argc == 1) {\n            FreeConsole();\n            return Launcher{}.run();\n        }\n',''),
('        if (argc == 1) MessageBoxA(nullptr, error.what(), "NvFBC FrameGen - Error", MB_OK | MB_ICONERROR);\n        else std::cerr','        std::cerr')])
edit('src/renderer.hpp',[(', unsigned x = 0, unsigned y = 0','')])
edit('src/renderer.cpp',[
(', unsigned x, unsigned y)',')'),
('x > capture.Width || y > capture.Height || width > capture.Width - x || height > capture.Height - y','width > capture.Width || height > capture.Height'),
('const D3D11_BOX region{x, y, 0, x + width, y + height, 1};','const D3D11_BOX region{0, 0, 0, width, height, 1};')])
edit('CMakeLists.txt',[('gdi32 dwmapi)','gdi32)')])
p=root/'README.md'
s=p.read_bytes().decode('utf-8')
a=s.index('Extract the compiled ZIP.')
b=s.index('\n\n',s.index('For the existing command-line modes,',a))
s=s[:a]+'Extract the ZIP. Keep the `shaders` directory next to `FrameGen.exe`. Open PowerShell in that directory.'+s[b:]
s=s[:s.index('\n## AppVeyor')].rstrip()+'\n'
p.write_bytes(s.encode('utf-8'))
expected={
'README.md':'2b18a93ba34cefa2770bf238b92cd383c81dc90710f193fe8091375f82f5b900',
'CMakeLists.txt':'7860a2f1fea8909a1ed15ef5709164ffa517174ba55609486ff47055ef2c57e8',
'src/capture.cpp':'0f98eb20119c2e3646c3f8f48ec65b1f2acd005a3b87f8ab7a1c1eaa03b759d3',
'src/capture.hpp':'fb2033cd80ee2313777a871be90531b3ed41b01c674ec03dfba0914d0f4ae2bf',
'src/main.cpp':'6b19c36d76ed4431269851e91081d074a2d2c1ce2d8b8c2139066f30af0ad0c2',
'src/pacer.hpp':'14792c3840e07969d02cb5919711e2bbe72c86567d123cd39ac22b72df67e1a9',
'src/preview.cpp':'2ede0d2b372a89698f923b11131daa9b2efa050ff6e9a6bccabd13981f5bc354',
'src/preview.hpp':'ed071b33c7d8d1597f2d7395dd87691e174b186ddf9db09fb7649cd52a150e0c',
'src/renderer.cpp':'b1e76791eddeb88e754d1d171e539489f5a276216767adda42050aa136001688',
'src/renderer.hpp':'f6b68aaddfa15c29dbb20f4c05d5751b3b9f933a2c03250a3f3c391759ccebcb',
'tests/pacer_test.cpp':'c8245406a2568596fb684cfdf30844fe3d27ec783bff0d499e4f6089bdc3c8ae',
'shaders/demo.hlsl':'263c9cd7758238f51fe89c6ee9dbca79f4fc18bb0f1f02121240c4ac9da3dafa',
'shaders/extrapolate.hlsl':'01c3f010fea264392a7530ab5c1c581183c103a4b2d2c975b6d7c80ba9fb8387',
'shaders/fullscreen.hlsl':'8abfc46b2cdff4ebc48ca35e329f61ff1d95ce7a5b84c62c0fa8e119fd0a9812',
'shaders/luma.hlsl':'ea36a68dfba62b382b540645aae50295ae016e6724826fe3fbef551046e4e026',
'shaders/motion.hlsl':'709d8ee7f31ac8afa2e7438ed5082ae9d9f927868d451d0d'}
for name,want in expected.items():
    actual=hashlib.sha256((root/name).read_bytes()).hexdigest()
    if actual!=want: raise RuntimeError(f'Original hash mismatch: {name}: {actual}')
print('All original source files verified SHA-256.')
