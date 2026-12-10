// follower_core.hpp - platform-independent follower logic.
//
// Nothing in here touches 3DS APIs, so it builds with any C++17 compiler and
// is unit tested on the host (tests/test_core.cpp). It also avoids
// exceptions, RTTI and heap allocation so it links into a CTRPF plugin as-is.
#pragma once

#include <cstddef>
#include <cstdint>

#include "offsets.hpp"

namespace usum_follower {

// ---------------------------------------------------------------------------
// Memory access abstraction (in-process reads on 3DS, fake memory in tests).
// ---------------------------------------------------------------------------
class MemoryView {
public:
    virtual ~MemoryView() = default;
    // Copies `size` bytes at virtual address `va`; false if any byte is unmapped.
    virtual bool Read(uint32_t va, void* dst, uint32_t size) const = 0;

    bool Read32(uint32_t va, uint32_t& out) const;
    bool Read16(uint32_t va, uint16_t& out) const;
    bool Read8(uint32_t va, uint8_t& out) const;
};

// ---------------------------------------------------------------------------
// PK7 party records
// ---------------------------------------------------------------------------
namespace pk7 {
constexpr uint32_t kStoredSize = 0xE8;
constexpr uint32_t kPartySize = 0x104;
constexpr uint32_t kBlockSize = 0x38;
constexpr uint16_t kSpeciesMax = 807;

// In-place, symmetric LCG XOR over [begin, end) seeded with `seed`.
void Crypt(uint8_t* data, uint32_t begin, uint32_t end, uint32_t seed);
// Decrypts a 0x104-byte party record into `out` (blocks unshuffled).
void DecryptParty(const uint8_t* encrypted, uint8_t* out);
// Inverse of DecryptParty (used by tests and diagnostics).
void EncryptParty(const uint8_t* decrypted, uint8_t* out);
// Sum of the u16 words in 0x08..0xE8 equals the stored checksum at 0x06.
bool ChecksumValid(const uint8_t* decrypted);
uint16_t Checksum(const uint8_t* decrypted);
}  // namespace pk7

struct PartyMon {
    bool present;  // slot holds a valid, checksum-correct Pokemon
    uint16_t species;
    uint8_t form;
    bool shiny;
    bool egg;
    uint8_t level;
    uint16_t hp;
    uint16_t max_hp;
};

PartyMon ParsePartyMon(const uint8_t* decrypted);

// Which party member is shown: the first non-egg Pokemon with HP left.
// Returns -1 when nobody qualifies (follower hidden).
int SelectLead(const PartyMon* party, int count);

// What identifies the follower's model. Any change -> despawn + respawn.
struct LeadModel {
    uint16_t species;
    uint8_t form;
    bool shiny;

    bool operator==(const LeadModel& other) const {
        return species == other.species && form == other.form && shiny == other.shiny;
    }
    bool operator!=(const LeadModel& other) const { return !(*this == other); }
};

// ---------------------------------------------------------------------------
// Save buffer discovery and party reading
// ---------------------------------------------------------------------------
// Same rules as client_logic.candidate_save_offsets, minus the bag check:
// Zukan magic, game byte 32/33, money <= cap, party count <= 6.
bool ValidateSave(const MemoryView& memory, uint32_t base);

// Incremental scanner, so a frame never stalls on a full heap scan.
class SaveLocator {
public:
    void Reset();
    // Scans up to `budget` bytes of [begin, end) from where it left off.
    // Returns true once a valid save base has been found (see base()).
    bool Step(const MemoryView& memory, uint32_t begin, uint32_t end, uint32_t budget);
    bool Found() const { return found_; }
    uint32_t base() const { return base_; }
    bool Exhausted() const { return exhausted_; }

private:
    uint32_t cursor_ = 0;
    uint32_t base_ = 0;
    bool started_ = false;
    bool found_ = false;
    bool exhausted_ = false;
};

// Reads and decodes the party; returns the slot count (0..6) or -1 on a read failure.
int ReadParty(const MemoryView& memory, uint32_t save_base, PartyMon* out);

// ---------------------------------------------------------------------------
// Revision detection
// ---------------------------------------------------------------------------
// The binding row for the running game, or nullptr if no single revision's
// instruction fingerprint matches (clean or QoL-patched words accepted).
const RevisionBinding* DetectBinding(const MemoryView& memory, Game game);
bool GameFromTitle(uint64_t title_id, Game& out);

// ---------------------------------------------------------------------------
// Battle probe
// ---------------------------------------------------------------------------
enum class Tri : uint8_t { Unknown, No, Yes };
Tri InBattle(const MemoryView& memory, const BattleProbe& probe);

// ---------------------------------------------------------------------------
// Movement trail and follower controller
// ---------------------------------------------------------------------------
struct Vec3 {
    float x, y, z;
};

float Distance(const Vec3& a, const Vec3& b);

enum class Gait : uint8_t { Idle, Walk, Run };

class Trail {
public:
    static constexpr int kCapacity = 128;

