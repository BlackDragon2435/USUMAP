// Host unit tests for follower_core (no 3DS toolchain needed).
//
//   tests/run_host_tests.ps1   or   make -C tests
//
// `test_core --pk7 <file> <species> <form> <shiny 0|1>` additionally checks a
// decrypted .pk7 (stored or party size) against known values - used to
// cross-check the field layout with PKHeX's own test fixtures.
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <vector>

#include "follower_core.hpp"
#include "follower_runtime.hpp"

using namespace usum_follower;

static int g_failures = 0;
static int g_checks = 0;

#define CHECK(cond)                                                          \
    do {                                                                     \
        ++g_checks;                                                          \
        if (!(cond)) {                                                       \
            ++g_failures;                                                    \
            std::printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);      \
        }                                                                    \
    } while (0)

// Sparse fake address space.
class FakeMemory : public MemoryView {
public:
    void Map(uint32_t va, uint32_t size) { regions_[va] = std::vector<uint8_t>(size, 0); }
    uint8_t* At(uint32_t va) {
        for (auto& r : regions_)
            if (va >= r.first && va < r.first + r.second.size()) return r.second.data() + (va - r.first);
        return nullptr;
    }
    void Put32(uint32_t va, uint32_t v) {
        uint8_t* p = At(va);
        for (int i = 0; i < 4; ++i) p[i] = uint8_t(v >> (8 * i));
    }
    bool Read(uint32_t va, void* dst, uint32_t size) const override {
        for (auto& r : regions_) {
            if (va >= r.first && uint64_t(va) + size <= r.first + r.second.size()) {
                std::memcpy(dst, r.second.data() + (va - r.first), size);
                return true;
            }
        }
        return false;
    }

private:
    std::map<uint32_t, std::vector<uint8_t>> regions_;
};

static void Put16(uint8_t* p, uint16_t v) {
    p[0] = uint8_t(v);
    p[1] = uint8_t(v >> 8);
}
static void Put32(uint8_t* p, uint32_t v) {
    for (int i = 0; i < 4; ++i) p[i] = uint8_t(v >> (8 * i));
}

// Decrypted party record with a valid checksum.
static void MakeMon(uint8_t* d, uint32_t ec, uint16_t species, uint8_t form, bool shiny, bool egg, uint16_t hp) {
    std::memset(d, 0, pk7::kPartySize);
    Put32(d, ec);
    Put16(d + 0x08, species);
    Put16(d + 0x0C, 12345);  // TID
    Put16(d + 0x0E, 54321);  // SID
    // PID halves chosen so TID^SID^hi^lo is 0 (shiny) or large (not shiny).
    const uint16_t lo = 0x1111;
    const uint16_t hi = uint16_t(shiny ? (12345 ^ 54321 ^ lo) : (12345 ^ 54321 ^ lo ^ 0x8000));
    Put32(d + 0x18, uint32_t(hi) << 16 | lo);
    d[0x1D] = uint8_t(form << 3);
    Put32(d + 0x74, egg ? (1u << 30) : 0);
    for (uint32_t i = 0x40; i < pk7::kStoredSize; ++i) d[i] = uint8_t(i * 7 + species);
    if (egg) d[0x77] |= 0x40; else d[0x77] &= ~0x40;
    d[0xEC] = 50;
    Put16(d + 0xF0, hp);
    Put16(d + 0xF2, 200);
    Put16(d + 6, pk7::Checksum(d));
}

static void TestCryptIsSymmetric() {
    uint8_t data[pk7::kPartySize];
    for (uint32_t i = 0; i < sizeof data; ++i) data[i] = uint8_t(i);
    uint8_t copy[sizeof data];
    std::memcpy(copy, data, sizeof data);
    pk7::Crypt(data, 8, pk7::kStoredSize, 0xDEADBEEF);
    CHECK(std::memcmp(data, copy, sizeof data) != 0);
    pk7::Crypt(data, 8, pk7::kStoredSize, 0xDEADBEEF);
    CHECK(std::memcmp(data, copy, sizeof data) == 0);
}

static void TestRoundTripEveryShuffle() {
    for (uint32_t sv = 0; sv < 32; ++sv) {
        uint8_t mon[pk7::kPartySize], enc[pk7::kPartySize], dec[pk7::kPartySize];
        MakeMon(mon, (sv << 13) | 0x1234, 25, 0, false, false, 77);
        pk7::EncryptParty(mon, enc);
        pk7::DecryptParty(enc, dec);
        CHECK(std::memcmp(mon, dec, sizeof mon) == 0);
    }
}

