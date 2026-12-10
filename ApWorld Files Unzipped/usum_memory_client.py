"""
Archipelago client for Pokemon Ultra Sun / Ultra Moon.

Memory transports (memory_bridge.py)
------------------------------------
``--transport auto`` (default)
    Windows: attaches to the emulator process (``--process``, default
    azahar.exe) and reads/writes its copy of FCRAM. If the emulator's RPC
    server is also enabled it is used to calibrate exact addresses (needed for
    the battle probes) and to fingerprint the game revision. Elsewhere: RPC
    only, which is read-only for the save (see below).
``--transport process``  emulator process only.
``--transport rpc``      Azahar/Citra RPC server (UDP 45987). Azahar ignores
    RPC writes to USUM's linear heap, so checks are sent but received items
    stay queued until a writable transport is used.
``--transport gdb``      Luma3DS Rosalina GDB stub on real hardware
    (``--gdb-host <3DS IP> --gdb-port 4000``). Each poll briefly pauses the
    game. Untested on hardware.

Every tick
----------
* Locate the live save buffer (pinned ``--save-va``/``/saveva``, last known
  VA, a version hint, then a linear-heap scan for the Zukan7 magic validated
  by client_logic.candidate_save_offsets).
* Check identity: the seed's game_version must match the save, the slot is
  bound to the first trainer seen, and the trainer is bound to the first
  seed/slot it was played with (stored locally). On mismatch nothing is sent
  or written.
* Send newly met location triggers once (deduplicated locally until the
  server confirms them) and report the goal.
* Received items go through a write gate (client_logic.WriteGate): never in
  battle, never while the save region is still changing (menus, map loads,
  post-battle write-back). Each write is verified on later ticks and reapplied
  if the game overwrote it; the persistent ``received`` counter in the
  server's data storage only advances past verified items.
* DeathLink is live (client_logic.DeathLinkMachine): in battle, a death is sent
  when every player battle slot reaches 0 HP; incoming deaths wait for the gate.

Requires ``pip install pymem`` for the process transport (Windows).
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import struct
import sys
from pathlib import Path
from typing import Any, Optional

try:
    from . import catalog
    from . import client_events as ce
    from . import client_logic as cl
    from . import game_state as gs
    from . import live_memory as lm
    from . import memory_bridge as mb
    from . import state_calibration as sc
except ImportError:  # run as a plain script from the world folder
    import catalog  # type: ignore[no-redef]
    import client_events as ce  # type: ignore[no-redef]
    import client_logic as cl  # type: ignore[no-redef]
    import game_state as gs  # type: ignore[no-redef]
    import live_memory as lm  # type: ignore[no-redef]
    import memory_bridge as mb  # type: ignore[no-redef]
    import state_calibration as sc  # type: ignore[no-redef]

import Utils
from CommonClient import (
    ClientCommandProcessor,
    CommonContext,
    get_base_parser,
    gui_enabled,
    logger,
    server_loop,
)
from NetUtils import ClientStatus

SaveMemory = lm.SaveMemory  # re-exported for callers/tests

DEFAULT_PROCESS = "azahar.exe"
TRANSPORTS = ("auto", "process", "rpc", "gdb")
POLL_SECONDS = 0.5
RESCAN_SECONDS = 3.0
ADRENALINE_ORB = 846
SOS_ORB_QUANTITY = 99
ITEMS_PER_TICK = 8
SEED_BINDING_CATEGORY = "usum_seed_bindings"


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------


class USUMCommandProcessor(ClientCommandProcessor):
    ctx: "USUMContext"

    def _memory(self) -> Optional[SaveMemory]:
        if self.ctx.calibration_request is not None:
            self.output("A /calibrate sample is being taken; try again in a moment.")
            return None
        if self.ctx.memory is None or self.ctx.attaching:
            self.output("Save buffer not located yet - is a save loaded in the game?")
            return None
        return self.ctx.memory

    def _cmd_transport(self) -> None:
        """Show how the client is connected to the game's memory."""
        ctx = self.ctx
        if ctx.transport is None:
            self.output(f"Not attached (mode {ctx.transport_mode}).")
            return
        exact = "exact" if ctx.transport.addresses_exact else "uncalibrated"
        writable = "writable" if ctx.memory is not None and ctx.memory.writable else "read-only"
        self.output(f"Transport: {ctx.transport.name} ({exact} addresses, save {writable}).")

    def _cmd_saveblock(self) -> None:
        """Show the located save buffer and any other candidates."""
        memory = self._memory()
        if memory is not None:
            self.output(f"Save buffer at VA {memory.base:#010x}")
        if self.ctx.candidates:
            self.output("Candidates: " + ", ".join(f"{c:#010x}" for c in self.ctx.candidates))

    def _cmd_saveva(self, value: str = "auto") -> None:
        """Pin the save buffer to a 3DS virtual address (hex), or 'auto' to scan."""
        try:
            self.ctx.save_va_override = None if value == "auto" else int(value, 16)
        except ValueError:
            self.output("Usage: /saveva <hex address>|auto")
            return
        self.ctx.memory = None
        self.output("Save buffer will be re-located.")

    def _cmd_state(self) -> None:
        """Show the live game state the client sees (battle probe, write gate, queues)."""
        ctx = self.ctx
        runtime = ctx.runtime
        self.output(f"Game revision: {ctx.revision or 'unknown'}; battle probes: "
                    f"{ctx.probes.source if ctx.probes else 'none'}"
                    f"{'' if ctx.probes is None or ctx.probes.verified else ' (unverified)'}")
        if runtime is not None:
            battle = {True: "yes", False: "no", None: "unknown"}[runtime.in_battle]
            self.output(f"In battle: {battle} [{runtime.detail}]; battle party HP: {runtime.battle_party_hp}")
        self.output(f"Field state: {ctx.state_reading.detail}")
        self.output(f"Item writes: {'allowed' if ctx.gate_decision.allowed else 'held'} "
                    f"({ctx.gate_decision.reason}); written {ctx.items_written}, "
                    f"verifying {len(ctx.delivery.pending)}, received {len(ctx.items_received)}")
        if ctx.deathlink.pending_incoming:
            self.output("A DeathLink is waiting to be applied.")

    def _cmd_calibrate(self, what: str = "status") -> None:
        """Teach the client the field state: /calibrate overworld|menu|dialogue|cutscene|transition|status|reset"""
        ctx = self.ctx
        what = what.lower()
        if what == "status":
            for line in ctx.calibration.status_lines():
                self.output(line)
            return
        if what == "reset":
            ctx.calibration = sc.StateCalibration()
            if ctx.calibration_key is not None:
                ctx.calibration_store.save(ctx.calibration_key, None)
            self.output("Calibration cleared. Start with /calibrate overworld (twice, at different spots).")
            return
        if what != sc.OVERWORLD and what not in sc.BUSY_LABELS:
            self.output(f"Usage: /calibrate {sc.OVERWORLD}|{'|'.join(sc.BUSY_LABELS)}|status|reset")
            return
        if ctx.transport is None or ctx.memory is None or ctx.attaching or ctx.calibration_key is None:
            self.output("Connect to your slot and load your save first.")
            return
        if not ctx.transport.addresses_exact:
            self.output("This transport's addresses are not calibrated yet, so learned probes would not "
                        "stay valid. Enable Azahar's RPC server (or use --transport rpc) and try again.")
            return
        if ctx.calibration_request is not None:
            self.output(f"Still taking the {ctx.calibration_request} sample.")
            return
        ctx.calibration_request = what
        self.output(f"Taking a {what} sample - keep the game on that screen until the client reports back.")

    def _cmd_forcewrite(self) -> None:
        """Allow item writes during the current battle (use if the battle probe is stuck)."""
        self.ctx.gate.force = True
        self.output("Item writes allowed until the next time the client sees you out of battle.")

    def _cmd_rebind(self) -> None:
        """Bind this slot and seed to the save that is running now and replay all items into it."""
        ctx = self.ctx
        memory = self._memory()
        if memory is None or not ctx.state_loaded:
            self.output("Connect to the server and load your save first.")
            return
        trainer = memory.trainer()
        ctx.update_state(binding=trainer.binding(), received=0, rich_start=False, sos_orbs=False)
        ctx.store_seed_binding(trainer)
        ctx.delivery.reset()
        ctx.blocked_reason = None
        self.output("Slot re-bound to the running save; all received items will be written again.")

    def _cmd_resync(self, index: str = "") -> None:
        """Re-write received items from index N on (use after reloading an older save)."""
        if not index.isdigit():
            self.output(f"Usage: /resync <n>  (items written so far: {self.ctx.items_written})")
            return
        self.ctx.delivery.reset()
        self.ctx.update_state(received=min(int(index), self.ctx.items_written))
        self.output(f"Items from #{index} on will be written again.")

    def _cmd_money(self) -> None:
        """Show current Poke Dollars."""
        memory = self._memory()
        if memory is not None:
            self.output(f"Poke Dollars: {memory.money():,}")


