// Host-only stand-in for <CTRPluginFramework.hpp>, used by `make host-test`
// to syntax-check src/main.cpp without devkitARM. It declares ONLY the
// CTRPF API that main.cpp uses, with the signatures as published in libctrpf.
// It is never linked and is not part of the .3gx build.
#pragma once

#include <cstdint>
#include <string>

#include "3ds.h"

namespace CTRPluginFramework {

class Time {};

class MenuEntry;
using FuncPointer = void (*)(MenuEntry*);

class MenuEntry {
public:
    MenuEntry(const std::string& name, FuncPointer gameFunc, const std::string& note = "");
    MenuEntry(const std::string& name, FuncPointer gameFunc, FuncPointer menuFunc, const std::string& note = "");
};

class PluginMenu {
public:
    using FrameCallback = void (*)(Time);
    PluginMenu(std::string name = "Cheats", u32 major = 0, u32 minor = 1, u32 revision = 0,
               std::string about = "", u32 menuType = 0);
    ~PluginMenu();
    void Append(MenuEntry* item) const;
    int Run() const;
    void SynchronizeWithFrame(bool useSync);
    FrameCallback OnNewFrame;
};

class MessageBox {
public:
    MessageBox(const std::string& title, const std::string& message);
    bool operator()() const;
};

struct OSD {
    static int Notify(const std::string& str);
};

struct Process {
    static u64 GetTitleID();
    static bool CheckAddress(u32 address, u32 perm = 1);
};

struct Utils {
    static std::string Format(const char* fmt, ...);
    static std::string ToHex(u32 x);
};

}  // namespace CTRPluginFramework