// Shuffle value 23 is PKHeX row {3,2,1,0}: the encrypted blocks are D,C,B,A.
static void TestShuffleKnownAnswer() {
    const uint32_t ec = 23u << 13;
    uint8_t plain[pk7::kPartySize] = {};
    Put32(plain, ec);
    for (uint32_t block = 0; block < 4; ++block)
        std::memset(plain + 8 + (3 - block) * pk7::kBlockSize, int('A' + block), pk7::kBlockSize);
    pk7::Crypt(plain, 8, pk7::kStoredSize, ec);
    uint8_t dec[pk7::kPartySize];
    pk7::DecryptParty(plain, dec);
    for (uint32_t block = 0; block < 4; ++block) CHECK(dec[8 + block * pk7::kBlockSize] == 'A' + block);
}

static void TestParseAndLead() {
    uint8_t d[pk7::kPartySize];
    MakeMon(d, 0x01020304, 778, 1, true, false, 0);
    PartyMon fainted = ParsePartyMon(d);
    CHECK(fainted.present && fainted.species == 778 && fainted.form == 1 && fainted.shiny && fainted.hp == 0);

    MakeMon(d, 0x0A0B0C0D, 133, 0, false, true, 20);
    PartyMon egg = ParsePartyMon(d);
    CHECK(egg.present && egg.egg && !egg.shiny);

    MakeMon(d, 0x11111111, 745, 2, false, false, 90);
    PartyMon lycanroc = ParsePartyMon(d);
    CHECK(lycanroc.present && lycanroc.form == 2 && lycanroc.level == 50 && lycanroc.max_hp == 200);

    d[0x40] ^= 1;  // corrupt -> checksum fails
    CHECK(!ParsePartyMon(d).present);

    PartyMon party[6] = {fainted, egg, lycanroc};
    CHECK(SelectLead(party, 3) == 2);
    CHECK(SelectLead(party, 2) == -1);
    party[0].hp = 5;  // revived
    CHECK(SelectLead(party, 3) == 0);
}

static void BuildSave(FakeMemory& mem, uint32_t base, uint8_t count) {
    mem.Put32(base + save::kZukan, save::kZukanMagic);
    mem.At(base + save::kMyStatus + save::kMyStatusGame)[0] = save::kGameByteUltraMoon;
    mem.Put32(base + save::kMisc + save::kMiscMoney, 3000);
    mem.At(base + save::kPartyCount)[0] = count;
    const uint16_t species[3] = {722, 25, 1};
    const uint16_t hp[3] = {0, 30, 40};
    for (uint8_t slot = 0; slot < count; ++slot) {
        uint8_t d[pk7::kPartySize], e[pk7::kPartySize];
        MakeMon(d, 0xC0FFEE00u + slot * 0x2000u, species[slot], 0, false, false, hp[slot]);
        pk7::EncryptParty(d, e);
        std::memcpy(mem.At(base + save::kParty + slot * save::kPartyRecord), e, sizeof e);
    }
}

static void TestSaveLocatorAndParty() {
    FakeMemory mem;
    const uint32_t heap = kLinearHeapVa;
    mem.Map(heap, 0x40000);
    // A decoy magic that fails validation (money over the cap).
    mem.Put32(heap + 0x3000 + save::kZukan, save::kZukanMagic);
    mem.Put32(heap + 0x3000 + save::kMisc + save::kMiscMoney, 99999999);
    const uint32_t base = heap + 0x20000;
    BuildSave(mem, base, 3);

    SaveLocator locator;
    int steps = 0;
    while (!locator.Step(mem, heap, heap + 0x40000, 0x4000) && !locator.Exhausted()) ++steps;
    CHECK(locator.Found() && locator.base() == base);
    CHECK(steps > 1);  // incremental, not one big scan

    PartyMon party[6];
    CHECK(ReadParty(mem, base, party) == 3);
    CHECK(party[0].species == 722 && party[1].species == 25);
    CHECK(SelectLead(party, 3) == 1);

    SaveLocator missing;
    FakeMemory empty;
    empty.Map(heap, 0x8000);
    while (!missing.Step(empty, heap, heap + 0x10000, 0x4000) && !missing.Exhausted()) {
    }
    CHECK(!missing.Found() && missing.Exhausted());  // unmapped tail is skipped, not fatal
}