class USUMContext(CommonContext):
    command_processor = USUMCommandProcessor
    game = catalog.GAME_NAME
    items_handling = 0b111

    def __init__(self, server_address: Optional[str], password: Optional[str], *,
                 transport_mode: str = "auto", process_name: str = DEFAULT_PROCESS,
                 rpc_host: str = "127.0.0.1", rpc_port: int = mb.RPC_DEFAULT_PORT,
                 gdb_host: Optional[str] = None, gdb_port: int = mb.GDB_PORT_BASE,
                 save_va: Optional[int] = None, game_revision: Optional[str] = None) -> None:
        super().__init__(server_address, password)
        self.transport_mode = transport_mode
        self.process_name = process_name
        self.rpc_address = (rpc_host, rpc_port)
        self.gdb_address = (gdb_host, gdb_port)
        self.save_va_override = save_va
        self.revision_override = game_revision
        self.transport: Optional[mb.MemoryTransport] = None
        self.memory: Optional[SaveMemory] = None
        self.attaching = False
        self.candidates: list[int] = []
        self.last_save_va: Optional[int] = None
        self.slot_data: dict = {}
        self.blocked_reason: Optional[str] = None
        self.goal_sent = False
        self.sent_locations: set[int] = set()
        self.revision: Optional[str] = None
        self.probes: Optional[gs.RuntimeProbes] = None
        self.probes_for_game: object = None
        self.runtime: Optional[gs.RuntimeState] = None
        self.gate = cl.WriteGate()
        self.gate_decision = cl.GateDecision(False, "not attached")
        self.calibration = sc.StateCalibration()
        self.calibration_store = sc.CalibrationStore()
        self.calibration_key: Optional[str] = None
        self.calibration_request: Optional[str] = None
        self.state_reading = sc.StateReading(None, (), "state not calibrated (/calibrate)")
        self.delivery = cl.DeliveryTracker()
        self.deathlink = cl.DeathLinkMachine()
        self.warned: set[str] = set()
        self.events = ce.EventLog(None)  # enabled by main(); see client_events.py
        self.last_gate_event: Optional[tuple[bool, str]] = None

    def warn_once(self, key: str, message: str) -> None:
        if key not in self.warned:
            self.warned.add(key)
            logger.warning(message)

    # --- server ------------------------------------------------------------

    async def server_auth(self, password_requested: bool = False) -> None:
        if password_requested and not self.password:
            await super().server_auth(password_requested)
        await self.get_username()
        await self.send_connect()

    @property
    def state_key(self) -> str:
        return f"USUM_{self.team}_{self.slot}"

    @property
    def state_loaded(self) -> bool:
        return self.slot is not None and self.state_key in self.stored_data

    @property
    def state(self) -> dict:
        return dict(self.stored_data.get(self.state_key) or {})

    @property
    def items_written(self) -> int:
        return int(self.state.get("received", 0))

    def update_state(self, **changes: Any) -> None:
        state = self.state
        state.update(changes)
        self.stored_data[self.state_key] = state
        asyncio.create_task(self.send_msgs([{
            "cmd": "Set", "key": self.state_key, "default": {}, "want_reply": False,
            "operations": [{"operation": "replace", "value": state}],
        }]))

    @staticmethod
    def _trainer_key(trainer: cl.Trainer) -> str:
        return f"{trainer.id32}:{trainer.name}"

    def seed_binding(self, trainer: cl.Trainer) -> Optional[dict]:
        bindings = Utils.persistent_load().get(SEED_BINDING_CATEGORY, {})
        return bindings.get(self._trainer_key(trainer))

    def store_seed_binding(self, trainer: cl.Trainer) -> None:
        if self.seed_name:
            Utils.persistent_store(SEED_BINDING_CATEGORY, self._trainer_key(trainer),
                                   {"seed": self.seed_name, "slot": self.auth})

    def on_package(self, cmd: str, args: dict) -> None:
        if cmd == "Connected":
            self.slot_data = args.get("slot_data") or {}
            self.goal_sent = False
            self.sent_locations.clear()
            self.delivery.reset()
            self.set_notify(self.state_key)
            asyncio.create_task(self.update_death_link(bool(self.slot_data.get("death_link"))))
            self.events.emit("session_start", seed=self.seed_name, slot=self.auth, slot_id=self.slot,
                             game_version=self.slot_data.get("game_version"),
                             death_link=bool(self.slot_data.get("death_link")),
                             calibration_store=str(self.calibration_store.path))
        elif cmd == "ReceivedItems":
            start = int(args.get("index", 0))
            written = self.items_written if self.state_loaded else None
            for offset, item in enumerate(args.get("items", ())):
                index = start + offset
                self.events.emit("item_received", index=index, item=item.item,
                                 name=catalog.ITEM_ID_TO_NAME.get(item.item, str(item.item)),
                                 player=item.player, location=item.location,
                                 already_written=written is not None and index < written)

    def on_deathlink(self, data: dict) -> None:
        super().on_deathlink(data)
        self.deathlink.receive()
        self.events.emit("deathlink_received", source=data.get("source"), cause=data.get("cause"))

    def record_gate(self, decision: cl.GateDecision, **detail: Any) -> None:
        key = (decision.allowed, decision.reason)
        if key != self.last_gate_event:
            self.last_gate_event = key
            self.events.emit("gate", allowed=decision.allowed, reason=decision.reason, **detail)

    async def disconnect(self, allow_autoreconnect: bool = False) -> None:
        self.slot_data = {}
        self.delivery.reset()
        await super().disconnect(allow_autoreconnect)

    def drop_transport(self) -> None:
        if self.transport is not None:
            try:
                self.transport.close()
            except Exception:
                pass
        if self.memory is not None:
            self.events.emit("detached")
        self.transport = self.memory = None
        self.probes_for_game = None
        self.calibration_request = None
        self.state_reading = sc.StateReading(None, (), "not attached")
        self.delivery.reset()


