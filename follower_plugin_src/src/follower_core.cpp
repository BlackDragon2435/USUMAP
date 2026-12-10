// follower_core.cpp - see follower_core.hpp.
#include "follower_core.hpp"

#include <cmath>
#include <cstring>

namespace usum_follower {

// ---------------------------------------------------------------------------
// MemoryView helpers (little-endian, like the 3DS)
// ---------------------------------------------------------------------------
bool MemoryView::Read32(uint32_t va, uint32_t& out) const {
    uint8_t b[4];
    if (!Read(va, b, 4)) return false;
    out = uint32_t(b[0]) | uint32_t(b[1]) << 8 | uint32_t(b[2]) << 16 | uint32_t(b[3]) << 24;
    return true;
}

bool MemoryView::Read16(uint32_t va, uint16_t& out) const {
    uint8_t b[2];
    if (!Read(va, b, 2)) return false;
    out = uint16_t(b[0] | b[1] << 8);
    return true;
}

bool MemoryView::Read8(uint32_t va, uint8_t& out) const { return Read(va, &out, 1); }

namespace {
uint16_t Get16(const uint8_t* p) { return uint16_t(p[0] | p[1] << 8); }
uint32_t Get32(const uint8_t* p) {
    return uint32_t(p[0]) | uint32_t(p[1]) << 8 | uint32_t(p[2]) << 16 | uint32_t(p[3]) << 24;
}
void Put16(uint8_t* p, uint16_t v) {
    p[0] = uint8_t(v);
    p[1] = uint8_t(v >> 8);
}
}  // namespace

// ---------------------------------------------------------------------------
// PK7 (PKHeX PokeCrypto: LCG XOR, then 4 x 0x38 blocks shuffled by
// ((EC >> 13) & 31) % 24; the party tail uses a fresh stream seeded with EC)
// ---------------------------------------------------------------------------
namespace pk7 {
namespace {
constexpr uint8_t kBlockPosition[24 * 4] = {
    0, 1, 2, 3, 0, 1, 3, 2, 0, 2, 1, 3, 0, 3, 1, 2, 0, 2, 3, 1, 0, 3, 2, 1,
    1, 0, 2, 3, 1, 0, 3, 2, 2, 0, 1, 3, 3, 0, 1, 2, 2, 0, 3, 1, 3, 0, 2, 1,
    1, 2, 0, 3, 1, 3, 0, 2, 2, 1, 0, 3, 3, 1, 0, 2, 2, 3, 0, 1, 3, 2, 0, 1,
    1, 2, 3, 0, 1, 3, 2, 0, 2, 1, 3, 0, 3, 1, 2, 0, 2, 3, 1, 0, 3, 2, 1, 0,
};

uint32_t ShuffleValue(uint32_t ec) { return ((ec >> 13) & 31) % 24; }
}  // namespace

void Crypt(uint8_t* data, uint32_t begin, uint32_t end, uint32_t seed) {
    for (uint32_t i = begin; i + 1 < end; i += 2) {
        seed = seed * 0x41C64E6Du + 0x6073u;
        Put16(data + i, uint16_t(Get16(data + i) ^ (seed >> 16)));
    }
}

void DecryptParty(const uint8_t* encrypted, uint8_t* out) {
    uint8_t work[kPartySize];
    std::memcpy(work, encrypted, kPartySize);
    const uint32_t ec = Get32(work);
    Crypt(work, 8, kStoredSize, ec);
    Crypt(work, kStoredSize, kPartySize, ec);
    std::memcpy(out, work, kPartySize);
    const uint8_t* order = kBlockPosition + ShuffleValue(ec) * 4;
    for (uint32_t block = 0; block < 4; ++block)
        std::memcpy(out + 8 + block * kBlockSize, work + 8 + order[block] * kBlockSize, kBlockSize);
}

void EncryptParty(const uint8_t* decrypted, uint8_t* out) {
    uint8_t work[kPartySize];
    std::memcpy(work, decrypted, kPartySize);
    const uint32_t ec = Get32(work);
    const uint8_t* order = kBlockPosition + ShuffleValue(ec) * 4;
    for (uint32_t block = 0; block < 4; ++block)
        std::memcpy(work + 8 + order[block] * kBlockSize, decrypted + 8 + block * kBlockSize, kBlockSize);
    Crypt(work, 8, kStoredSize, ec);
    Crypt(work, kStoredSize, kPartySize, ec);
    std::memcpy(out, work, kPartySize);
}

uint16_t Checksum(const uint8_t* decrypted) {
    uint16_t sum = 0;
    for (uint32_t i = 8; i < kStoredSize; i += 2) sum = uint16_t(sum + Get16(decrypted + i));
    return sum;
}

bool ChecksumValid(const uint8_t* decrypted) { return Checksum(decrypted) == Get16(decrypted + 6); }
}  // namespace pk7

PartyMon ParsePartyMon(const uint8_t* d) {
    PartyMon mon = {};
    const uint16_t species = Get16(d + 0x08);
    if (species == 0 || species > pk7::kSpeciesMax || !pk7::ChecksumValid(d)) return mon;
    const uint32_t tid = Get16(d + 0x0C);
    const uint32_t sid = Get16(d + 0x0E);
    const uint32_t pid = Get32(d + 0x18);
    mon.present = true;
    mon.species = species;
    mon.form = uint8_t(d[0x1D] >> 3);
    mon.shiny = (tid ^ sid ^ (pid & 0xFFFF) ^ (pid >> 16)) < 16;
    mon.egg = (Get32(d + 0x74) >> 30) & 1;
    mon.level = d[0xEC];
    mon.hp = Get16(d + 0xF0);
    mon.max_hp = Get16(d + 0xF2);
    return mon;
}

int SelectLead(const PartyMon* party, int count) {
    for (int i = 0; i < count && i < int(save::kPartySlots); ++i)
        if (party[i].present && !party[i].egg && party[i].hp > 0) return i;
    return -1;
}

// ---------------------------------------------------------------------------
// Save discovery
// ---------------------------------------------------------------------------
bool ValidateSave(const MemoryView& memory, uint32_t base) {
    uint32_t magic = 0, money = 0;
    uint8_t game = 0, party_count = 0;
    if (!memory.Read32(base + save::kZukan, magic) || magic != save::kZukanMagic) return false;
    if (!memory.Read8(base + save::kMyStatus + save::kMyStatusGame, game)) return false;
    if (game != save::kGameByteUltraSun && game != save::kGameByteUltraMoon) return false;
    if (!memory.Read32(base + save::kMisc + save::kMiscMoney, money) || money > save::kMoneyMax) return false;
    if (!memory.Read8(base + save::kPartyCount, party_count) || party_count > save::kPartySlots) return false;
    return true;
}

void SaveLocator::Reset() { *this = SaveLocator(); }

bool SaveLocator::Step(const MemoryView& memory, uint32_t begin, uint32_t end, uint32_t budget) {
    constexpr uint32_t kChunk = 0x1000;
    if (found_) return true;
    if (!started_) {
        cursor_ = begin & ~3u;
        started_ = true;
    }
    static uint8_t chunk[kChunk];
    uint32_t scanned = 0;
    while (cursor_ < end && scanned < budget) {
        const uint32_t size = (end - cursor_ < kChunk) ? end - cursor_ : kChunk;
        if (memory.Read(cursor_, chunk, size)) {
            for (uint32_t i = 0; i + 4 <= size; i += 4) {
                if (Get32(chunk + i) != save::kZukanMagic) continue;
                const uint32_t va = cursor_ + i;
                if (va < save::kZukan) continue;
                if (ValidateSave(memory, va - save::kZukan)) {
                    base_ = va - save::kZukan;
                    found_ = true;
                    return true;
                }
            }
        }
        cursor_ += size;
        scanned += size;
    }
    if (cursor_ >= end) exhausted_ = true;
    return false;
}

int ReadParty(const MemoryView& memory, uint32_t save_base, PartyMon* out) {
    uint8_t count = 0;
    if (!memory.Read8(save_base + save::kPartyCount, count) || count > save::kPartySlots) return -1;
    uint8_t encrypted[pk7::kPartySize];
    uint8_t decrypted[pk7::kPartySize];
    for (uint32_t slot = 0; slot < save::kPartySlots; ++slot) {
        out[slot] = PartyMon{};
        if (slot >= count) continue;
        if (!memory.Read(save_base + save::kParty + slot * save::kPartyRecord, encrypted, pk7::kPartySize))
            return -1;
        pk7::DecryptParty(encrypted, decrypted);
        out[slot] = ParsePartyMon(decrypted);
    }
    return count;
}

// ---------------------------------------------------------------------------
// Revision detection
// ---------------------------------------------------------------------------
bool GameFromTitle(uint64_t title_id, Game& out) {
    if (title_id == kTitleUltraSun) {
        out = Game::UltraSun;
        return true;
    }
    if (title_id == kTitleUltraMoon) {
        out = Game::UltraMoon;
        return true;
    }
    return false;
}

const RevisionBinding* DetectBinding(const MemoryView& memory, Game game) {
    const RevisionBinding* match = nullptr;
    int matches = 0;
    for (uint32_t i = 0; i < kBindingCount; ++i) {
        const RevisionBinding& row = kBindings[i];
        if (row.game != game) continue;
        uint32_t outline = 0, text[2] = {0, 0};
        if (!memory.Read32(kProcessImageVa + row.fingerprint.remove_outlines, outline)) continue;
        if (outline != kRemoveOutlinesOriginal && outline != kRemoveOutlinesPatched) continue;
        bool ok = true;
        for (int k = 0; k < 2 && ok; ++k) {
            ok = memory.Read32(kProcessImageVa + row.fingerprint.instant_text[k], text[k]) &&
                 (text[k] == kInstantTextOriginal[k] || text[k] == kInstantTextPatched[k]);
        }
        if (!ok) continue;
        match = &row;
        ++matches;
    }
    return matches == 1 ? match : nullptr;
}

Tri InBattle(const MemoryView& memory, const BattleProbe& probe) {
    uint32_t status = 0;
    uint8_t sub = 0;
    if (!memory.Read32(probe.status_va, status) || !memory.Read8(probe.status_va + probe.substatus_offset, sub))
        return Tri::Unknown;
    return (status == probe.status_value && sub == probe.substatus_value) ? Tri::Yes : Tri::No;
}

// ---------------------------------------------------------------------------
// Trail
// ---------------------------------------------------------------------------
float Distance(const Vec3& a, const Vec3& b) {
    const float dx = a.x - b.x, dy = a.y - b.y, dz = a.z - b.z;
    return std::sqrt(dx * dx + dy * dy + dz * dz);
}

const Vec3& Trail::At(int age) const { return points_[(head_ - age + kCapacity) % kCapacity]; }

void Trail::Record(const Vec3& pos, float spacing) {
    if (count_ > 0 && Distance(At(0), pos) < spacing) return;
    head_ = (head_ + 1) % kCapacity;
    points_[head_] = pos;
    if (count_ < kCapacity) ++count_;
}

float Trail::Length() const {
    float total = 0;
    for (int i = 0; i + 1 < count_; ++i) total += Distance(At(i), At(i + 1));
    return total;
}

bool Trail::PointBehind(const Vec3& from, float distance, Vec3& out) const {
    if (count_ == 0) return false;
    float remaining = distance;
    for (int i = -1; i + 1 < count_; ++i) {
        const Vec3& a = i < 0 ? from : At(i);
        const Vec3& b = At(i + 1);
        const float segment = Distance(a, b);
        if (segment > 0 && segment >= remaining) {
            const float t = remaining / segment;
            out = {a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t, a.z + (b.z - a.z) * t};
            return true;
        }
        remaining -= segment;
    }
    return false;
}

// ---------------------------------------------------------------------------
// Controller
// ---------------------------------------------------------------------------
uint32_t FollowerController::HideReasons(const FieldState& state, const LeadModel* lead, bool enabled) {
    uint32_t reasons = kHideNone;
    if (!enabled) reasons |= kHideDisabled;
    if (!state.valid) return reasons | kHideUnknownState;
    if (lead == nullptr) reasons |= kHideNoLead;
    if (state.in_battle) reasons |= kHideBattle;
    if (state.in_cutscene) reasons |= kHideCutscene;
    if (state.in_menu) reasons |= kHideMenu;
    if (state.riding) reasons |= kHideRiding;
    if (state.cramped_interior) reasons |= kHideInterior;
    if (state.transition) reasons |= kHideTransition;
    return reasons;
}

FrameOutput FollowerController::Hide(uint32_t reasons) {
    settle_ = 0;
    FrameOutput out = {Action::None, reasons, model_, position_, yaw_, Gait::Idle};
    if (visible_) {
        visible_ = false;
        out.action = Action::Despawn;
    }
    return out;
}

FrameOutput FollowerController::Update(const FieldState& state, const LeadModel* lead) {
    uint32_t reasons = HideReasons(state, lead, enabled_);
    if (state.valid) {
        const bool zone_changed = has_zone_ && state.zone != zone_;
        const bool teleported = has_player_ && Distance(state.player, last_player_) > config_.teleport_distance;
        if (zone_changed || teleported || state.transition) {
            trail_.Clear();
            reasons |= kHideTransition;
        }
        zone_ = state.zone;
        has_zone_ = true;
        last_player_ = state.player;
        has_player_ = true;
        if (!state.transition) trail_.Record(state.player, config_.record_spacing);
    }
    if (reasons != kHideNone) return Hide(reasons);

    FrameOutput out = {Action::None, kHideNone, *lead, position_, yaw_, Gait::Idle};
    Vec3 target;
    if (!visible_) {
        // Appear only after the map has been stable for a moment and the
        // player has walked far enough to leave room behind them.
        if (++settle_ < config_.respawn_delay_frames ||
            !trail_.PointBehind(state.player, config_.follow_distance, target))
            return out;
        visible_ = true;
        model_ = *lead;
        position_ = target;
        yaw_ = std::atan2(state.player.x - target.x, state.player.z - target.z);
        out = {Action::Spawn, kHideNone, model_, position_, yaw_, Gait::Idle};
        return out;
    }
    if (*lead != model_) {
        model_ = *lead;
        out = {Action::Respawn, kHideNone, model_, position_, yaw_, Gait::Idle};
        return out;
    }
    if (!trail_.PointBehind(state.player, config_.follow_distance, target)) target = position_;
    const float step = Distance(position_, target);
    Gait gait = Gait::Idle;
    if (step >= config_.idle_speed) {
        gait = step >= config_.run_speed ? Gait::Run : Gait::Walk;
        yaw_ = std::atan2(target.x - position_.x, target.z - position_.z);
    } else if (Distance(position_, state.player) > config_.idle_speed) {
        yaw_ = std::atan2(state.player.x - position_.x, state.player.z - position_.z);
    }
    position_ = target;
    out = {Action::Move, kHideNone, model_, position_, yaw_, gait};
    return out;
}

}  // namespace usum_follower