static void TestDetectBinding() {
    FakeMemory mem;
    mem.Map(kProcessImageVa, 0x400000);
    // Ultra Moon 1.2 sites, with the instant-text QoL patch applied.
    mem.Put32(kProcessImageVa + 0x32FBA8, kRemoveOutlinesOriginal);
    mem.Put32(kProcessImageVa + 0x2D1B5C, kInstantTextPatched[0]);
    mem.Put32(kProcessImageVa + 0x2D12B8, kInstantTextPatched[1]);
    const RevisionBinding* um = DetectBinding(mem, Game::UltraMoon);
    CHECK(um != nullptr && std::strcmp(um->version, "1.2") == 0);
    CHECK(DetectBinding(mem, Game::UltraSun) == nullptr);  // US 1.2 sites differ by 4 bytes
    CHECK(!um->hooks.Resolved());                          // nothing reverse engineered yet

    Game game;
    CHECK(GameFromTitle(kTitleUltraSun, game) && game == Game::UltraSun);
    CHECK(!GameFromTitle(0x0004000000164800ULL, game));  // Sun is not supported
}

static void TestBattleProbe() {
    FakeMemory mem;
    CHECK(InBattle(mem, kBattleProbeAlolanV12) == Tri::Unknown);
    mem.Map(0x30000000, 0x1000);
    CHECK(InBattle(mem, kBattleProbeAlolanV12) == Tri::No);
    mem.Put32(0x30000158, 0x00040001);
    mem.At(0x30000158 + 0x28)[0] = 3;
    CHECK(InBattle(mem, kBattleProbeAlolanV12) == Tri::Yes);
}

static void TestTrail() {
    Trail trail;
    for (int i = 0; i <= 30; ++i) trail.Record({0, 0, i * 0.1f}, 0.05f);
    Vec3 p;
    CHECK(trail.PointBehind({0, 0, 3.0f}, 1.0f, p) && std::fabs(p.z - 2.0f) < 1e-4f);
    // Measured from the live player position, which may be ahead of the newest point.
    CHECK(trail.PointBehind({0, 0, 3.04f}, 1.0f, p) && std::fabs(p.z - 2.04f) < 1e-4f);
    CHECK(!trail.PointBehind({0, 0, 3.0f}, 10.0f, p));
    trail.Record({0, 0, 3.01f}, 0.05f);  // too close, ignored
    CHECK(trail.Size() == 31);
    // Corner: path goes +Z then +X; 1.5 behind lands on the first leg.
    Trail corner;
    for (int i = 0; i <= 10; ++i) corner.Record({0, 0, i * 0.1f}, 0.05f);
    for (int i = 1; i <= 10; ++i) corner.Record({i * 0.1f, 0, 1.0f}, 0.05f);
    CHECK(corner.PointBehind({1.0f, 0, 1.0f}, 1.5f, p) && std::fabs(p.x) < 1e-4f && std::fabs(p.z - 0.5f) < 1e-4f);
}

static FieldState Overworld(float z, uint32_t zone = 1) {
    FieldState s = {};
    s.valid = true;
    s.zone = zone;
    s.player = {0, 0, z};
    return s;
}