# ---------------------------------------------------------------------------
# Attaching (runs in a worker thread; may scan 128 MiB)
# ---------------------------------------------------------------------------


def _open_transports(ctx: USUMContext) -> list[mb.MemoryTransport]:
    """Possible transports for the selected mode, best first."""
    return lm.open_transports(ctx.transport_mode, ctx.rpc_address, ctx.gdb_address, ctx.process_name,
                              warn=ctx.warn_once)


def _find_saves(ctx: USUMContext, transport: mb.MemoryTransport) -> list[int]:
    return lm.find_saves(transport, override=ctx.save_va_override, last=ctx.last_save_va,
                         warn=ctx.warn_once, info=logger.info)


def _attach(ctx: USUMContext) -> bool:
    if ctx.memory is not None and ctx.memory.still_valid():
        return True
    ctx.memory = None
    options = [ctx.transport] if ctx.transport is not None else _open_transports(ctx)
    for transport in options:
        found = _find_saves(ctx, transport)
        if not found:
            continue
        ctx.candidates = found
        if len(found) != 1:
            ctx.warn_once(f"multi:{found}", "Several save buffers match; pin one with /saveva: "
                          + ", ".join(f"{va:#010x}" for va in found))
            continue
        if ctx.transport is not transport:
            ctx.transport = transport
            logger.info(f"Attached through the {transport.name} transport"
                        + ("" if transport.addresses_exact else " (addresses uncalibrated: battle probes off)."))
        ctx.memory = SaveMemory(transport, found[0])
        ctx.last_save_va = found[0]
        logger.info(f"Save buffer at VA {found[0]:#010x}.")
        ctx.events.emit("attached", transport=transport.name, exact=transport.addresses_exact,
                        save_va=found[0], writable=ctx.memory.writable)
        if not ctx.memory.writable:
            ctx.warn_once("read-only", "This transport cannot write the save: received items will be queued.")
        return True
    if ctx.transport is None:
        # Nothing usable yet: release the handles/sockets (shared between
        # candidates, so closing twice is tolerated) and reopen next time.
        for transport in options:
            transport.close()
    return False


