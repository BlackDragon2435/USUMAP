// offsets.hpp - versioned addresses for the USUM follower plugin.
//
// Every value here is either
//   * mirrored from the Python side (kept in sync by
//     "ApWorld Files Unzipped/test/test_follower_source.py"), or
//   * explicitly 0 / verified=false because nobody has reverse engineered it.
//
// Do NOT fill in an EngineHooks row from guesswork: the plugin only drives a
// follower when every hook of the running revision is non-zero AND
// verified=true; otherwise it stays in read-only diagnostics mode.
#pragma once

#include <cstdint>

namespace usum_follower {

enum class Game : uint8_t { UltraSun = 0, UltraMoon = 1 };

constexpr uint64_t kTitleUltraSun = 0x00040000001B5000ULL;
constexpr uint64_t kTitleUltraMoon = 0x00040000001B5100ULL;

// code.bin is mapped here; code.bin offset + kProcessImageVa = runtime VA.
constexpr uint32_t kProcessImageVa = 0x00100000;
// Application linear heap ("new" mapping) and how far the save scan looks.
constexpr uint32_t kLinearHeapVa = 0x30000000;
constexpr uint32_t kLinearHeapScanSize = 0x08000000;

// ---------------------------------------------------------------------------
// Save buffer layout (client_logic.py; PKHeX SAV7USUM). Same on every revision.
// ---------------------------------------------------------------------------
namespace save {
constexpr uint32_t kMyStatus = 0x01400;
constexpr uint32_t kMyStatusGame = 0x04;
constexpr uint32_t kParty = 0x01600;
constexpr uint32_t kPartyRecord = 0x104;
constexpr uint32_t kPartySlots = 6;
constexpr uint32_t kPartyCount = kParty + kPartyRecord * kPartySlots;
constexpr uint32_t kZukan = 0x02C00;
constexpr uint32_t kZukanMagic = 0x2F120F17;
constexpr uint32_t kMisc = 0x04400;
constexpr uint32_t kMiscMoney = 0x04;
constexpr uint32_t kMoneyMax = 9999999;
constexpr uint8_t kGameByteUltraSun = 32;
constexpr uint8_t kGameByteUltraMoon = 33;
// Unverified hint (AlolanCTRPF v1.2 trainer-ID address minus MyStatus);
// game_state.SAVE_VA_HINTS. The plugin scans the whole heap if it misses.
constexpr uint32_t kVaHint = 0x33011418;
constexpr uint32_t kHintWindow = 0x00100000;
}  // namespace save

// ---------------------------------------------------------------------------
// Executable fingerprints (rom_profiles.py / shiny_patcher.py). Revision
// detection accepts either the clean or the QoL-patched instruction words.
// ---------------------------------------------------------------------------
constexpr uint32_t kInstantTextOriginal[2] = {0xE5D05000, 0xE1A04001};  // LDRB R5,[R0] ; MOV R4,R1
constexpr uint32_t kInstantTextPatched[2] = {0xE3A05003, 0xE3A04003};   // MOV R5,#3 ; MOV R4,#3
constexpr uint32_t kRemoveOutlinesOriginal = 0xE5802004;                // STR R2,[R0,#4]
constexpr uint32_t kRemoveOutlinesPatched = 0xE320F000;                 // NOP

struct Fingerprint {
    uint32_t instant_text[2];  // code.bin offsets
    uint32_t remove_outlines;  // code.bin offset
};

// ---------------------------------------------------------------------------
// Battle probe (game_state.RUNTIME_PROBES). Sourced from AlolanCTRPF for
// v1.2 only and borrowed by v1.0/v1.1 - unverified on every revision.
// ---------------------------------------------------------------------------
struct BattleProbe {
    uint32_t status_va;
    uint32_t status_value;
    uint32_t substatus_offset;
    uint32_t substatus_value;
    uint32_t party_table_va;
    uint32_t species_offset;
    uint32_t hp_offsets[2];
    bool verified;
};

constexpr BattleProbe kBattleProbeAlolanV12 = {
    0x30000158, 0x00040001, 0x28, 3, 0x30000484, 0x0C, {0x0E, 0x10}, false,
};

// ---------------------------------------------------------------------------
// Field engine hooks. NONE of these are known yet. They are what a working
// follower needs and what has to be found with a debugger (see README.md,
// "Reverse-engineering checklist"). Field code lives partly in CROs that load
// at run-time addresses, so several of these may end up as "CRO name + offset"
// rather than fixed VAs.
// ---------------------------------------------------------------------------
struct EngineHooks {
    uint32_t player_actor_ptr;    // pointer to the player's field actor (position xyz, yaw)
    uint32_t field_scene_state;   // overworld / event script / menu / map-change state
    uint32_t ride_state;          // currently mounted Poke Ride (0 = on foot)
    uint32_t zone_id;             // current zone, for cramped-interior filtering and trail reset
    uint32_t model_create_fn;     // create a field model from the Pokemon model GARC (a/0/9/4)
    uint32_t model_destroy_fn;
    uint32_t model_transform_fn;  // set position / rotation
    uint32_t model_motion_fn;     // play idle / walk / run motion
    bool verified;

    constexpr bool Resolved() const {
        return verified && player_actor_ptr && field_scene_state && ride_state && zone_id && model_create_fn &&
               model_destroy_fn && model_transform_fn && model_motion_fn;
    }
};

constexpr EngineHooks kHooksUnknown = {0, 0, 0, 0, 0, 0, 0, 0, false};

struct RevisionBinding {
    Game game;
    const char* version;
    Fingerprint fingerprint;
    BattleProbe battle;
    EngineHooks hooks;
};

// clang-format off
constexpr RevisionBinding kBindings[] = {
    {Game::UltraSun,  "1.0", {{0x2D08FC, 0x2D0058}, 0x32E2B8}, kBattleProbeAlolanV12, kHooksUnknown},
    {Game::UltraSun,  "1.1", {{0x2D1B54, 0x2D12B0}, 0x32FBA0}, kBattleProbeAlolanV12, kHooksUnknown},
    {Game::UltraSun,  "1.2", {{0x2D1B58, 0x2D12B4}, 0x32FBA4}, kBattleProbeAlolanV12, kHooksUnknown},
    {Game::UltraMoon, "1.0", {{0x2D08FC, 0x2D0058}, 0x32E2B8}, kBattleProbeAlolanV12, kHooksUnknown},
    {Game::UltraMoon, "1.1", {{0x2D1B54, 0x2D12B0}, 0x32FBA0}, kBattleProbeAlolanV12, kHooksUnknown},
    {Game::UltraMoon, "1.2", {{0x2D1B5C, 0x2D12B8}, 0x32FBA8}, kBattleProbeAlolanV12, kHooksUnknown},
};
// clang-format on

constexpr uint32_t kBindingCount = sizeof(kBindings) / sizeof(kBindings[0]);

}  // namespace usum_follower