static void TestControllerLifecycle() {
    FollowerConfig config;
    config.respawn_delay_frames = 3;
    FollowerController ctl(config);
    LeadModel pikachu = {25, 0, false};

    // Standing still: no spawn until the player has walked follow_distance.
    FrameOutput out = {};
    for (int i = 0; i < 5; ++i) out = ctl.Update(Overworld(0), &pikachu);
    CHECK(out.action == Action::None && !ctl.Visible());

    float z = 0;
    int frame = 0;
    while (!ctl.Visible() && frame < 100) {
        z += 0.05f;
        out = ctl.Update(Overworld(z), &pikachu);
        ++frame;
    }
    CHECK(out.action == Action::Spawn && out.model == pikachu);
    CHECK(std::fabs(out.position.z - (z - config.follow_distance)) < 0.11f);

    z += 0.05f;
    out = ctl.Update(Overworld(z), &pikachu);
    CHECK(out.action == Action::Move && out.gait == Gait::Walk);
    CHECK(std::fabs(out.yaw) < 1e-3f);  // walking toward +Z

    z += 0.2f;
    out = ctl.Update(Overworld(z), &pikachu);
    CHECK(out.action == Action::Move && out.gait == Gait::Run);

    out = ctl.Update(Overworld(z), &pikachu);
    CHECK(out.gait == Gait::Idle);

    // Evolution / reorder -> respawn with the new model.
    LeadModel raichu = {26, 1, false};
    out = ctl.Update(Overworld(z), &raichu);
    CHECK(out.action == Action::Respawn && out.model == raichu);

    // Battle hides it, and it only comes back after the settle delay.
    FieldState battle = Overworld(z);
    battle.in_battle = true;
    out = ctl.Update(battle, &raichu);
    CHECK(out.action == Action::Despawn && (out.hide_reasons & kHideBattle));
    out = ctl.Update(battle, &raichu);
    CHECK(out.action == Action::None);
    out = ctl.Update(Overworld(z), &raichu);
    CHECK(out.action == Action::None && !ctl.Visible());
    for (int i = 0; i < 3 && !ctl.Visible(); ++i) out = ctl.Update(Overworld(z), &raichu);
    CHECK(out.action == Action::Spawn);

    // Lead fainted with nobody else able to follow.
    out = ctl.Update(Overworld(z), nullptr);
    CHECK(out.action == Action::Despawn && (out.hide_reasons & kHideNoLead));
}

static void TestControllerHidesAndResets() {
    FollowerConfig config;
    config.respawn_delay_frames = 1;
    LeadModel lead = {1, 0, false};
    const struct {
        bool FieldState::*flag;
        uint32_t reason;
    } cases[] = {
        {&FieldState::in_cutscene, kHideCutscene}, {&FieldState::in_menu, kHideMenu},
        {&FieldState::riding, kHideRiding},         {&FieldState::cramped_interior, kHideInterior},
        {&FieldState::transition, kHideTransition},
    };
    for (const auto& c : cases) {
        FollowerController ctl(config);
        float z = 0;
        while (!ctl.Visible()) ctl.Update(Overworld(z += 0.05f), &lead);
        FieldState s = Overworld(z);
        s.*(c.flag) = true;
        FrameOutput out = ctl.Update(s, &lead);
        CHECK(out.action == Action::Despawn && (out.hide_reasons & c.reason));
    }

    // Unreadable state hides (never guesses).
    FollowerController ctl(config);
    float z = 0;
    while (!ctl.Visible()) ctl.Update(Overworld(z += 0.05f), &lead);
    FieldState unknown = {};
    CHECK(ctl.Update(unknown, &lead).action == Action::Despawn);

    // A zone change clears the trail, so the follower does not appear at the
    // old map's coordinates.
    FollowerController zones(config);
    z = 0;
    while (!zones.Visible()) zones.Update(Overworld(z += 0.05f, 1), &lead);
    FrameOutput out = zones.Update(Overworld(z, 2), &lead);
    CHECK(out.action == Action::Despawn && (out.hide_reasons & kHideTransition));
    CHECK(zones.trail().Size() == 1);

    // Disabled from the plugin menu.
    FollowerController off(config);
    off.SetEnabled(false);
    z = 0;
    for (int i = 0; i < 100; ++i) off.Update(Overworld(z += 0.05f), &lead);
    CHECK(!off.Visible());
}

class ScriptedBackend : public FieldBackend {
public:
    FieldState state = {};
    bool readable = true;
    bool fail_apply = false;
    std::vector<Action> actions;
    std::vector<LeadModel> models;

    bool ReadFieldState(FieldState& out) override {
        out = state;
        return readable;
    }
    bool Apply(const FrameOutput& frame) override {
        actions.push_back(frame.action);
        models.push_back(frame.model);
        return !fail_apply;
    }
    int Count(Action a) const {
        int n = 0;
        for (Action x : actions) n += x == a;
        return n;
    }
};

// Ultra Moon 1.2 code image plus a heap with a save (party: fainted Rowlet, Pikachu, Bulbasaur).
static void BuildProcess(FakeMemory& mem, uint32_t save_base) {
    mem.Map(kProcessImageVa, 0x400000);
    mem.Put32(kProcessImageVa + 0x32FBA8, kRemoveOutlinesOriginal);
    mem.Put32(kProcessImageVa + 0x2D1B5C, kInstantTextOriginal[0]);
    mem.Put32(kProcessImageVa + 0x2D12B8, kInstantTextOriginal[1]);
    mem.Map(kLinearHeapVa, 0x1000);  // battle probe area
    mem.Map(save_base & ~0xFFFu, 0x10000);
    BuildSave(mem, save_base, 3);
}