async def _attach_async(ctx: USUMContext) -> bool:
    ctx.attaching = True
    try:
        return await asyncio.to_thread(_attach, ctx)
    finally:
        ctx.attaching = False


# ---------------------------------------------------------------------------
# Per-tick work
# ---------------------------------------------------------------------------


def _check_identity(ctx: USUMContext) -> bool:
    """Version, trainer binding and seed binding; binds on first sight."""
    trainer = ctx.memory.trainer()
    problem = cl.version_problem(trainer, ctx.slot_data)
    if problem is None:
        binding = ctx.state.get("binding")
        if not binding:
            ctx.update_state(binding=trainer.binding())
            logger.info(f"Bound this slot to trainer {trainer.name!r} (ID {trainer.id32}).")
        problem = cl.binding_problem(trainer, binding)
    if problem is None:
        record = ctx.seed_binding(trainer)
        problem = cl.seed_binding_problem(record, ctx.seed_name, ctx.auth)
        if record is None:
            ctx.store_seed_binding(trainer)
    if problem != ctx.blocked_reason:
        ctx.events.emit("identity", blocked=problem)
        if problem:
            logger.error(problem + " Checks and items are paused.")
        elif ctx.blocked_reason:
            logger.info("Save verified; resuming.")
        ctx.blocked_reason = problem
    return problem is None


