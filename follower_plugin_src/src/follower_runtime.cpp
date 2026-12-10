#include "follower_runtime.hpp"

namespace usum_follower {

const char* PhaseName(Phase phase) {
    switch (phase) {
        case Phase::NotStarted: return "not started";
        case Phase::UnsupportedTitle: return "unsupported title";
        case Phase::UnknownRevision: return "unknown game revision";
        case Phase::SearchingSave: return "searching for save data";
        case Phase::Running: return "running";
    }
    return "?";
}

Runtime::Runtime(const MemoryView& memory, FieldBackend* backend, const RuntimeConfig& config)
    : memory_(memory), backend_(backend), config_(config), controller_(config.follower), status_() {
    status_.phase = Phase::NotStarted;
    status_.party_count = -1;
    status_.lead_slot = -1;
    status_.battle = Tri::Unknown;
    status_.backend_present = backend != nullptr;
}

void Runtime::Start(uint64_t title_id) {
    Game game;
    if (!GameFromTitle(title_id, game)) {
        status_.phase = Phase::UnsupportedTitle;
        return;
    }
    status_.binding = DetectBinding(memory_, game);
    if (!status_.binding) {
        status_.phase = Phase::UnknownRevision;
        return;
    }
    status_.phase = Phase::SearchingSave;
    locator_.Reset();
    searching_hint_ = true;
}

void Runtime::AttachBackend(FieldBackend* backend) {
    backend_ = backend;
    status_.backend_present = backend != nullptr;
    status_.backend_failed = false;
}

void Runtime::SetFollowerEnabled(bool enabled) {
    enabled_ = enabled;
    controller_.SetEnabled(enabled);
}

void Runtime::Frame() {
    ++status_.frames;
    if (status_.phase == Phase::SearchingSave) StepSaveSearch();
    if (status_.phase == Phase::Running) PollParty();
    if (status_.phase == Phase::SearchingSave || status_.phase == Phase::Running) {
        status_.battle = InBattle(memory_, status_.binding->battle);
        DriveFollower();
    }
}

void Runtime::StepSaveSearch() {
    if (cooldown_ > 0) {
        --cooldown_;
        return;
    }
    // The hint window (cheap, usually right) first, then the whole linear heap.
    const uint32_t begin = searching_hint_ ? save::kVaHint - save::kHintWindow : kLinearHeapVa;
    const uint32_t end = searching_hint_ ? save::kVaHint + save::kHintWindow : kLinearHeapVa + kLinearHeapScanSize;
    if (locator_.Step(memory_, begin, end, config_.scan_budget_per_frame)) {
        status_.save_base = locator_.base();
        status_.phase = Phase::Running;
        party_timer_ = 0;
        return;
    }
    if (!locator_.Exhausted()) return;
    locator_.Reset();
    if (searching_hint_) {
        searching_hint_ = false;
    } else {
        // Nothing yet (title screen, save not loaded): wait, then retry.
        searching_hint_ = true;
        ++status_.save_scans;
        cooldown_ = config_.rescan_cooldown_frames;
    }
}

void Runtime::PollParty() {
    if (party_timer_ > 0) {
        --party_timer_;
        return;
    }
    party_timer_ = config_.party_poll_frames;
    if (!ValidateSave(memory_, status_.save_base)) {
        // Save buffer moved or was freed (soft reset, returning to title).
        status_.phase = Phase::SearchingSave;
        status_.save_base = 0;
        status_.party_count = -1;
        status_.lead_slot = -1;
        has_lead_ = false;
        locator_.Reset();
        searching_hint_ = true;
        return;
    }
    PartyMon party[save::kPartySlots];
    status_.party_count = ReadParty(memory_, status_.save_base, party);
    status_.lead_slot = status_.party_count > 0 ? SelectLead(party, status_.party_count) : -1;
    has_lead_ = status_.lead_slot >= 0;
    status_.lead = has_lead_ ? party[status_.lead_slot] : PartyMon{};
    if (has_lead_) lead_model_ = LeadModel{status_.lead.species, status_.lead.form, status_.lead.shiny};
}

void Runtime::DriveFollower() {
    if (!backend_ || status_.backend_failed) {
        status_.follower_visible = false;
        return;
    }
    FieldState state = {};
    if (!backend_->ReadFieldState(state)) state.valid = false;
    if (status_.battle == Tri::Yes) state.in_battle = true;
    const LeadModel* lead = (status_.phase == Phase::Running && has_lead_) ? &lead_model_ : nullptr;
    const FrameOutput out = controller_.Update(state, lead);
    status_.hide_reasons = out.hide_reasons;
    if (out.action != Action::None && !backend_->Apply(out)) {
        status_.backend_failed = true;
        if (out.action != Action::Despawn) {
            // Best effort: never leave a half-driven model behind.
            FrameOutput despawn = out;
            despawn.action = Action::Despawn;
            backend_->Apply(despawn);
        }
        controller_.SetEnabled(false);
    }
    status_.follower_visible = controller_.Visible() && !status_.backend_failed;
}

}  // namespace usum_follower