static RuntimeConfig FastConfig() {
    RuntimeConfig config;
    config.follower.respawn_delay_frames = 1;
    config.scan_budget_per_frame = 0x100000;
    config.party_poll_frames = 2;
    config.rescan_cooldown_frames = 3;
    return config;
}

static void TestRuntimeDetection() {
    FakeMemory mem;
    BuildProcess(mem, save::kVaHint + 0x1000);
    Runtime sun(mem, nullptr);
    sun.Start(kTitleUltraSun);  // US title, UM executable -> no single revision matches
    CHECK(sun.status().phase == Phase::UnknownRevision);
    Runtime other(mem, nullptr);
    other.Start(0x0004000000175E00ULL);
    CHECK(other.status().phase == Phase::UnsupportedTitle);
    other.Frame();
    CHECK(other.status().phase == Phase::UnsupportedTitle);
}

static void TestRuntimeDiagnosticsOnly() {
    FakeMemory mem;
    const uint32_t base = save::kVaHint + 0x1000;
    BuildProcess(mem, base);
    Runtime rt(mem, nullptr, FastConfig());
    rt.Start(kTitleUltraMoon);
    CHECK(rt.status().phase == Phase::SearchingSave);
    CHECK(std::strcmp(rt.status().binding->version, "1.2") == 0);
    for (int i = 0; i < 4; ++i) rt.Frame();
    CHECK(rt.status().phase == Phase::Running && rt.status().save_base == base);
    CHECK(rt.status().party_count == 3 && rt.status().lead_slot == 1 && rt.status().lead.species == 25);
    CHECK(rt.status().battle == Tri::No);
    CHECK(!rt.status().backend_present && !rt.status().follower_visible);
}

static void TestRuntimeSaveOutsideHintAndRescan() {
    FakeMemory mem;
    BuildProcess(mem, kLinearHeapVa + 0x200000);  // far from the hint window
    // Scan budget is smaller than the hint window, so this takes several frames.
    RuntimeConfig config = FastConfig();
    config.scan_budget_per_frame = 0x80000;
    Runtime rt(mem, nullptr, config);
    rt.Start(kTitleUltraMoon);
    int frames = 0;
    while (rt.status().phase != Phase::Running && frames < 1000) {
        rt.Frame();
        ++frames;
    }
    CHECK(rt.status().phase == Phase::Running && rt.status().save_base == kLinearHeapVa + 0x200000);
    CHECK(frames > 2);

    // Save freed (return to title): back to searching, then a full scan with no
    // save counts as a miss and cools down before retrying.
    std::memset(mem.At(kLinearHeapVa + 0x200000 + save::kZukan), 0, 4);
    for (int i = 0; i < 3 && rt.status().phase == Phase::Running; ++i) rt.Frame();
    CHECK(rt.status().phase == Phase::SearchingSave && rt.status().lead_slot == -1);
    frames = 0;
    while (rt.status().save_scans == 0 && frames < 2000) {
        rt.Frame();
        ++frames;
    }
    CHECK(rt.status().save_scans == 1 && rt.status().phase == Phase::SearchingSave);
}