def _update_probes(ctx: USUMContext) -> None:
    game = ctx.slot_data.get("game_version")
    if ctx.probes_for_game == game:
        return
    ctx.probes_for_game = game
    ctx.revision = ctx.revision_override or gs.detect_revision(ctx.transport, game)
    ctx.probes = gs.probes_for(game, ctx.revision)
    _load_calibration(ctx, game)
    if ctx.probes is None:
        logger.warning("No battle probes for this game; items are only gated on the save being idle.")
        return
    origin = ctx.revision or "unknown"
    note = "" if ctx.probes.verified else (
        f" Unverified on revision {origin}: check /state in and out of battle." if origin != gs.PROBE_SOURCE_REVISION
        else " Not yet verified by this project: check /state in and out of battle.")
    logger.info(f"Game revision {origin}; battle probes from {ctx.probes.source}.{note}")


def _load_calibration(ctx: USUMContext, game: object) -> None:
    key = sc.store_key(gs.game_key(game), ctx.revision)
    if key == ctx.calibration_key:
        return
    ctx.calibration_key = key
    ctx.calibration = ctx.calibration_store.load(key) or sc.StateCalibration()
    if ctx.calibration.ready:
        logger.info(f"Loaded the field-state calibration for {key} ({', '.join(ctx.calibration.probes)}).")
    else:
        ctx.warn_once("uncalibrated", "Menus, dialogue and cutscenes are not detected until you run /calibrate "
                                      "(see the setup guide); items wait for the save to be idle instead.")


async def _take_calibration_sample(ctx: USUMContext) -> None:
    label, ctx.calibration_request = ctx.calibration_request, None
    calibration, transport = ctx.calibration, ctx.transport

    def capture() -> sc.Snapshot:
        with transport.session():
            return sc.capture(transport, calibration.start, calibration.size)

    try:
        snapshot = await asyncio.to_thread(capture)
        logger.info(calibration.add_sample(label, snapshot))
        ctx.events.emit("calibration", label=label, ready=calibration.ready)
    except sc.CalibrationError as exc:
        logger.warning(str(exc))
        return
    if ctx.calibration_key is not None and calibration.ready:
        ctx.calibration_store.save(ctx.calibration_key, calibration)


