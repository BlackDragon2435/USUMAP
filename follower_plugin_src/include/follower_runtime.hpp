// follower_runtime.hpp - per-frame orchestration, independent of CTRPF.
//
// main.cpp only supplies a MemoryView over the game process and (once the
// engine hooks are reverse engineered) a FieldBackend; everything else - title
// and revision detection, the incremental save scan, party polling, lead
// selection and the follower state machine - lives here and is host tested.
#pragma once

#include <cstdint>

#include "follower_core.hpp"

namespace usum_follower {

// Talks to the game's field engine. Implementations exist only for revisions
// whose EngineHooks are Resolved(); see CreateFieldBackend in main.cpp.
class FieldBackend {
public:
    virtual ~FieldBackend() = default;
    // Fills the current field state. Return false (or set valid=false) when
    // any part is unreadable - the follower is then hidden, never guessed.
    virtual bool ReadFieldState(FieldState& out) = 0;
    // Executes a controller decision (spawn/despawn/respawn/move).
    // Returning false disables the follower for the rest of the session.
    virtual bool Apply(const FrameOutput& frame) = 0;
};

enum class Phase : uint8_t {
    NotStarted,
    UnsupportedTitle,  // not Ultra Sun / Ultra Moon
    UnknownRevision,   // executable fingerprint matched no single revision
    SearchingSave,     // waiting for / scanning for the save buffer
    Running,
};

struct RuntimeStatus {
    Phase phase;
    const RevisionBinding* binding;
    uint32_t save_base;
    uint32_t save_scans;      // completed full scans that found nothing
    int party_count;          // -1 = unreadable
    int lead_slot;            // -1 = nobody can follow
    PartyMon lead;
    Tri battle;
    bool backend_present;     // false = diagnostics-only build/revision
    bool backend_failed;      // backend reported an error and was switched off
    bool follower_visible;
    uint32_t hide_reasons;
    uint32_t frames;
};

struct RuntimeConfig {
    FollowerConfig follower;
    uint32_t scan_budget_per_frame = 0x40000;  // bytes of heap scanned per frame
    uint32_t party_poll_frames = 30;           // party re-read interval
    uint32_t rescan_cooldown_frames = 300;     // wait after a full scan found nothing
};

class Runtime {
public:
    Runtime(const MemoryView& memory, FieldBackend* backend, const RuntimeConfig& config = RuntimeConfig());

    // Detects game and revision. Call once after the process has started.
    void Start(uint64_t title_id);
    // Installs the field backend chosen for status().binding (nullable).
    void AttachBackend(FieldBackend* backend);
    // Call once per game frame.
    void Frame();
    void SetFollowerEnabled(bool enabled);
    bool FollowerEnabled() const { return enabled_; }

    const RuntimeStatus& status() const { return status_; }

private:
    void StepSaveSearch();
    void PollParty();
    void DriveFollower();

    const MemoryView& memory_;
    FieldBackend* backend_;
    RuntimeConfig config_;
    FollowerController controller_;
    SaveLocator locator_;
    RuntimeStatus status_;
    bool enabled_ = true;
    bool searching_hint_ = true;
    uint32_t cooldown_ = 0;
    uint32_t party_timer_ = 0;
    bool has_lead_ = false;
    LeadModel lead_model_ = {0, 0, false};
};

const char* PhaseName(Phase phase);

}  // namespace usum_follower
