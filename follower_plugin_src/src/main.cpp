// main.cpp - CTRPluginFramework entry point for the USUM follower plugin.
//
// Deliberately thin: all logic is in follower_core / follower_runtime, which
// are unit tested on the host. This file only provides
//   * ProcessMemory - in-process reads guarded by Process::CheckAddress,
//   * CreateFieldBackend - the engine binding for the running revision,
//   * the plugin menu (status, on/off toggle).
//
// STATUS: no revision has verified EngineHooks yet (include/offsets.hpp), so
// CreateFieldBackend returns nullptr and the plugin runs in diagnostics-only
// mode: it detects the revision, finds the save, tracks the lead Pokemon and
// the battle probe, and reports all of that in the menu - but it does not
// spawn a model. Use the official Gen7FieldFollower plugin for an in-game
// follower until the hooks are mapped (see README.md).
#include <3ds.h>

#include <CTRPluginFramework.hpp>
#include <cstring>
#include <string>

#include "follower_runtime.hpp"

namespace CTRPluginFramework {
namespace {

using namespace usum_follower;

class ProcessMemory final : public MemoryView {
public:
    bool Read(uint32_t va, void* dst, uint32_t size) const override {
        if (size == 0) return true;
        const uint32_t last = va + size - 1;
        if (last < va) return false;
        // Every page touched must be mapped and readable.
        for (uint32_t page = va & ~0xFFFu;; page += 0x1000) {
            if (!Process::CheckAddress(page)) return false;
            if (page >= (last & ~0xFFFu)) break;
        }
        std::memcpy(dst, reinterpret_cast<const void*>(va), size);
        return true;
    }
};

// Returns the field-engine binding for a revision whose EngineHooks are
// Resolved(). None are yet; implement an EngineFieldBackend (actor read,
// model create/destroy/transform/motion through the hook addresses) here and
// return it once a row in kBindings is filled in and verified.
FieldBackend* CreateFieldBackend(const RevisionBinding* binding) {
    if (binding == nullptr || !binding->hooks.Resolved()) return nullptr;
    return nullptr;
}

ProcessMemory g_memory;
Runtime* g_runtime = nullptr;
bool g_notified = false;

const char* GameName(const RevisionBinding* binding) {
    if (binding == nullptr) return "?";
    return binding->game == Game::UltraSun ? "Ultra Sun" : "Ultra Moon";
}

std::string StatusText() {
    const RuntimeStatus& s = g_runtime->status();
    std::string text = Utils::Format("State: %s\n", PhaseName(s.phase));
    if (s.binding != nullptr) text += Utils::Format("Game: %s v%s\n", GameName(s.binding), s.binding->version);
    if (s.save_base != 0) text += "Save: " + Utils::ToHex(s.save_base) + "\n";
    if (s.phase == Phase::SearchingSave)
        text += Utils::Format("Full scans without a save: %u\n", static_cast<unsigned>(s.save_scans));
    if (s.party_count >= 0) {
        if (s.lead_slot >= 0)
            text += Utils::Format("Lead: slot %d, species %u form %u%s\n", s.lead_slot + 1,
                                  static_cast<unsigned>(s.lead.species), static_cast<unsigned>(s.lead.form),
                                  s.lead.shiny ? " (shiny)" : "");
        else
            text += Utils::Format("Lead: none of %d can follow\n", s.party_count);
    }
    text += Utils::Format("Battle probe: %s (unverified)\n",
                          s.battle == Tri::Yes ? "in battle" : s.battle == Tri::No ? "not in battle" : "unreadable");
    if (!s.backend_present)
        text += "Follower model: not available - engine hooks for this\nrevision are not mapped yet (diagnostics only)\n";
    else if (s.backend_failed)
        text += "Follower model: switched off after an engine error\n";
    else
        text += Utils::Format("Follower: %s, hide flags 0x%X\n", s.follower_visible ? "visible" : "hidden",
                              static_cast<unsigned>(s.hide_reasons));
    text += Utils::Format("Enabled: %s", g_runtime->FollowerEnabled() ? "yes" : "no");
    return text;
}

void OnFrame(Time) {
    if (g_runtime == nullptr) return;
    g_runtime->Frame();
    if (g_notified) return;
    const RuntimeStatus& s = g_runtime->status();
    if (s.phase == Phase::UnknownRevision) {
        OSD::Notify("USUM Follower: unknown game revision - inactive");
        g_notified = true;
    } else if (s.phase == Phase::Running && !s.backend_present) {
        OSD::Notify("USUM Follower: diagnostics only (engine hooks not mapped)");
        g_notified = true;
    }
}

}  // namespace

int main(void) {
    static Runtime runtime(g_memory, nullptr);
    runtime.Start(Process::GetTitleID());
    runtime.AttachBackend(CreateFieldBackend(runtime.status().binding));
    g_runtime = &runtime;

    PluginMenu* menu = new PluginMenu("USUM Follower", 0, 1, 0,
                                      "Follower Pokemon for Pokemon Ultra Sun / Ultra Moon (USUMAP).");
    menu->SynchronizeWithFrame(true);
    menu->OnNewFrame = OnFrame;

    menu->Append(new MenuEntry("Follower status", nullptr,
                               [](MenuEntry*) { MessageBox("USUM Follower", StatusText())(); },
                               "Shows revision, save, lead Pokemon and follower state."));
    menu->Append(new MenuEntry("Toggle follower", nullptr,
                               [](MenuEntry*) {
                                   g_runtime->SetFollowerEnabled(!g_runtime->FollowerEnabled());
                                   OSD::Notify(g_runtime->FollowerEnabled() ? "Follower: on" : "Follower: off");
                               },
                               "Hides or shows the follower for this session."));

    menu->Run();
    delete menu;
    return 0;
}

}  // namespace CTRPluginFramework