async def _send_checks(ctx: USUMContext, snapshot: cl.SaveSnapshot) -> None:
    ctx.sent_locations &= ctx.missing_locations
    pending = sorted(ctx.missing_locations - ctx.locations_checked - ctx.sent_locations)
    found = cl.newly_checked(snapshot, pending, catalog.location_trigger)
    if found:
        ctx.sent_locations.update(found)
        await ctx.check_locations(found)
        ctx.events.emit("location_sent", ids=found,
                        names=[catalog.LOCATION_ID_TO_NAME.get(i, str(i)) for i in found])
        logger.info("Checked: " + ", ".join(catalog.LOCATION_ID_TO_NAME.get(i, str(i)) for i in found))
    goal = ctx.slot_data.get("goal")
    if not ctx.goal_sent and goal in catalog.GOAL_EVENTS and cl.trigger_met(snapshot, catalog.goal_trigger(goal)):
        await ctx.send_msgs([{"cmd": "StatusUpdate", "status": ClientStatus.CLIENT_GOAL}])
        ctx.goal_sent = True
        ctx.events.emit("goal", goal=goal)
        logger.info("Goal complete!")


def _always() -> bool:
    return True


def _start_delivery(ctx: USUMContext, index: int, snapshot: cl.SaveSnapshot,
                    native: set[int]) -> Optional[cl.PendingDelivery]:
    """Writes item #index; returns its pending delivery, or None to retry later."""
    memory = ctx.memory
    item = ctx.items_received[index]
    grant = catalog.item_grant(item.item)
    name = catalog.ITEM_ID_TO_NAME.get(item.item, str(item.item))
    if grant is None:
        logger.warning(f"No in-game effect for item {name}; skipping.")
        return cl.PendingDelivery(index, name, _always, _always)
    if item.player == ctx.slot and item.location in native and snapshot.flag(
            catalog.PICKUP_BY_LOCATION_ID[item.location].flag):
        return cl.PendingDelivery(index, name, _always, _always)  # the game already handed it out
    if grant[0] == "flag":
        flag = grant[1]
        memory.set_flag(flag)
        logger.info(f"Unlocked {name}.")
        return cl.PendingDelivery(index, name, lambda: memory.flag(flag),
                                  lambda: memory.set_flag(flag) or True)
    if grant[0] == "bag":
        pouch = grant[1]
        result = memory.grant(pouch, grant[2], grant[3])
        if result is None:
            ctx.warn_once(f"full:{index}", f"Your {pouch} pocket is full; {name} will be delivered when there is room.")
            return None
        slot, old, new = result
        logger.info(f"Received {name}.")
        # Reverted means the slot is back to exactly its old raw value (battle
        # write-back or reloaded save); anything else is the player's doing.
        return cl.PendingDelivery(index, name, lambda: old == new or memory.pouch_slot(pouch, slot) != old,
                                  lambda: memory.write(cl.MYITEM_OFFSET + cl.POUCHES[pouch].offset + slot * 4,
                                                       struct.pack("<I", new)) or True)
    if grant[0] == "trap_status":
        if memory.apply_status(cl.STATUS_BITS[grant[1]]):
            logger.info(f"{name}! Your lead Pokemon is afflicted.")
    elif grant[0] == "trap_money":
        money = memory.money()
        memory.set_money(money - money * grant[1] // 100)
        logger.info(f"{name}! Lost {money * grant[1] // 100:,} Poke Dollars.")
    return cl.PendingDelivery(index, name, _always, _always)  # traps are never repeated


def _deliver_items(ctx: USUMContext, snapshot: cl.SaveSnapshot, decision: cl.GateDecision) -> None:
    committed = ctx.delivery.tick(decision.allowed)
    if committed is not None and committed > ctx.items_written:
        ctx.update_state(received=committed)
        ctx.events.emit("item_committed", received=committed)
    if ctx.delivery.failed is not None:
        if f"failed:{ctx.delivery.failed.index}" not in ctx.warned:
            ctx.events.emit("item_failed", index=ctx.delivery.failed.index, name=ctx.delivery.failed.name)
        ctx.warn_once(f"failed:{ctx.delivery.failed.index}",
                      f"{ctx.delivery.failed.name} keeps being undone by the game; use /resync "
                      f"{ctx.delivery.failed.index} once you are in the overworld.")
    index = ctx.delivery.next_index or ctx.items_written
    if index >= len(ctx.items_received):
        return
    if not decision.allowed:
        if decision.long_battle:
            ctx.warn_once("long-battle", "Items are held because the client thinks you are in battle. "
                                         "If you are not, use /forcewrite and report it.")
        return
    if not ctx.memory.writable:
        return
    native = set(ctx.slot_data.get("native_field_location_ids", ()))
    for index in range(index, min(len(ctx.items_received), index + ITEMS_PER_TICK)):
        delivery = _start_delivery(ctx, index, snapshot, native)
        if delivery is None:
            ctx.events.emit("item_deferred", index=index, reason="pocket full")
            break
        ctx.delivery.add(delivery)
        ctx.events.emit("item_written", index=index, name=delivery.name, gate=decision.reason)


async def _death_link(ctx: USUMContext, party_alive: Optional[bool], safe: bool) -> None:
    runtime = ctx.runtime
    actions = ctx.deathlink.tick(
        enabled=bool(ctx.slot_data.get("death_link")),
        in_battle=runtime.in_battle if runtime else None,
        battle_hp=runtime.battle_party_hp if runtime else None,
        save_alive=party_alive,
        safe=safe and ctx.memory.writable,
    )
    if actions.kill:
        if ctx.state_reading.busy is None:
            ctx.warn_once("deathlink-uncalibrated", "DeathLink applied while menus/cutscenes are not calibrated; "
                                                    "run /calibrate so incoming deaths wait for the overworld.")
        fainted = ctx.memory.faint_party()
        logger.info(f"DeathLink: fainted {fainted} Pokemon.")
        ctx.events.emit("deathlink_applied", fainted=fainted, busy=ctx.state_reading.busy,
                        in_battle=runtime.in_battle if runtime else None)
    if actions.send:
        await ctx.send_death(f"{ctx.player_names.get(ctx.slot, 'A trainer')} blacked out.")
        ctx.events.emit("deathlink_sent", cause=actions.cause)


def _quality_of_life(ctx: USUMContext) -> None:
    memory = ctx.memory
    if not memory.writable:
        return
    wealth = ctx.slot_data.get("wealth_management", 0)
    if wealth == 1 and not ctx.state.get("rich_start"):
        memory.set_money(cl.MONEY_MAX)
        ctx.update_state(rich_start=True)
        logger.info("Rich Start: Poke Dollars set to the maximum.")
    elif wealth == 2 and memory.money() != cl.MONEY_MAX:
        memory.set_money(cl.MONEY_MAX)
    # Boosted SOS needs an Adrenaline Orb per battle to lift the one-ally cap.
    if ctx.slot_data.get("sos_call_rate", 0) and not ctx.state.get("sos_orbs"):
        if memory.grant("items", ADRENALINE_ORB, SOS_ORB_QUANTITY, minimum=True) is not None:
            ctx.update_state(sos_orbs=True)
            logger.info(f"SOS: stocked {SOS_ORB_QUANTITY} Adrenaline Orbs.")


async def _tick(ctx: USUMContext) -> None:
    memory = ctx.memory
    _update_probes(ctx)
    if ctx.calibration_request is not None:
        await _take_calibration_sample(ctx)
    with memory.transport.session():
        snapshot = memory.snapshot()
        ctx.runtime = gs.read_runtime_state(memory.transport, ctx.probes)
        if memory.transport.addresses_exact:
            ctx.state_reading = ctx.calibration.classify(memory.transport)
        else:
            ctx.state_reading = sc.StateReading(None, (), "transport addresses not calibrated")
        fingerprint = memory.fingerprint()
        party_alive = memory.party_alive()
    ctx.gate_decision = ctx.gate.update(save_valid=True, in_battle=ctx.runtime.in_battle, fingerprint=fingerprint,
                                        busy=ctx.state_reading.busy, busy_detail=ctx.state_reading.detail)
    ctx.record_gate(ctx.gate_decision, in_battle=ctx.runtime.in_battle, busy=ctx.state_reading.busy,
                    active=list(ctx.state_reading.active))
    await _send_checks(ctx, snapshot)
    with memory.transport.session():
        _deliver_items(ctx, snapshot, ctx.gate_decision)
        await _death_link(ctx, party_alive, ctx.gate_decision.allowed)
        if ctx.gate_decision.allowed:
            _quality_of_life(ctx)


async def poll_loop(ctx: USUMContext) -> None:
    lost_logged = False
    while not ctx.exit_event.is_set():
        delay = POLL_SECONDS
        try:
            if not await _attach_async(ctx):
                ctx.gate_decision = ctx.gate.update(save_valid=False, in_battle=None, fingerprint=None)
                ctx.record_gate(ctx.gate_decision)
                delay = RESCAN_SECONDS
            elif ctx.slot is not None and ctx.state_loaded and _check_identity(ctx):
                await _tick(ctx)
            lost_logged = False
        except mb.TransportError as exc:
            if not lost_logged:
                logger.warning(f"{exc} Retrying...")
                lost_logged = True
            ctx.drop_transport()
            delay = RESCAN_SECONDS
        except Exception:
            logger.exception("Memory polling failed; re-attaching.")
            ctx.drop_transport()
            delay = RESCAN_SECONDS
        await asyncio.sleep(delay)
    ctx.drop_transport()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


async def _main(args: argparse.Namespace) -> None:
    ctx = USUMContext(
        args.connect, args.password, transport_mode=args.transport, process_name=args.process,
        rpc_host=args.rpc_host, rpc_port=args.rpc_port, gdb_host=args.gdb_host, gdb_port=args.gdb_port,
        save_va=args.save_va, game_revision=args.game_revision,
    )
    if args.event_log != "none":
        ctx.events = ce.EventLog(Path(args.event_log) if args.event_log else ce.default_path())
        if ctx.events.enabled:
            logging.getLogger("Client").addHandler(ce.EventLogHandler(ctx.events))
            ctx.events.emit("client_start", version=1)
    ctx.server_task = asyncio.create_task(server_loop(ctx), name="ServerLoop")
    if gui_enabled:
        ctx.run_gui()
    ctx.run_cli()
    ctx.poll_task = asyncio.create_task(poll_loop(ctx), name="MemoryPoll")
    await ctx.exit_event.wait()
    await ctx.shutdown()
    ctx.events.emit("client_exit")
    ctx.events.close()


def build_parser() -> argparse.ArgumentParser:
    parser = get_base_parser(description="Pokemon Ultra Sun/Ultra Moon Archipelago client")
    parser.add_argument("--transport", choices=TRANSPORTS, default="auto",
                        help="how to reach the game's memory (see the setup guide)")
    parser.add_argument("--process", default=DEFAULT_PROCESS, help="emulator executable name (process transport)")
    parser.add_argument("--rpc-host", default="127.0.0.1", help="emulator RPC server host")
    parser.add_argument("--rpc-port", type=int, default=mb.RPC_DEFAULT_PORT, help="emulator RPC server port")
    parser.add_argument("--gdb-host", default=None, help="3DS IP address for the Rosalina GDB stub")
    parser.add_argument("--gdb-port", type=int, default=mb.GDB_PORT_BASE, help="Rosalina GDB port (4000-4002)")
    parser.add_argument("--save-va", type=lambda v: int(v, 16), default=None,
                        help="pin the save buffer to this 3DS virtual address (hex) instead of scanning")
    parser.add_argument("--game-revision", choices=("1.0", "1.1", "1.2"), default=None,
                        help="game update revision, when it cannot be detected (process transport alone)")
    parser.add_argument("--event-log", default="",
                        help="structured event log for tools/azahar_telemetry.py ('none' disables; "
                             "default: see client_events.py)")
    return parser


def main(*argv: str) -> None:
    args = build_parser().parse_args(argv)
    logging.getLogger().setLevel(logging.INFO)
    asyncio.run(_main(args))


if __name__ == "__main__":
    main(*sys.argv[1:])