    void Clear() { count_ = 0; }
    int Size() const { return count_; }
    // Appends `pos` once the player is at least `spacing` away from the last point.
    void Record(const Vec3& pos, float spacing);
    // The point `distance` behind `from` (the player's live position),
    // measured along `from` -> newest -> ... -> oldest recorded point.
    // False when that path is shorter than `distance`.
    bool PointBehind(const Vec3& from, float distance, Vec3& out) const;
    float Length() const;

private:
    const Vec3& At(int age) const;  // 0 = newest
    Vec3 points_[kCapacity] = {};
    int head_ = 0;
    int count_ = 0;
};

enum HideReason : uint32_t {
    kHideNone = 0,
    kHideNoLead = 1u << 0,
    kHideBattle = 1u << 1,
    kHideCutscene = 1u << 2,
    kHideMenu = 1u << 3,
    kHideRiding = 1u << 4,
    kHideInterior = 1u << 5,
    kHideTransition = 1u << 6,
    kHideUnknownState = 1u << 7,
    kHideDisabled = 1u << 8,
};

// One frame of field state as read through the engine binding. Any field the
// binding cannot read must be reported through `valid = false` (which hides
// the follower) rather than guessed.
struct FieldState {
    bool valid;
    bool in_battle;
    bool in_cutscene;
    bool in_menu;
    bool riding;
    bool cramped_interior;
    bool transition;
    uint32_t zone;
    Vec3 player;
};

enum class Action : uint8_t { None, Spawn, Despawn, Respawn, Move };

struct FrameOutput {
    Action action;
    uint32_t hide_reasons;
    LeadModel model;
    Vec3 position;
    float yaw;  // radians, atan2(dx, dz): 0 faces +Z (engine convention unverified)
    Gait gait;
};

struct FollowerConfig {
    // Field units are unverified; these are starting points to tune once the
    // player-actor hook is known. See README.md.
    float follow_distance = 1.5f;
    float record_spacing = 0.1f;
    float idle_speed = 0.005f;      // per-frame movement below this = idle
    float run_speed = 0.12f;        // per-frame movement at or above this = run
    float teleport_distance = 8.0f;  // player jump that resets the trail (warp, Fly)
    uint32_t respawn_delay_frames = 30;
};

class FollowerController {
public:
    explicit FollowerController(const FollowerConfig& config = FollowerConfig()) : config_(config) {}

    void SetEnabled(bool enabled) { enabled_ = enabled; }
    bool Visible() const { return visible_; }
    const Trail& trail() const { return trail_; }

    // `lead` is nullptr when no party member can follow.
    FrameOutput Update(const FieldState& state, const LeadModel* lead);

    static uint32_t HideReasons(const FieldState& state, const LeadModel* lead, bool enabled);

private:
    FrameOutput Hide(uint32_t reasons);

    FollowerConfig config_;
    Trail trail_;
    bool enabled_ = true;
    bool visible_ = false;
    bool has_zone_ = false;
    bool has_player_ = false;
    uint32_t zone_ = 0;
    uint32_t settle_ = 0;
    Vec3 last_player_ = {0, 0, 0};
    Vec3 position_ = {0, 0, 0};
    float yaw_ = 0;
    LeadModel model_ = {0, 0, false};
};

}  // namespace usum_follower