static void TestRuntimeDrivesBackend() {
    FakeMemory mem;
    const uint32_t base = save::kVaHint + 0x1000;
    BuildProcess(mem, base);
    ScriptedBackend backend;
    backend.state = Overworld(0);
    Runtime rt(mem, &backend, FastConfig());
    rt.Start(kTitleUltraMoon);
    for (int i = 0; i < 100 && !rt.status().follower_visible; ++i) {
        backend.state.player.z += 0.05f;
        rt.Frame();
    }
    CHECK(rt.status().follower_visible && backend.Count(Action::Spawn) == 1);
    CHECK(backend.models.back().species == 25);

    // Pikachu faints in RAM -> Bulbasaur becomes the lead -> respawn.
    uint8_t d[pk7::kPartySize], e[pk7::kPartySize];
    pk7::DecryptParty(mem.At(base + save::kParty + save::kPartyRecord), d);
    Put16(d + 0xF0, 0);
    pk7::EncryptParty(d, e);
    std::memcpy(mem.At(base + save::kParty + save::kPartyRecord), e, sizeof e);
    for (int i = 0; i < 4; ++i) rt.Frame();
    CHECK(backend.Count(Action::Respawn) == 1 && backend.models.back().species == 1);

    // The battle probe hides the follower even when the backend says overworld.
    mem.Put32(0x30000158, 0x00040001);
    mem.At(0x30000158 + 0x28)[0] = 3;
    rt.Frame();
    CHECK(backend.actions.back() == Action::Despawn && !rt.status().follower_visible);
    mem.Put32(0x30000158, 0);
    for (int i = 0; i < 5 && !rt.status().follower_visible; ++i) rt.Frame();
    CHECK(rt.status().follower_visible);

    // Unreadable field state hides; toggling off from the menu despawns.
    backend.readable = false;
    rt.Frame();
    CHECK(backend.actions.back() == Action::Despawn);
    backend.readable = true;
    for (int i = 0; i < 5 && !rt.status().follower_visible; ++i) rt.Frame();
    rt.SetFollowerEnabled(false);
    rt.Frame();
    CHECK(backend.actions.back() == Action::Despawn && !rt.status().follower_visible);
}

static void TestRuntimeBackendFailureIsFatal() {
    FakeMemory mem;
    BuildProcess(mem, save::kVaHint + 0x1000);
    ScriptedBackend backend;
    backend.state = Overworld(0);
    backend.fail_apply = true;
    Runtime rt(mem, &backend, FastConfig());
    rt.Start(kTitleUltraMoon);
    for (int i = 0; i < 100 && !rt.status().backend_failed; ++i) {
        backend.state.player.z += 0.05f;
        rt.Frame();
    }
    CHECK(rt.status().backend_failed && !rt.status().follower_visible);
    CHECK(backend.actions.size() == 2 && backend.actions[0] == Action::Spawn &&
          backend.actions[1] == Action::Despawn);  // best-effort cleanup
    const size_t calls = backend.actions.size();
    for (int i = 0; i < 20; ++i) {
        backend.state.player.z += 0.05f;
        rt.Frame();
    }
    CHECK(backend.actions.size() == calls);  // never driven again
}

static int CheckPk7File(const char* path, int species, int form, int shiny) {
    FILE* f = std::fopen(path, "rb");
    if (!f) {
        std::printf("cannot open %s\n", path);
        return 2;
    }
    uint8_t d[pk7::kPartySize] = {};
    const size_t n = std::fread(d, 1, sizeof d, f);
    std::fclose(f);
    if (n != pk7::kStoredSize && n != pk7::kPartySize) {
        std::printf("%s: unexpected size %zu\n", path, n);
        return 2;
    }
    if (n == pk7::kStoredSize) Put16(d + 0xF0, 1);  // stored format has no party stats
    PartyMon mon = ParsePartyMon(d);
    uint8_t enc[pk7::kPartySize], dec[pk7::kPartySize];
    pk7::EncryptParty(d, enc);
    pk7::DecryptParty(enc, dec);
    const bool ok = mon.present && mon.species == species && mon.form == form && mon.shiny == (shiny != 0) &&
                    std::memcmp(d, dec, sizeof d) == 0;
    std::printf("%s %s: species=%u form=%u shiny=%d egg=%d level=%u hp=%u/%u\n", ok ? "OK  " : "FAIL", path,
                mon.species, mon.form, mon.shiny, mon.egg, mon.level, mon.hp, mon.max_hp);
    return ok ? 0 : 1;
}

int main(int argc, char** argv) {
    if (argc == 6 && std::strcmp(argv[1], "--pk7") == 0)
        return CheckPk7File(argv[2], std::atoi(argv[3]), std::atoi(argv[4]), std::atoi(argv[5]));

    TestCryptIsSymmetric();
    TestRoundTripEveryShuffle();
    TestShuffleKnownAnswer();
    TestParseAndLead();
    TestSaveLocatorAndParty();
    TestDetectBinding();
    TestBattleProbe();
    TestTrail();
    TestControllerLifecycle();
    TestControllerHidesAndResets();
    TestRuntimeDetection();
    TestRuntimeDiagnosticsOnly();
    TestRuntimeSaveOutsideHintAndRescan();
    TestRuntimeDrivesBackend();
    TestRuntimeBackendFailureIsFatal();
    std::printf("%d checks, %d failures\n", g_checks, g_failures);
    return g_failures == 0 ? 0 : 1;
}
