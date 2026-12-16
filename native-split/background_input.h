#pragma once
// Presenter-local input mirror. No input is injected into the game, no global
// keyboard hooks, no file logging, and no background collection outside the
// selected foreground game. The regular window remains click-through.
struct BackgroundInput {
    HWND overlay{},game{};
    bool registered=false,enabled=true,conflict=false;
    bool held[256]{};
    explicit BackgroundInput(HWND w,HWND g):overlay(w),game(g){}
    bool active()const{return enabled&&IsWindowVisible(overlay)&&GetForegroundWindow()==game;}
    bool ownDevice(USHORT usage){
        UINT n=0;
        if(GetRegisteredRawInputDevices(nullptr,&n,sizeof(RAWINPUTDEVICE))==UINT(-1))return false;
        if(!n)return false;
        std::vector<RAWINPUTDEVICE> list(n);
        if(GetRegisteredRawInputDevices(list.data(),&n,sizeof(RAWINPUTDEVICE))==UINT(-1))return false;
        for(auto& d:list)if(d.usUsagePage==1&&d.usUsage==usage)return d.hwndTarget==overlay;
        return false;
    }
    bool canRegister(){
        UINT n=0;
        if(GetRegisteredRawInputDevices(nullptr,&n,sizeof(RAWINPUTDEVICE))==UINT(-1))return false;
        if(!n)return true;
        std::vector<RAWINPUTDEVICE> list(n);
        if(GetRegisteredRawInputDevices(list.data(),&n,sizeof(RAWINPUTDEVICE))==UINT(-1))return false;
        for(auto& d:list)if(d.usUsagePage==1&&(d.usUsage==2||d.usUsage==6)&&d.hwndTarget!=overlay)return false;
        return true;
    }
    LPARAM clientPosition(){
        POINT p{};GetCursorPos(&p);ScreenToClient(overlay,&p);
        return MAKELPARAM(short(p.x),short(p.y));
    }
    WPARAM buttons()const{
        return (held[VK_LBUTTON]?MK_LBUTTON:0)|(held[VK_RBUTTON]?MK_RBUTTON:0)|
            (held[VK_MBUTTON]?MK_MBUTTON:0)|(held[VK_XBUTTON1]?MK_XBUTTON1:0)|
            (held[VK_XBUTTON2]?MK_XBUTTON2:0)|(held[VK_SHIFT]?MK_SHIFT:0)|(held[VK_CONTROL]?MK_CONTROL:0);
    }
    void button(UINT vk,UINT msg,bool down,WORD x=0){
        held[vk]=down;
        PostMessageW(overlay,msg,MAKEWPARAM(WORD(buttons()),x),clientPosition());
    }
    void key(UINT vk,bool down,USHORT scan=0,bool ext=false){
        if(vk==0||vk>=255||vk==VK_F6||vk==VK_F8||vk==VK_HOME)return;
        // Only ordinary message copies to our own HWND. ReShade's message pump
        // can recognize these even though it ignores background WM_INPUT.
        const bool was=held[vk];
        held[vk]=down;
        LPARAM bits=1|(LPARAM(scan&0xff)<<16)|(ext?(LPARAM(1)<<24):0)|
            (was?(LPARAM(1)<<30):0)|(!down?(LPARAM(1)<<31):0);
        PostMessageW(overlay,down?WM_KEYDOWN:WM_KEYUP,vk,bits);
    }
    void release(){
        if(held[VK_LBUTTON])button(VK_LBUTTON,WM_LBUTTONUP,false);
        if(held[VK_RBUTTON])button(VK_RBUTTON,WM_RBUTTONUP,false);
        if(held[VK_MBUTTON])button(VK_MBUTTON,WM_MBUTTONUP,false);
        if(held[VK_XBUTTON1])button(VK_XBUTTON1,WM_XBUTTONUP,false,XBUTTON1);
        if(held[VK_XBUTTON2])button(VK_XBUTTON2,WM_XBUTTONUP,false,XBUTTON2);
        for(UINT i=8;i<255;++i)if(held[i])key(i,false);
        std::fill(std::begin(held),std::end(held),false);
    }
    void stop(){
        if(!registered)return;
        release();
        for(USHORT u:{USHORT(2),USHORT(6)})if(ownDevice(u)){
            RAWINPUTDEVICE d{1,u,RIDEV_REMOVE,nullptr};
            RegisterRawInputDevices(&d,1,sizeof(d));
        }
        registered=false;
    }
    void update(){
        if(!active()){stop();return;}
        if(registered||conflict)return;
        if(!canRegister()){
            conflict=true;
            OutputDebugStringW(L"FG: Existing raw input target; not overriding add-on registration.\n");
            return;
        }
        RAWINPUTDEVICE d[]={{1,2,RIDEV_INPUTSINK,overlay},{1,6,RIDEV_INPUTSINK,overlay}};
        registered=RegisterRawInputDevices(d,2,sizeof(d[0]))!=FALSE;
        if(!registered){conflict=true;OutputDebugStringW(L"FG: Background raw input registration failed.\n");}
    }
    void toggle(){enabled=!enabled;conflict=false;update();}
    void message(const MSG& msg){
        if(msg.message!=WM_INPUT||msg.hwnd!=overlay||!registered||!active())return;
        if(GET_RAWINPUT_CODE_WPARAM(msg.wParam)!=RIM_INPUTSINK)return;
        RAWINPUT data{};UINT bytes=sizeof(data);
        if(GetRawInputData(reinterpret_cast<HRAWINPUT>(msg.lParam),RID_INPUT,&data,&bytes,sizeof(RAWINPUTHEADER))==UINT(-1))return;
        if(data.header.dwType==RIM_TYPEKEYBOARD){
            auto& k=data.data.keyboard;
            key(k.VKey,(k.Flags&RI_KEY_BREAK)==0,k.MakeCode,(k.Flags&RI_KEY_E0)!=0);
        }else if(data.header.dwType==RIM_TYPEMOUSE){
            auto& m=data.data.mouse;
            // Native raw mouse motion is delivered at device rate. Legacy mouse
            // positions use the real OS cursor: never move/clip the game cursor.
            if(m.lLastX||m.lLastY)PostMessageW(overlay,WM_MOUSEMOVE,buttons(),clientPosition());
            const USHORT f=m.usButtonFlags;
            if(f&RI_MOUSE_LEFT_BUTTON_DOWN)button(VK_LBUTTON,WM_LBUTTONDOWN,true);
            if(f&RI_MOUSE_LEFT_BUTTON_UP)button(VK_LBUTTON,WM_LBUTTONUP,false);
            if(f&RI_MOUSE_RIGHT_BUTTON_DOWN)button(VK_RBUTTON,WM_RBUTTONDOWN,true);
            if(f&RI_MOUSE_RIGHT_BUTTON_UP)button(VK_RBUTTON,WM_RBUTTONUP,false);
            if(f&RI_MOUSE_MIDDLE_BUTTON_DOWN)button(VK_MBUTTON,WM_MBUTTONDOWN,true);
            if(f&RI_MOUSE_MIDDLE_BUTTON_UP)button(VK_MBUTTON,WM_MBUTTONUP,false);
            if(f&RI_MOUSE_BUTTON_4_DOWN)button(VK_XBUTTON1,WM_XBUTTONDOWN,true,XBUTTON1);
            if(f&RI_MOUSE_BUTTON_4_UP)button(VK_XBUTTON1,WM_XBUTTONUP,false,XBUTTON1);
            if(f&RI_MOUSE_BUTTON_5_DOWN)button(VK_XBUTTON2,WM_XBUTTONDOWN,true,XBUTTON2);
            if(f&RI_MOUSE_BUTTON_5_UP)button(VK_XBUTTON2,WM_XBUTTONUP,false,XBUTTON2);
            if(f&RI_MOUSE_WHEEL){POINT p{};GetCursorPos(&p);PostMessageW(overlay,WM_MOUSEWHEEL,
                MAKEWPARAM(WORD(buttons()),m.usButtonData),MAKELPARAM(short(p.x),short(p.y)));}
        }
    }
    ~BackgroundInput(){stop();}
};
