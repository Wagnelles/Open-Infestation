#!/usr/bin/env python3
"""Portable Enemy Infestation engine skeleton (slice 125).

Loads a shipped savegame (.res BLK0 archive) into live entity
state using the verified parsers (blk0 + assets), and ticks the
modelled mind dispatch (assets.mind_best_actuation). This is the
assembly point for the decompiled rulebook: asset parsing
(slices 1-124) feeds entities here; behaviour/order simulation
and rendering (SDL3 is present on the host; the tkinter viewer
in tools/viewer.py is the interim display) arrive in later
slices. Save files carry entities but no map (mapd/room data
comes from the level archive at scenario load, UNVERIFIED here).
"""
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assets  # noqa: E402
import blk0  # noqa: E402


@dataclass
class Entity:
    name: str
    tag: str
    job: str
    template: int            # sgpl tail w124 (patr template id)
    room: str                # sgpl tail room178 ("RM##")
    grid_x: int
    grid_y: int
    health: int
    mind_template: int = 0  # lply word@68 raw (patr-f0 selection later)
    role: int = 0            # lply role word@8 / sgpl role@78 (slice 195)
    behaviours: list = field(default_factory=list)  # [(name,timer,target,ref2,f16,ref3,byte26)]
    orders: list = field(default_factory=list)  # [(order, param_b, param_c, point|None)]
    payload_state: dict = field(default_factory=dict)  # per-behaviour fn_b state
    phases: list = field(default_factory=list)  # parallel [word4, word6] per order node
    unit98: int = 0
    unit9c: int = 0
    move_step_ax: int = 0   # FUN_40db98 result; refreshed by compute_move_step when payload_state["move"] present (slice 163), else manual seam
    step_ax: int = 0        # FUN_40e098 seam result (payload "move" step_ax overrides when present)


@dataclass
class Level:
    source: str
    entities: list
    counts: dict = field(default_factory=dict)
    tick_count: int = 0
    timers: list = field(default_factory=list)  # [(ms, callback)] registered, not yet fired
    title: str = ""
    grid_w: int = 0
    grid_h: int = 0
    room_ids: list = field(default_factory=list)
    rooms: list = field(default_factory=list)  # parsed assets.Room (slice 177)
    doors: list = field(default_factory=list)  # parsed assets.Door (slice 180)
    elevators: list = field(default_factory=list)  # parsed assets.Elev (slice 182)
    roofs: list = field(default_factory=list)  # parsed assets.Roof (slice 183)


def load_save(path) -> Level:
    """Parse a shipped save BLK0 archive into entity state."""
    ar, raw = blk0.parse_file(Path(path))
    counts: dict[str, int] = {}
    minds: dict[str, list] = {}
    for e in ar.entries:
        counts[e.type] = counts.get(e.type, 0) + 1
        if e.type == "sgmd":
            # behaviour slots keyed by alien_id == sgpl.tag (slice 126
            # probe: 14/14 sgmd ids match sgpl tags in SAVE9999)
            md = assets.parse_sgmd(raw[e.payload_offset:e.payload_offset + e.payload_len])
            # empty slots parse as '\x00\x00\x00\x00' (truthy) — strip NULs.
            # Behaviour payload = full slot record (slice 127):
            # (name, timer, target, ref2, f16, ref3, byte26).
            minds[md.alien_id] = [
                (s.name, s.timer, s.target, s.ref2, s.f16, s.ref3, s.byte26)
                for s in md.slots if s.name.strip("\x00")]
    entities = []
    for e in ar.entries:
        if e.type == "sgpl":
            p = raw[e.payload_offset:e.payload_offset + e.payload_len]
            sg = assets.parse_sgpl(p)
            tail = assets.parse_sgpl_tail(p)
            entities.append(Entity(
                name=sg.name, tag=sg.tag, job=sg.job,
                template=tail['w124_template'], room=tail['room178'],
                grid_x=sg.grid_x, grid_y=sg.grid_y, health=sg.health,
                behaviours=minds.get(sg.tag, []), role=sg.role,
            ))
    return Level(source=str(path), entities=entities, counts=counts)


def load_level(path) -> Level:
    """Parse a scenario/level archive (Map*.res) into a Level:
    mapd -> title/grid dims, room entries -> room_ids, lply
    spawns -> entities (template=f46 patr id, mind_template=
    word@68 raw; behaviours empty — mind-template roster
    wiring via patr f0 selection is a later slice)."""
    ar, raw = blk0.parse_file(Path(path))
    counts: dict[str, int] = {}
    entities = []
    room_ids = []
    rooms = []
    doors = []
    elevators = []
    roofs = []
    title = ""
    grid_w = grid_h = 0
    for e in ar.entries:
        counts[e.type] = counts.get(e.type, 0) + 1
        p = raw[e.payload_offset:e.payload_offset + e.payload_len]
        if e.type == "mapd":
            m = assets.parse_mapd(p)
            title, grid_w, grid_h = m.title, m.grid_w, m.grid_h
        elif e.type == "room":
            room = assets.parse_room(p)
            room_ids.append(room.room_id)
            rooms.append(room)
        elif e.type == "door":
            doors.append(assets.parse_door(p))
        elif e.type == "elev":
            elevators.append(assets.parse_elev(p))
        elif e.type == "roof":
            roofs.append(assets.parse_roof(p))
        elif e.type == "lply":
            lp = assets.parse_lply(p)
            entities.append(Entity(
                name=lp.name, tag=lp.tag, job="", template=lp.f46,
                room=lp.room, grid_x=lp.grid_x, grid_y=lp.grid_y,
                health=0, mind_template=lp.mind_template_id,
                role=lp.role))
    return Level(source=str(path), entities=entities, counts=counts,
                 title=title, grid_w=grid_w, grid_h=grid_h,
                 room_ids=room_ids, rooms=rooms, doors=doors,
                 elevators=elevators, roofs=roofs)


def load_templates(path) -> tuple[dict, dict]:
    """Load patr + mind template tables from a global archive
    (Stdres.res: patr x21 keyed by blk0 entry id = lply.f46 seek
    id, mind x13 keyed by id 1..13). Returns (patr_by_id,
    mind_slots_by_id) using assets.parse_patr/parse_mind."""
    ar, raw = blk0.parse_file(Path(path))
    patr_by_id = {}
    mind_by_id = {}
    for e in ar.entries:
        p = raw[e.payload_offset:e.payload_offset + e.payload_len]
        if e.type == "patr":
            patr_by_id[e.id] = assets.parse_patr(p)
        elif e.type == "mind":
            mind_by_id[e.id] = assets.parse_mind(p).slots
    return patr_by_id, mind_by_id


def init_timer(name: str, rand_raw: int, grow_field24: int = 0) -> int:
    """Per-behaviour init node-timer (slice 137) via modelled
    helpers: null -> 80; grow -> assets.grow_initial_timer
    (field24, rand%30) clamped 79; wand/buld/expl/lock/suck ->
    rand reduced %40/%60/%20/%20/%60 respectively; spin/nest ->
    rand%60 / rand%80 (slice 172, init bodies @0x4352f4/@0x43545c).
    Other behaviours (hunt/atck/heal/grab/ambu/weap/lure)
    -> 0 UNVERIFIED (init timers not yet wired)."""
    if name == "null":
        return 80
    if name == "grow":
        return assets.grow_initial_timer(grow_field24, rand_raw % 30)
    if name == "wand":
        return assets.wand_init_timer(rand_raw % 40)
    if name == "buld":
        return assets.buld_init_timer(rand_raw % 60)
    if name == "expl":
        return assets.expl_init_timer(rand_raw % 20)
    if name == "lock":
        return assets.lock_init_timer(rand_raw % 20)
    if name == "suck":
        return assets.suck_init_timer(rand_raw % 60)
    if name == "spin":
        return assets.spin_init_timer(rand_raw % 60)
    if name == "nest":
        return assets.nest_init_timer(rand_raw % 80)
    return 0


def assign_rosters(level: Level, patr_by_id: dict, mind_by_id: dict,
                   rand_fn=None, grow_field24: int = 0) -> None:
    """Assign behaviour rosters to spawned entities (ctor template
    selection @0x4141e4 via assets.mind_template_for): patr f0==1
    -> lply word@68 mind template, else template 2. Roster slots
    become behaviour records (name, timer, '', '', 0, '', 0);
    timer via init_timer(name, rand_fn(), grow_field24) —
    rand_fn defaults to deterministic 0. Entities with unknown
    patr template keep empty behaviours."""
    if rand_fn is None:
        rand_fn = lambda: 0  # noqa: E731
    for ent in level.entities:
        patr = patr_by_id.get(ent.template)
        if patr is None:
            continue
        sel = assets.mind_template_for(patr.f0, ent.mind_template)
        roster = []
        for name in mind_by_id.get(sel, []):
            if not name:
                continue
            b = assets.mind_behaviour(name)
            if b is None:
                continue  # dispatcher cascade fall-through: not registered
            if b[1] and ent.template != 11:
                continue  # queen-only behaviours (spin/nest) ungated
            roster.append((name, init_timer(name, rand_fn(), grow_field24),
                           "", "", 0, "", 0))
        ent.behaviours = roster


def run_fn_b(level: Level, rand_fn=None) -> None:
    """Run modelled fn_b timer steps for every behaviour node
    (dispatch walkers slice 42 call fn_b per node per tick).
    Wired behaviours: grow (progress/stage/field24 payload
    state, rand%10 seam), wand (countdown state), buld (pop/
    limit payload seams, defaults pop3c=0 limits=inf), expl
    (kind increments), heal (alive/found/dist payload seams,
    defaults alive/not-found), lock (in_range/target payload
    seams), hunt (countdown/target payload state; node timer
    untouched by the countdown block), suck (cur44/payload4
    state + energy/state seams), atck (wait/dist/range payload
    seams, tail step only), lure (energy/flag8 payload state),
    weap (counter/target payload seams), ambu (phase/flag10
    payload seams), grab (route/stage payload seams), nest/spin
    (queen-gate stubs, bodies unmodelled).
    Others unchanged
    (stated). Updates record timers in place."""
    if rand_fn is None:
        rand_fn = lambda: 0  # noqa: E731
    for ent in level.entities:
        for i, rec in enumerate(ent.behaviours):
            name, timer = rec[0], rec[1]
            new_timer = timer
            if name == "grow":
                st = ent.payload_state.setdefault(
                    "grow", {"progress": 0, "stage": 1, "field24": 0})
                _ev, prog, new_timer = assets.grow_progress_step(
                    ent.template, st.get("stage", 1), st.get("progress", 0),
                    st.get("field24", 0), timer, rand_fn() % 10)
                st["progress"] = prog
            elif name == "wand":
                st = ent.payload_state.setdefault("wand", {"countdown": 0})
                new_timer, cd = assets.wand_fn_b_step(
                    ent.template, timer, st.get("countdown", 0))
                st["countdown"] = cd
            elif name == "buld":
                st = ent.payload_state.setdefault("buld", {})
                new_timer = assets.buld_fn_b_step(
                    ent.template, st.get("pop3c", 0),
                    st.get("limit48", 999999), st.get("limit20", 999999), timer)
            elif name == "expl":
                new_timer = assets.expl_fn_b_step(ent.template, timer)
            elif name == "heal":
                st = ent.payload_state.setdefault("heal", {})
                outcome = assets.heal_fn_b_timer(
                    st.get("alive", True), st.get("found", False),
                    st.get("dist", 999))
                if outcome is not None:
                    new_timer = outcome
            elif name == "hunt":
                st = ent.payload_state.setdefault(
                    "hunt", {"countdown": 0, "target": 0})
                new_cd, cleared = assets.hunt_countdown_step(
                    ent.template, st.get("countdown", 0))
                st["countdown"] = new_cd
                if cleared:
                    st["target"] = 0
            elif name == "suck":
                st = ent.payload_state.setdefault("suck", {})
                new_timer, new_cur44, new_p4 = assets.suck_fn_b_step(
                    ent.template, timer, st.get("state_nonzero", False),
                    st.get("cur44", 0), st.get("energy", 0),
                    st.get("payload4", 0), rand_fn() % 20, rand_fn() % 60,
                    st.get("check4370b0", 0), st.get("found", 0))
                st["cur44"] = new_cur44
                st["payload4"] = new_p4
            elif name == "atck":
                st = ent.payload_state.setdefault("atck", {})
                eff = assets.atck_effective_range(
                    ent.template, st.get("dist", 999), st.get("range_param", 210))
                new_timer, new_wait = assets.atck_timer_add(
                    st.get("wait", 0), eff)
                st["wait"] = new_wait
            elif name == "lure":
                st = ent.payload_state.setdefault("lure", {})
                outcome, new_flag8, new_energy = assets.lure_fn_b_outcome(
                    ent.template, st.get("busy", 0), st.get("check416510", 0),
                    st.get("dist", 999), st.get("energy", 0),
                    st.get("check417dd0", 0), st.get("flag8", 0),
                    rand_fn() % 8)
                if outcome is not None:
                    new_timer = outcome
                st["flag8"] = new_flag8
                st["energy"] = new_energy
            elif name == "weap":
                st = ent.payload_state.setdefault("weap", {})
                w_timer, w_counter, w_p4 = assets.weap_fn_b_step(
                    st.get("in_range", 0), st.get("counter", 0),
                    st.get("current", 0), st.get("owner_eq", True),
                    st.get("found", 0), st.get("val", 0),
                    st.get("best", 0), st.get("sqdist", 999))
                st["counter"] = w_counter
                if w_p4 is not None:
                    st["payload4"] = w_p4
                if w_timer is not None:
                    new_timer = w_timer
            elif name == "ambu":
                st = ent.payload_state.setdefault("ambu", {})
                new_timer, new_pp, new_f10 = assets.ambu_fn_b_step(
                    ent.template, timer, st.get("global_phase", 0),
                    st.get("payload_phase", 0), st.get("flag10", 0),
                    rand_fn() % 20, st.get("helper436334", 0))
                st["payload_phase"] = new_pp
                st["flag10"] = new_f10
            elif name == "grab":
                st = ent.payload_state.setdefault("grab", {})
                route = assets.grab_fn_b_head(
                    ent.template, st.get("in_range", 0), st.get("state", 0))
                st["route"] = route
                if route == "timer0":
                    new_timer = 0
                elif route == "occupied":
                    clearing = assets.grab_clearing_path(
                        st.get("busy", 0), st.get("check415424", 0),
                        bool(st.get("slot8", 0)), st.get("check425d74", 0))
                    new_timer = 0 if clearing else 180
                else:  # scan: stage pick only, timer untouched
                    st["stage"] = assets.grab_stage_pick(
                        bool(st.get("cur40_less", False)), rand_fn() % 4)
            elif name == "spin":
                st = ent.payload_state.setdefault("spin", {})
                new_timer, new_w4, hunt = assets.spin_fn_b_step(
                    st.get("check415380", 0), st.get("check416b98", 0),
                    st.get("word4", 0), st.get("g38", 0),
                    st.get("cmp4175bc", 0), st.get("g04", 0),
                    st.get("g50", 0), st.get("g08", 0), timer)
                st["word4"] = new_w4
                st["hunt_fired"] = hunt
            elif name == "nest":
                st = ent.payload_state.setdefault("nest", {})
                new_timer = assets.nest_fn_b_step(
                    st.get("kind416d0c", ent.template),
                    st.get("payload4", 0), timer)
            elif name == "lock":
                st = ent.payload_state.setdefault("lock", {})
                new_timer, _has = assets.lock_fn_b_step(
                    st.get("in_range", 0), st.get("target", 0), timer,
                    rand_fn() % 20)
            if new_timer != timer:
                ent.behaviours[i] = (rec[0], new_timer) + rec[2:]


def tick(level: Level, run_behaviours: bool = False, rand_fn=None) -> list:
    """Advance one tick: per entity, actuate the signed-max-timer
    behaviour (assets.mind_best_actuation, slice 42). Returns
    [(entity_name, behaviour)] for entities with behaviours.
    With run_behaviours, modelled fn_b steps run first
    (run_fn_b); default off preserves slice-126 pins."""
    level.tick_count += 1
    if run_behaviours:
        run_fn_b(level, rand_fn)
    actuations = []
    for ent in level.entities:
        best = assets.mind_best_actuation(
            [(b[0], b[1]) for b in ent.behaviours])
        if best is not None:
            actuations.append((ent.name, best))
            _actuate(ent, best, rand_fn)
    return actuations


def _actuate(ent: Entity, best: str, rand_fn=None) -> None:
    """Issue orders for the actuated behaviour where modelled
    (slice 148: heal/lure/suck fn_a heads). Flags modelled 1
    (append) UNVERIFIED per-fn; param_b 0. Heal: order 0x13
    ecx=1. Lure: order 0x14 ecx=rand%4+1. Suck: order 0x10 +
    timer := -60 reset. Busy seams via payload_state."""
    if rand_fn is None:
        rand_fn = lambda: 0  # noqa: E731
    if best == "heal":
        st = ent.payload_state.setdefault("heal", {})
        for code in assets.heal_actuation(st.get("busy40f2c0", 0)):
            issue_order(ent, code, 0, 1, None, flags=1)
    elif best == "lure":
        st = ent.payload_state.setdefault("lure", {})
        codes, ecx = assets.lure_actuation(st.get("busy", 0), rand_fn() % 4)
        for code in codes:
            issue_order(ent, code, 0, ecx, None, flags=1)
    elif best == "hunt":
        st = ent.payload_state.setdefault("hunt", {})
        for code in assets.hunt_actuation(
                st.get("state416a58", 0), st.get("busy", 0),
                bool(st.get("retargeted", False)), bool(st.get("changed", False))):
            issue_order(ent, code, 0, 0, None, flags=1)
    elif best == "atck":
        st = ent.payload_state.setdefault("atck", {})
        codes, new_wait, flag = assets.atck_actuation_head(
            st.get("busy40f2c0", 0), st.get("wait", 0), st.get("state416a58", 0))
        st["wait"] = new_wait
        for code in codes:
            issue_order(ent, code, 0, 0, None, flags=1)
        if flag:
            gate = assets.atck_attack_gate(
                st.get("range_now", 999), st.get("last_range", 0),
                st.get("counter", 0))
            st["gate"] = gate
            if gate == "attack":
                pulse, code6 = assets.atck_attack_orders(st.get("dist", 999))
                st["pulse"] = pulse
                issue_order(ent, code6, 0, 0, None, flags=1)
            else:
                seek_orders, new_counter = assets.atck_seek_step(
                    st.get("counter", 0), bool(st.get("candidate_found", False)),
                    bool(st.get("armed", True)))
                st["counter"] = new_counter
                for code in seek_orders:
                    issue_order(ent, code, 0, 0, None, flags=1)
    elif best == "weap":
        st = ent.payload_state.setdefault("weap", {})
        codes, stack_arg, w_timer, counter_reset = assets.weap_actuation(
            st.get("current", 0) != 0, bool(st.get("owner_eq", True)),
            st.get("edi", 0), st.get("busy40f2c0", 0))
        for j, code in enumerate(codes):
            # path B first order7 targets edi (param_b=edi); others 0
            pb = st.get("edi", 0) if (j == 0 and code == 7 and not counter_reset) else 0
            issue_order(ent, code, pb, stack_arg if code == 5 else 0, None, flags=1)
        if counter_reset:
            st["counter"] = 0
        if w_timer is not None:
            for i, rec in enumerate(ent.behaviours):
                if rec[0] == "weap":
                    ent.behaviours[i] = (rec[0], w_timer) + rec[2:]
                    break
    elif best == "ambu":
        st = ent.payload_state.setdefault("ambu", {})
        route = assets.ambu_actuation_head(
            ent.template, st.get("busy", 0), st.get("helper436334", 0),
            st.get("list_count", 0))
        codes, new_timer = assets.ambu_fn_a_body(
            route, bool(st.get("pick_found", False)), rand_fn() % 20)
        for code in codes:
            issue_order(ent, code, 0, 0, None, flags=1)
        for i, rec in enumerate(ent.behaviours):
            if rec[0] == "ambu":
                ent.behaviours[i] = (rec[0], new_timer) + rec[2:]
                break
    elif best == "grab":
        st = ent.payload_state.setdefault("grab", {})
        codes, cleared, _resets, timer_zeroed = assets.grab_fn_a_body(
            st.get("busy", 0), bool(st.get("cur30_zero", False)),
            st.get("state", 0), st.get("check415424", 0), st.get("stage", 0),
            st.get("search425f00", 0), bool(st.get("point410160", False)),
            st.get("payload_c_after", 0), st.get("busy_tail", 0))
        st["last_cleared"] = sorted(cleared)
        for code in codes:
            issue_order(ent, code, 0, 0, None, flags=1)
        if timer_zeroed:
            for i, rec in enumerate(ent.behaviours):
                if rec[0] == "grab":
                    ent.behaviours[i] = (rec[0], 0) + rec[2:]
                    break
    elif best == "lock":
        st = ent.payload_state.setdefault("lock", {})
        codes, new_timer = assets.lock_actuation(
            st.get("in_range", 0), st.get("busy", 0),
            st.get("action425f74", 0), rand_fn() % 20)
        for code in codes:
            issue_order(ent, code, 0, 0, None, flags=1)
        if new_timer is not None:
            for i, rec in enumerate(ent.behaviours):
                if rec[0] == "lock":
                    ent.behaviours[i] = (rec[0], new_timer) + rec[2:]
                    break
    elif best == "wand":
        st = ent.payload_state.setdefault("wand", {})
        codes, ecx6, ecx15, new_cd, branch = assets.wand_actuation(
            st.get("busy", 0), st.get("countdown", 0), rand_fn() % 10,
            bool(st.get("branch_found", False)), st.get("dx", 0),
            st.get("dy", 0), rand_fn(), st.get("check41725c", 0),
            st.get("check435e90", 0), st.get("val411690", 0))
        st["countdown"] = new_cd
        st["branch"] = branch
        for code in codes:
            pc = ecx6 if code == 6 else (ecx15 if code == 0xF else 0)
            issue_order(ent, code, 0, pc, None, flags=1)
    elif best == "grow":
        st = ent.payload_state.setdefault("grow", {})
        next_kind, nc76, nc7a = assets.grow_actuation(
            ent.template, st.get("counter76", 0), st.get("counter7a", 0),
            st.get("scorer_result", 7))
        st["counter76"] = nc76
        st["counter7a"] = nc7a
        if next_kind is not None:
            ent.template = next_kind
            new_timer = assets.grow_rearm_timer(rand_fn() % 10)
            for i, rec in enumerate(ent.behaviours):
                if rec[0] == "grow":
                    ent.behaviours[i] = (rec[0], new_timer) + rec[2:]
                    break
    elif best == "buld":
        st = ent.payload_state.setdefault("buld", {})
        eligible = assets.buld_eligible(
            ent.template, st.get("pop3c", 0), st.get("limit48", 999999),
            st.get("limit20", 999999))
        codes, new_timer = assets.buld_actuation(
            st.get("busy", 0), eligible, bool(st.get("pos_eq3", False)),
            bool(st.get("site_found", False)))
        for code in codes:
            issue_order(ent, code, 0, 0, None, flags=1)
        if new_timer is not None:
            for i, rec in enumerate(ent.behaviours):
                if rec[0] == "buld":
                    ent.behaviours[i] = (rec[0], new_timer) + rec[2:]
                    break
    elif best == "expl":
        st = ent.payload_state.setdefault("expl", {})
        route, head_timer = assets.expl_actuation_head(
            ent.template, rand_fn() % 2, st.get("busy", 0))
        new_timer = head_timer
        if route == "proceed":
            codes, ecx15, body_timer = assets.expl_fn_a_body(
                st.get("busy", 0), st.get("list_count", 0),
                bool(st.get("pick_found", False)), st.get("check41725c", 0),
                st.get("check435e90", 0), st.get("val411690", 0),
                rand_fn() % 20)
            for code in codes:
                issue_order(ent, code, 0, ecx15 if code == 0xF else 0, None, flags=1)
            new_timer = body_timer
        if new_timer is not None:
            for i, rec in enumerate(ent.behaviours):
                if rec[0] == "expl":
                    ent.behaviours[i] = (rec[0], new_timer) + rec[2:]
                    break
    elif best == "spin":
        st = ent.payload_state.setdefault("spin", {})
        codes, tz, g38n, sreset = assets.spin_fn_a_body(
            st.get("check40f2c0", 0), st.get("cmp4175bc", 0),
            st.get("g04", 0), st.get("g50", 0), st.get("g08", 0))
        for code in codes:
            issue_order(ent, code, 0, 0, None, flags=0)
        if g38n is not None:
            st["g38"] = g38n
        st["spin_reset"] = sreset
        if tz:
            for i, rec in enumerate(ent.behaviours):
                if rec[0] == "spin":
                    ent.behaviours[i] = (rec[0], 0) + rec[2:]
                    break
    elif best == "nest":
        st = ent.payload_state.setdefault("nest", {})
        codes, new_p4, tz = assets.nest_fn_a_body(
            st.get("cmp4175bc", 0), st.get("g04", 0),
            st.get("g50", 0), st.get("g08", 0),
            st.get("check41672c", 0))
        st["payload4"] = new_p4
        for code in codes:
            issue_order(ent, code, 0, 0, None, flags=0)
        if tz:
            for i, rec in enumerate(ent.behaviours):
                if rec[0] == "nest":
                    ent.behaviours[i] = (rec[0], 0) + rec[2:]
                    break
    elif best == "suck":
        st = ent.payload_state.setdefault("suck", {})
        codes, new_timer = assets.suck_actuation(
            st.get("busy", 0), st.get("payload4", 0))
        for code in codes:
            issue_order(ent, code, 0, 0, None, flags=1)
        if new_timer is not None:
            for i, rec in enumerate(ent.behaviours):
                if rec[0] == "suck":
                    ent.behaviours[i] = (rec[0], new_timer) + rec[2:]
                    break


def issue_order(ent: Entity, order: int, param_b: int = 0, param_c: int = 0,
                point=None, flags: int = 0, alloc_ok: bool = True) -> tuple:
    """Issue an order via assets.order_issue (FUN_40bcb4 semantics,
    slice 48): dedup vs head node (unless flags&2), clear queue
    unless flags&1, wake iff count_after_insert==1 or flags&4.
    Mutates ent.orders accordingly; returns the order_issue tuple
    (result, cleared, wake, point_copied)."""
    first = ent.orders[0][:3] if ent.orders else None
    point_equal = (point is not None and ent.orders
                   and point == ent.orders[0][3])
    count_after = (0 if not (flags & 1) else len(ent.orders)) + 1
    result = assets.order_issue(
        len(ent.orders), first, order, param_b, param_c,
        point is not None, flags, point_equal, alloc_ok, count_after)
    ret, cleared, _wake, _copied = result
    if ret == 0 and not cleared:
        return result  # dedup no-op: queue untouched
    if cleared:
        ent.orders = []
        ent.phases = []
    if ret == 1:
        ent.orders.append((order, param_b, param_c, point))
        ent.phases.append([0, 0])
    return result


def process_orders(level: Level) -> list:
    """Report head-order dispatch per entity with a non-empty queue:
    (entity_name, order, handler_addr) via assets.order_handler
    (FUN_40bf70 JT, slice 49). Per-order init/execute phase state
    is not simulated yet (UNVERIFIED in engine; gates modelled in
    assets per-order helpers)."""
    events = []
    for ent in level.entities:
        if ent.orders:
            order = ent.orders[0][0]
            events.append((ent.name, order, assets.order_handler(order)))
    return events


def click_issue(ent: Entity, mode: int, target120: int, d6: int,
                check41d010_ax: int, check41cc20_ax: int, check41d028_ax: int,
                check41d1b4_ax: int, bx: int, dist40f850: int, dist2_mode3: int,
                w74: int, de: int, w10a: int):
    """Player-click issuance (FUN_416eb0 decisions via
    assets.colonist_click_order, slice 73) into the entity order
    queue. None decision -> no queue change, returns None. Else
    issues with flags=4 (binary always flags=4; clears queue,
    wakes) and param_b=[unit+0x120] for modes 1/3 else 0
    (mode2 xor ebx @0x416eff). param_c=0 and arg1 point=0 at all
    four FUN_40bcb4 call sites (ecx=0, push $0 then push $4;
    slice-129 falsifier objdump-verified). Returns the
    issue_order result tuple."""
    code = assets.colonist_click_order(
        mode, target120, d6, check41d010_ax, check41cc20_ax,
        check41d028_ax, check41d1b4_ax, bx, dist40f850, dist2_mode3,
        w74, de, w10a)
    if code is None:
        return None
    param_b = target120 if mode in (1, 3) else 0
    return issue_order(ent, code, param_b, 0, None, flags=4)


def click_at_pixel(level: Level, ent: Entity, px: int, py: int, mode: int,
                   scale: int = 4, target120: int = None, d6: int = 0,
                   check41d010_ax: int = 0, check41cc20_ax: int = 0,
                   check41d028_ax: int = 0, check41d1b4_ax: int = 0,
                   bx: int = 0, w74: int = 0, de: int = 0, w10a: int = 0,
                   dist40f850: int = None, dist2_mode3: int = None) -> tuple:
    """Pick-at-pixel click issuance (slice 166): convert window
    pixel to a grid cell (pixel_to_grid), pick the LAST entity
    in level order at that cell other than ent itself (the
    render-order topmost; the full FUN_405b78/FUN_4179e0 pick
    chain with its masks is NOT wired here — UNVERIFIED), then
    delegate to click_issue. Returns (target_index, result) or
    (None, None) when no other entity stands at the cell.
    Seams default to 0 and pass through; target120 defaults to
    target_index+1 (synthetic nonzero stand-in for the binary
    [unit+0x120] handle, which our entities lack); dist seams
    default to the grid squared distance ent->target (binary
    FUN_40f850 units UNVERIFIED; overridable)."""
    gx, gy = pixel_to_grid(px, py, scale=scale)
    target_idx = None
    for i, cand in enumerate(level.entities):
        if cand is not ent and cand.grid_x == gx and cand.grid_y == gy:
            target_idx = i
    if target_idx is None:
        return (None, None)
    tgt = level.entities[target_idx]
    if target120 is None:
        target120 = target_idx + 1
    if dist40f850 is None:
        dist40f850 = ((tgt.grid_x - ent.grid_x) ** 2 +
                      (tgt.grid_y - ent.grid_y) ** 2)
    if dist2_mode3 is None:
        dist2_mode3 = dist40f850
    result = click_issue(ent, mode, target120, d6, check41d010_ax,
                         check41cc20_ax, check41d028_ax, check41d1b4_ax,
                         bx, dist40f850, dist2_mode3, w74, de, w10a)
    return (target_idx, result)


def pick_at_cell(level: Level, gx: int, gy: int, exclude=None,
                 mask45_word: int = 0, mask40_word: int = 0,
                 mode4609ac: int = 0) -> tuple:
    """Pick-fill scan (FUN_4179e0 via assets.pick_fill_scan) over
    entities standing at (gx,gy) (slice 173). Candidate fields
    derive from the Entity: obj = index+1 stand-in handle,
    kind_cc = template, dist417b38 = 0 at-cell; the remaining
    fields come from ent.payload_state["pick"] seams (defaults
    e6=1, w74=0, e2=0, w116=0, d10e=0, c41f3c0_ax=0,
    c415694_ax=1, dist417b38=0). `exclude` (an Entity) is skipped.
    Returns (buf0_best_dist, target_index_or_None); empty cell
    -> (0x7fffffff, None). Scan ties keep the FIRST candidate
    (strict < in pick_fill_scan)."""
    cands = []
    for i, cand_ent in enumerate(level.entities):
        if cand_ent is exclude:
            continue
        if cand_ent.grid_x != gx or cand_ent.grid_y != gy:
            continue
        st = cand_ent.payload_state.get("pick", {})
        cands.append(assets.PickCandidate(
            obj=i + 1, kind_cc=cand_ent.template,
            e6=st.get("e6", 1), w74=st.get("w74", 0),
            e2=st.get("e2", 0), w116=st.get("w116", 0),
            d10e=st.get("d10e", 0), c41f3c0_ax=st.get("c41f3c0_ax", 0),
            c415694_ax=st.get("c415694_ax", 1),
            dist417b38=st.get("dist417b38", 0)))
    buf0, best_obj = assets.pick_fill_scan(cands, mask45_word,
                                           mask40_word, mode4609ac)
    return (buf0, (best_obj - 1) if best_obj else None)


def resolve_pick(mode: int, buf0: int, picked: bool, **seams) -> tuple:
    """FUN_405b78 resolution for a pick_at_cell result (slice 173):
    mask = assets.UI_PICK_MASKS[mode] (mode outside 0..3 ->
    ValueError). Seam defaults (all overridable via kwargs):
    pred_a/pred_b/pred_c=False, hit41672c_nonzero=picked,
    buf0_after20/buf0_after10=0x7fffffff with hit20/hit10=False
    (refill blocks never override), id10_nonzero=False,
    lookup_nonzero=False, c4112a4_nonzero=False,
    c4112ac_nonzero=True, c4231e4_nonzero=False. Returns
    assets.pick_resolve's (pick_ok, fill_offset_or_None)."""
    if not 0 <= mode <= 3:
        raise ValueError("mode must be 0..3")
    kw = dict(pred_a=False, pred_b=False, pred_c=False,
              hit41672c_nonzero=picked,
              buf0_after20=0x7FFFFFFF, hit20_nonzero=False,
              buf0_after10=0x7FFFFFFF, hit10_nonzero=False,
              id10_nonzero=False, lookup_nonzero=False,
              c4112a4_nonzero=False, c4112ac_nonzero=True,
              c4231e4_nonzero=False)
    kw.update(seams)
    return assets.pick_resolve(assets.UI_PICK_MASKS[mode], buf0, **kw)


def ui_click_at_pixel(level: Level, ent: Entity, px: int, py: int,
                      flags: int, mode: int, scale: int = 4,
                      mask45_word: int = 0, mask40_word: int = 0,
                      mode4609ac: int = 0, exclude_self: bool = True,
                      sel4661f0: int = 0, edi: int = 0, f11c: int = 0,
                      f120: int = 0, c41f348_ax: int = 0,
                      c415430_ax: int = 0, c416cd4_ax: int = 0,
                      c4173a4_ax: int = 0, c425720_ax: int = 0,
                      resolve_seams: dict = None) -> tuple:
    """Full modelled click chain for one window pixel (slice 173):
    pixel_to_grid -> pick_at_cell (excluding ent when
    exclude_self) -> resolve_pick -> assets.ui_click_handler.
    The handler's f114/f118 fields carry the picked handle
    (target_index+1) when the pick resolves and 0 otherwise
    (exact out-struct field mapping UNVERIFIED — wiring
    assumption documented here). Returns (action, detail,
    ecx_param, target_index_or_None) from ui_click_handler
    plus the picked index."""
    gx, gy = pixel_to_grid(px, py, scale=scale)
    buf0, target_idx = pick_at_cell(
        level, gx, gy, exclude=(ent if exclude_self else None),
        mask45_word=mask45_word, mask40_word=mask40_word,
        mode4609ac=mode4609ac)
    pick_ok, _fill = resolve_pick(mode, buf0, target_idx is not None,
                                  **(resolve_seams or {}))
    handle = (target_idx + 1) if (pick_ok and target_idx is not None) else 0
    action, detail, ecx = assets.ui_click_handler(
        flags, sel4661f0, edi, mode, pick_ok, handle, handle, f11c, f120,
        c41f348_ax, c415430_ax, c416cd4_ax, c4173a4_ax, c425720_ax)
    return (action, detail, ecx, target_idx)


def parse_sdl_event_line(line: str):
    """Parse one flushed stdout event line from engine_sdl.c
    (slice 165 format): "event mouse X Y BUTTON" ->
    ("mouse", x, y, button); "event key KEYSYM" ->
    ("key", sym). Anything else (frame lines, banners,
    malformed numbers) -> None."""
    parts = line.split()
    try:
        if len(parts) == 5 and parts[0] == "event" and parts[1] == "mouse":
            return ("mouse", int(parts[2]), int(parts[3]), int(parts[4]))
        if len(parts) == 3 and parts[0] == "event" and parts[1] == "key":
            return ("key", int(parts[2]))
    except ValueError:
        return None
    return None


def apply_ui_order(ent: Entity, res: tuple):
    """Feed a ui_click_at_pixel result back into issuance
    (slice 175): only ("order", code, ecx, ...) results issue;
    the handler's ecx_param (1 or 4) is passed as issue_order
    flags (wiring assumption — FUN_40bcb4 marshalling at the
    FUN_427af0 order5/order8 sites is UNVERIFIED), param_b=0,
    param_c=0, point=None. Returns the issue_order tuple, or
    None when res is not an order action."""
    if not res or res[0] != "order":
        return None
    return issue_order(ent, res[1], 0, 0, None, flags=res[2])


def handle_sdl_event(level: Level, ent: Entity, line: str, flags: int = 1,
                     mode: int = 0, scale: int = 4, apply_order: bool = False,
                     **ui_kw):
    """Route one engine_sdl.c event line (slice 174): left mouse
    press (button 1) -> ui_click_at_pixel result tuple; other
    buttons -> ("ignored", button); key -> ("key", sym);
    unparsable line -> None. Extra kwargs pass to
    ui_click_at_pixel. With apply_order=True, an "order" result
    is additionally issued via apply_ui_order and the return
    gains a fifth element (the issue_order tuple or None)."""
    ev = parse_sdl_event_line(line)
    if ev is None:
        return None
    if ev[0] == "key":
        return ("key", ev[1])
    _kind, x, y, button = ev
    if button != 1:
        return ("ignored", button)
    res = ui_click_at_pixel(level, ent, x, y, flags=flags, mode=mode,
                            scale=scale, **ui_kw)
    if apply_order:
        return res + (apply_ui_order(ent, res),)
    return res


def pump_session_events(lines, level: Level, ent: Entity, flags: int = 1,
                        mode: int = 0, scale: int = 4,
                        apply_order: bool = True, **ui_kw) -> list:
    """Consume a batch of engine_sdl.c stdout lines collected
    mid-session (slice 179): non-event lines (presented/banner)
    are skipped; each event line routes through
    handle_sdl_event (apply_order forwarded) and non-None
    results are collected in order. This is the input half of
    a bidirectional session driver: read lines until the
    presented marker, pump them, then feed the next spec."""
    results = []
    for line in lines:
        if parse_sdl_event_line(line) is None:
            continue
        r = handle_sdl_event(level, ent, line, flags=flags, mode=mode,
                             scale=scale, apply_order=apply_order, **ui_kw)
        if r is not None:
            results.append(r)
    return results


def compute_move_step(ent: Entity) -> tuple:
    """Movement step FUN_40db98 via the modelled head+tail helpers
    (slice 163). World-state seams live in
    ent.payload_state["move"] (created when absent):
    head: path20/check410a08/path20_recheck/unit_w4c/eq41672c_2c
    (defaults 0/0/0/0/False); tail (only when head proceeds):
    struct_eq_pathfirst (default True), path20_after_nonzero,
    newpath_first_eq_struct, struct_eq_2c_mid, list30stat1_nonzero,
    pathlist_gt1, check4105ac_ax, point_eq_dd93_ax, e210_result,
    check40e098_ax, list30stat2_nonzero, unit78_val,
    check40e098_2_ax, check40e314_ax, check40e3f4_ax,
    list30stat2b_nonzero,
    e314_out_nonzero (defaults False/0). Writes ent.move_step_ax,
    records st["head_word6"] and (on the tail path) st["tail"].
    Returns (ret_ax, word6_set_by_step)."""
    st = ent.payload_state.setdefault("move", {})
    ret, head_w6, proceed = assets.move_step_head(
        st.get("path20", 0), st.get("check410a08", 0),
        st.get("path20_recheck", 0), st.get("unit_w4c", 0),
        bool(st.get("eq41672c_2c", False)))
    st["head_word6"] = head_w6
    if not proceed:
        ent.move_step_ax = ret
        return (ret, head_w6)
    tail = assets.move_step_tail(
        bool(st.get("struct_eq_pathfirst", True)),
        bool(st.get("path20_after_nonzero", False)),
        bool(st.get("newpath_first_eq_struct", False)),
        bool(st.get("struct_eq_2c_mid", False)),
        bool(st.get("list30stat1_nonzero", False)),
        bool(st.get("pathlist_gt1", False)),
        st.get("check4105ac_ax", 0), st.get("point_eq_dd93_ax", 0),
        st.get("e210_result", 0), st.get("check40e098_ax", 0),
        bool(st.get("list30stat2_nonzero", False)),
        st.get("unit78_val", 0), st.get("check40e098_2_ax", 0),
        st.get("check40e314_ax", 0), st.get("check40e3f4_ax", 0),
        bool(st.get("list30stat2b_nonzero", False)),
        bool(st.get("e314_out_nonzero", False)))
    st["tail"] = tail
    ent.move_step_ax = tail[0]
    return (tail[0], head_w6 or tail[1])


def step_along_path(ent: Entity) -> bool:
    """Advance ent one node along its caller-supplied path
    (slice 176): payload_state["move"]["path"] is a list of
    (grid_x, grid_y) nodes (the FUN_410a08 pathfind result in
    the binary; here a seam list consumed head-first). Pops the
    head node into ent.grid_x/grid_y, increments
    st["step_count"], returns True. Empty/absent path -> False,
    position unchanged. Malformed head entry -> ValueError
    (list left intact)."""
    st = ent.payload_state.setdefault("move", {})
    path = st.get("path") or []
    if not path:
        return False
    node = path[0]
    if not (isinstance(node, (tuple, list)) and len(node) == 2 and
            all(isinstance(v, int) for v in node)):
        raise ValueError(f"bad path node: {node!r}")
    path.pop(0)
    ent.grid_x, ent.grid_y = int(node[0]), int(node[1])
    st["step_count"] = st.get("step_count", 0) + 1
    return True


def cell_walkable(level: Level, gx: int, gy: int,
                  door_radius: int = 16) -> bool:
    """Grid cell walkable if in bounds and its centre pixel
    (assets.grid_to_pixel) lies inside at least one room
    polygon, OR within door_radius px of a door point
    (level.doors, slice 180 — doorway cells in walls between
    rooms; door_radius is a seam parameter in px, default 16,
    <0 -> ValueError). Elevators/graph links of the binary
    FUN_410a08 search are NOT modelled."""
    if door_radius < 0:
        raise ValueError("door_radius must be non-negative")
    if not (0 <= gx < level.grid_w and 0 <= gy < level.grid_h):
        return False
    pt = assets.grid_to_pixel(gx, gy)
    if any(assets.point_in_polygon(pt, room.points)
           for room in level.rooms):
        return True
    r2 = door_radius * door_radius
    return any((pt[0] - d.x) ** 2 + (pt[1] - d.y) ** 2 <= r2
               for d in level.doors)


def elevator_links(level: Level) -> dict:
    """Bidirectional stop-cell links per elevator (slice 182):
    consecutive stops link both ways; a stop's cell is
    (x//16, y//8) from its pixel point. Later elevators win a
    shared cell (dict assignment)."""
    links = {}
    for ev in level.elevators:
        cells = [(s.x // 16, s.y // 8) for s in ev.stops]
        for a, b in zip(cells, cells[1:]):
            links[a] = b
            links[b] = a
    return links


def find_path(level: Level, start: tuple, goal: tuple,
              door_radius: int = 16):
    """A* over walkable cells (4-neighbourhood, Manhattan
    heuristic, deterministic neighbour order). Returns the
    node list EXCLUDING start, INCLUDING goal (consumable by
    step_along_path), [] when start == goal, or None when
    start/goal is unwalkable or no path exists."""
    import heapq
    start = (int(start[0]), int(start[1]))
    goal = (int(goal[0]), int(goal[1]))
    if start == goal:
        return []
    cache: dict = {}

    def walkable(cell):
        if cell not in cache:
            cache[cell] = cell_walkable(level, cell[0], cell[1],
                                        door_radius=door_radius)
        return cache[cell]

    if not walkable(start) or not walkable(goal):
        return None
    links = elevator_links(level)

    def heur(c):
        return abs(c[0] - goal[0]) + abs(c[1] - goal[1])

    counter = 0
    open_heap = [(heur(start), 0, counter, start)]
    gscore = {start: 0}
    came: dict = {start: None}
    while open_heap:
        _f, g, _n, cur = heapq.heappop(open_heap)
        if g > gscore.get(cur, 1 << 62):
            continue
        if cur == goal:
            path = []
            node = cur
            while node != start:
                path.append(node)
                node = came[node]
            path.reverse()
            return path
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nb = (cur[0] + dx, cur[1] + dy)
            if not walkable(nb):
                continue
            ng = g + 1
            if ng < gscore.get(nb, 1 << 62):
                gscore[nb] = ng
                came[nb] = cur
                counter += 1
                heapq.heappush(open_heap, (ng + heur(nb), ng, counter, nb))
        link = links.get(cur)
        if link is not None and walkable(link):
            # elevator edge: one path node (slice 182 seam;
            # Manhattan heuristic can overestimate across the
            # jump, so length-optimality is not guaranteed)
            ng = g + 1
            if ng < gscore.get(link, 1 << 62):
                gscore[link] = ng
                came[link] = cur
                counter += 1
                heapq.heappush(open_heap,
                               (ng + heur(link), ng, counter, link))
    return None


def plan_move(level: Level, ent: Entity, goal: tuple,
              door_radius: int = 16) -> bool:
    """Plan a path for ent to goal cell and store it as the
    step_along_path seam list (slice 177). Returns True on
    success (payload_state["move"]["path"] replaced); False
    when unreachable (existing payload untouched). Does not
    issue any order — callers issue order 6 and advance."""
    path = find_path(level, (ent.grid_x, ent.grid_y), goal,
                     door_radius=door_radius)
    if path is None:
        return False
    st = ent.payload_state.setdefault("move", {})
    st["path"] = list(path)
    return True


def advance_orders(level: Level) -> list:
    """Advance head-order phases per entity (consumer pattern,
    slices 49/2001): gates via assets.order_phase_gates —
    init iff word4==0 (applies ORDER_INIT_WORDS unit98/9c stores
    for orders 1/2/3, then word4=1 tail), execute iff word6==0
    (reports ORDER_EXECUTE_CALLEES callee or None for inline
    orders). Completed heads (word6!=0) are popped first
    ('pop' events, FUN_40bf70 drain). Orders 6/0x14 completion
    wired via assets.order6_execute_done (template as kind —
    sgpl w124 5=Cocoon matches kind==5; move_step_ax/step_ax
    seams — computed from payload_state["move"] via
    compute_move_step when present (slice 163), else the manual
    fields; slice 176: with a "move" payload and ax!=0, one
    path node is consumed per execute via step_along_path):
    done sets word6=1 and the loop drains it in the
    same call. Other executors' completion NOT simulated yet.
    Returns [('init'|'execute'|'pop', name, order, detail)] events."""
    events = []
    for ent in level.entities:
        while ent.orders:
            # consumer drain (FUN_40bf70 head loop): pop completed
            # heads (word6!=0) before dispatching the next head
            while ent.orders and ent.phases[0][1] != 0:
                done_node = ent.orders.pop(0)
                ent.phases.pop(0)
                events.append(('pop', ent.name, done_node[0]))
            if not ent.orders:
                break
            order = ent.orders[0][0]
            w4, w6 = ent.phases[0]
            do_init, do_execute = assets.order_phase_gates(w4, w6)
            if do_init:
                words = assets.ORDER_INIT_WORDS.get(order)
                if words is not None:
                    ent.unit98, ent.unit9c = words
                ent.phases[0][0] = 1
                events.append(('init', ent.name, order, words))
            completed = False
            if do_execute:
                events.append(('execute', ent.name, order,
                               assets.ORDER_EXECUTE_CALLEES.get(order)))
                if order in (6, 0x14):
                    if "move" in ent.payload_state:
                        # slice 163: modelled FUN_40db98 drives the
                        # seam; step-internal word6 completion also
                        # counts (binary sets node word+6 there).
                        st = ent.payload_state["move"]
                        if "step_ax" in st:
                            ent.step_ax = st["step_ax"]
                        ax, w6 = compute_move_step(ent)
                        if ax != 0:
                            # still in the movement machinery:
                            # advance one path node per execute
                            # (slice 176; FUN_40e098-step seam model)
                            step_along_path(ent)
                        done = w6 or assets.order6_execute_done(
                            ent.template, ax, ent.step_ax)
                    else:
                        # legacy manual seams (move_step_ax/step_ax)
                        done = assets.order6_execute_done(
                            ent.template, ent.move_step_ax, ent.step_ax)
                    if done:
                        ent.phases[0][1] = 1
                        completed = True
            if not completed:
                break
    return events


PARTY_MOVE_TIMER_MS = 10000  # FUN_443c5c timer cb 0x429da8 (slice 76)


def party_move(level: Level, ent: Entity, param_b: int = 0) -> list:
    """Party move (FUN_429cf4, slice 76): issue the three-point
    order-6 sequence (assets.party_move_sequence) to ent with
    flags=1 (append). Binary targets unit global [0x4661b8] (5th
    party spawn) with param_b=[0x4661c0] — a room-id global
    (single writer @0x42959a: FUN_410f40('RM37',0x49) result;
    slice-133 census, 26 refs mostly reads) — caller supplies
    via param_b, default 0. Registers the 10000ms timer
    (FUN_443c5c cb 0x429da8 -> [0x4661a0]) into level.timers
    (firing not simulated yet). Returns the three result tuples."""
    results = []
    for (order, x, y) in assets.party_move_sequence():
        results.append(issue_order(ent, order, param_b, 0, (x, y), flags=1))
    level.timers.append((PARTY_MOVE_TIMER_MS, 0x429DA8))
    return results


PARTY_NAMES = ["John", "Penelope", "Vincent", "Darla", "Wayne"]
# verified C-strings in Ei.exe DGROUP at template_va+10 per spawn
# (fileoffs 0x5f4be/0x5f506/0x5f54e/0x5f596/0x5f5de, slice 134 probe)


def spawn_party(level: Level, space_found: bool, party_found: bool,
                param_b: int = 0) -> tuple[bool, list]:
    """Party spawner (FUN_429540, slice 77) via
    assets.party_spawner_sequence. Aborts (True, []) iff
    not space_found or party_found. Else creates the 5 named
    party members (PARTY_NAMES at template+10 strings),
    seeds each entity grid from its first order-6 target
    (spawn placement FUN_4165c0 untraced — UNVERIFIED),
    issues each spawn's order-6 points (flags=1,
    param_b=[0x4661c0] caller-supplied), appends to
    level.entities, registers the 3000ms timer
    (FUN_443c5c cb 0x429850; firing unsimulated).
    Template/job/tag/health of spawns untraced (0/""/"" )."""
    aborted, _preamble, spawns, _timer_ms = assets.party_spawner_sequence(
        space_found, party_found)
    if aborted:
        return (True, [])
    created = []
    for idx, (_tva, _gva, _y, points) in enumerate(spawns):
        gx, gy = points[0] if points else (0, 0)
        ent = Entity(name=PARTY_NAMES[idx], tag="", job="", template=0,
                     room="", grid_x=gx, grid_y=gy, health=0)
        for (x, y) in points:
            issue_order(ent, 6, param_b, 0, (x, y), flags=1)
        created.append(ent)
    level.entities.extend(created)
    level.timers.append((assets.PARTY_SPAWN_TIMER_MS, 0x429850))
    return (False, created)


ENTITY_CHARS = {5: 'C', 6: 'G', 7: 'W', 8: 'T', 9: 'H', 10: 'R', 11: 'Q'}


def entity_char(template: int) -> str:
    """ASCII marker per template id: alien kinds 5..11 letters,
    colonist templates (>=20, excl robots 34/35) 'c', else '?'."""
    if template in ENTITY_CHARS:
        return ENTITY_CHARS[template]
    if template in (34, 35):
        return 'R'
    if template >= 20:
        return 'c'
    return '?'


SDL_BG = (16, 16, 24)

ENTITY_COLORS = {5: (255, 128, 0), 6: (205, 205, 64), 7: (255, 64, 64),
                 8: (255, 64, 255), 9: (255, 255, 64), 10: (160, 160, 160),
                 11: (192, 0, 64)}


def entity_color(template: int) -> tuple:
    """RGB marker colour per template id (SDL sibling of
    entity_char): alien kinds 5..11 distinct, robots 34/35 grey,
    colonists (>=20) cyan, anything else white."""
    if template in ENTITY_COLORS:
        return ENTITY_COLORS[template]
    if template in (34, 35):
        return (160, 160, 160)
    if template >= 20:
        return (64, 255, 255)
    return (255, 255, 255)


def _decode_sseq_frame(blk, data, palette, seq, frame_pos: int = 0) -> tuple:
    """Frame event at play-order position frame_pos (mod the
    event count) of a parsed sseq -> (w, h, RGBA rows); decode
    core shared by sprite_frame_rgba/sprite_placements."""
    frame_indices = [ev[1] for ev in seq.events if ev[0] == "frame"]
    if not frame_indices:
        raise ValueError("sseq has no frame events")
    c = assets.parse_cbmp(assets._payload(data, blk.entry("cbmp", seq.sheet_id)))
    _w, _h, rows, ch = assets.cbmp_to_png_bytes(c, palette)
    if ch == 3:  # RGB -> RGBA opaque (viewer parity)
        rows = [b"".join(r[i:i + 3] + b"\xff" for i in range(0, len(r), 3))
                for r in rows]
    fi = frame_indices[frame_pos % len(frame_indices)]
    cropped = [r[:seq.width * 4]
               for r in rows[fi * seq.height:(fi + 1) * seq.height]]
    if len(cropped) < seq.height:
        raise ValueError("sprite frame extends past sheet")
    return (seq.width, seq.height, cropped)


def sprite_frame_rgba(stdres_path, sseq_id: int, frame_pos: int = 0) -> tuple:
    """First frame of an sseq sprite sequence decoded to RGBA
    rows (slice 167, mirroring viewer._cbmp_rgba/build_scene):
    palette = Stdres pal0 id 100 (else first pal0); sheet cbmp
    via cbmp_to_png_bytes (plain RGB upgraded to opaque RGBA,
    rowtable RGBA with palette index 0 transparent); frames
    stack VERTICALLY in the sheet (frame fi = rows
    [fi*seq.height,(fi+1)*seq.height), cols [:seq.width*4]).
    Returns (seq.width, seq.height, cropped_rows)."""
    blk, data = blk0.parse_file(Path(stdres_path))
    pals = [e for e in blk.entries if e.type == "pal0"]
    if not pals:
        raise ValueError("no pal0 palette in Stdres")
    pal_entry = next((x for x in pals if x.id == 100), pals[0])
    palette = assets.parse_palette(assets._payload(data, pal_entry))
    seq = assets.parse_sseq(assets._payload(data, blk.entry("sseq", sseq_id)))
    return _decode_sseq_frame(blk, data, palette, seq, frame_pos=frame_pos)


def sprite_dump_bytes(w: int, h: int, rows: list) -> bytes:
    """Binary sprite dump consumed by engine_sdl.c `sprite`
    spec directives: header line f"{w} {h}\\n" then w*h RGBA
    bytes row-major. Validates shape (ValueError)."""
    if w <= 0 or h <= 0 or len(rows) != h or \
            any(len(r) != w * 4 for r in rows):
        raise ValueError("sprite rows do not match w/h RGBA shape")
    return f"{w} {h}\n".encode() + b"".join(rows)


def sprite_placements(level: Level, stdres_path) -> list:
    """Anchor-aware sprite placements for a level's entities
    (slice 168, viewer parity): per entity in level order, patr
    template by ent.template, sseq = spawn_sseq_id(patr.fields0,
    ent.role — slice 195; engine-random roles 8/9 use the
    deterministic variant-0 seam), frame decoded once per sseq
    (cached dump bytes), dst = grid_to_pixel(ent) - (anchor_x,
    anchor_y) in NATIVE map pixels. Returns [(dst_x, dst_y,
    sseq_id, dump_bytes)] for entities with a decodable sprite;
    entities without patr/sseq/frame are skipped."""
    blk, data = blk0.parse_file(Path(stdres_path))
    pals = [e for e in blk.entries if e.type == "pal0"]
    if not pals:
        raise ValueError("no pal0 palette in Stdres")
    pal_entry = next((x for x in pals if x.id == 100), pals[0])
    palette = assets.parse_palette(assets._payload(data, pal_entry))
    patr_by_id = {e.id: assets.parse_patr(assets._payload(data, e))
                  for e in blk.entries if e.type == "patr"}
    sseq_by_id = {e.id: assets.parse_sseq(assets._payload(data, e))
                  for e in blk.entries if e.type == "sseq"}
    cache: dict[int, bytes] = {}
    out = []
    for ent in level.entities:
        tmpl = patr_by_id.get(ent.template)
        if tmpl is None:
            continue
        sid = assets.spawn_sseq_id(tmpl.fields[0], ent.role)
        seq = sseq_by_id.get(sid)
        if seq is None:
            continue
        if sid not in cache:
            try:
                w, h, rows = _decode_sseq_frame(blk, data, palette, seq)
                cache[sid] = sprite_dump_bytes(w, h, rows)
            except (KeyError, ValueError, assets.AssetsError):
                continue
        px, py = assets.grid_to_pixel(ent.grid_x, ent.grid_y)
        out.append((px - seq.anchor_x, py - seq.anchor_y, sid, cache[sid]))
    return out


def animation_frame_index(delay_ms: int, elapsed_ms: int, n_frames: int) -> int:
    """Play-order frame index after elapsed_ms at a per-frame
    delay (viewer tick parity: advance every delay_ms, wrap).
    delay_ms must be > 0 (callers normalize seq.delay or 100,
    as the placements helpers do); elapsed_ms >= 0."""
    if n_frames <= 0:
        raise ValueError("n_frames must be positive")
    if delay_ms <= 0:
        raise ValueError("delay_ms must be positive")
    if elapsed_ms < 0:
        raise ValueError("elapsed_ms must be non-negative")
    return (elapsed_ms // delay_ms) % n_frames


def sprite_animation_placements(level: Level, stdres_path) -> list:
    """Like sprite_placements but carries EVERY frame event of
    each spawn's sseq (slice 169): returns [(dst_x, dst_y,
    sseq_id, delay_ms, [dump_bytes per play-order frame])]
    in level order, anchor placement identical to
    sprite_placements. delay_ms = seq.delay or 100 (viewer
    parity). Per-sid cache of decoded dumps; frames that fail
    to decode are dropped from that sequence's list; entities
    with no patr/sseq or no decodable frame are skipped."""
    blk, data = blk0.parse_file(Path(stdres_path))
    pals = [e for e in blk.entries if e.type == "pal0"]
    if not pals:
        raise ValueError("no pal0 palette in Stdres")
    pal_entry = next((x for x in pals if x.id == 100), pals[0])
    palette = assets.parse_palette(assets._payload(data, pal_entry))
    patr_by_id = {e.id: assets.parse_patr(assets._payload(data, e))
                  for e in blk.entries if e.type == "patr"}
    sseq_by_id = {e.id: assets.parse_sseq(assets._payload(data, e))
                  for e in blk.entries if e.type == "sseq"}
    cache: dict[int, tuple] = {}
    out = []
    for ent in level.entities:
        tmpl = patr_by_id.get(ent.template)
        if tmpl is None:
            continue
        sid = assets.spawn_sseq_id(tmpl.fields[0], ent.role)
        seq = sseq_by_id.get(sid)
        if seq is None:
            continue
        if sid not in cache:
            dumps = []
            n_events = len([ev for ev in seq.events if ev[0] == "frame"])
            for pos in range(n_events):
                try:
                    w, h, rows = _decode_sseq_frame(
                        blk, data, palette, seq, frame_pos=pos)
                    dumps.append(sprite_dump_bytes(w, h, rows))
                except (KeyError, ValueError, assets.AssetsError):
                    continue
            cache[sid] = (seq.delay or 100, dumps)
        delay_ms, dumps = cache[sid]
        if not dumps:
            continue
        px, py = assets.grid_to_pixel(ent.grid_x, ent.grid_y)
        out.append((px - seq.anchor_x, py - seq.anchor_y, sid,
                    delay_ms, dumps))
    return out


def blit_rgba(dst_rows: list, dw: int, dh: int, src_rows: list,
              sw: int, sh: int, dx: int, dy: int) -> list:
    """Blit RGBA src onto a copy of dst rows at (dx,dy), clipped
    to dst bounds (slice 183): pixels with alpha 0 are skipped
    (transparent), all others overwrite (no alpha blending).
    Returns new list[bytes]; inputs unmutated."""
    out = [bytearray(r) for r in dst_rows]
    for sy in range(sh):
        ty = dy + sy
        if not 0 <= ty < dh:
            continue
        srow = src_rows[sy]
        orow = out[ty]
        for sx in range(sw):
            tx = dx + sx
            if not 0 <= tx < dw:
                continue
            px = srow[sx * 4:sx * 4 + 4]
            if px[3] == 0:
                continue
            orow[tx * 4:tx * 4 + 4] = px
    return [bytes(r) for r in out]


def floor_with_roofs_dump(map_path, segment: int = 0) -> bytes:
    """Floor dump with roof sprites blitted (slices 183/184):
    each roof record's sprite_ids[segment] is decoded from
    the same map archive (plain RGB -> opaque RGBA, or
    rowtable RGBA) with the map palette and blitted at
    (roof.x, roof.y), clipped, alpha-0 skipped. Roofs whose
    selected sprite is missing/undecodable (or whose id list
    is shorter than segment+1) are skipped. Segments are
    same-size variants with different pixels (probed: Map1
    roof0 seg1 differs from seg0 in ~46k pixels); which
    segment the binary draws per roof state is UNVERIFIED,
    hence the explicit parameter (default 0). segment<0 ->
    ValueError."""
    if segment < 0:
        raise ValueError("segment must be non-negative")
    blk, data = blk0.parse_file(Path(map_path))
    w, h, rows, _rooms, roofs, blk2, data2, palette = _floor_rgba_rows(
        map_path, blk, data)
    cur = _blit_roofs(rows, w, h, roofs, blk2, data2, palette, segment)
    return sprite_dump_bytes(w, h, cur)


def _blit_roofs(cur, w, h, roofs, blk, data, palette, segment):
    """Blit each roof's sprite_ids[segment] at (x,y) in order
    (shared by floor_with_roofs_dump/combined_floor_dump)."""
    for roof in roofs:
        sid = assets.roof_sprite_id(roof, segment)
        if sid is None:
            continue
        try:
            ce = blk.entry("cbmp", sid)
            c = assets.parse_cbmp(assets._payload(data, ce))
            sw, sh, srows, ch = assets.cbmp_to_png_bytes(c, palette)
        except (KeyError, ValueError, assets.AssetsError):
            continue
        if ch == 3:  # RGB -> RGBA opaque
            srows = [b"".join(r[i:i + 3] + b"\xff"
                              for i in range(0, len(r), 3)) for r in srows]
        cur = blit_rgba(cur, w, h, srows, sw, sh, roof.x, roof.y)
    return cur


def floor_with_doors_dump(map_path, stdres_path,
                          elapsed_ms: int = 0) -> bytes:
    """Floor dump with door spawn sprites blitted (slices
    186/189/194): per door record with a spawn point (fields[0]
    1/2), the kind resolves kind -> Stdres pobj template ->
    word@+0x8c sprt id -> sseq (FUN_423658/FUN_423344 chain);
    the sseq display frame at elapsed_ms (0 = first) is
    blitted at spawn point minus seq anchor, clipped,
    alpha-0 skipped, in door file order. Unresolved
    kinds/sprites are skipped."""
    w, h, rows, _rooms, _roofs, blk, data, _pal = _floor_rgba_rows(map_path)
    doors = [assets.parse_door(assets._payload(data, e))
             for e in blk.entries if e.type == "door"]
    cur = _blit_doors(rows, w, h, doors, stdres_path, elapsed_ms)
    return sprite_dump_bytes(w, h, cur)


def _blit_doors(cur, w, h, doors, stdres_path, elapsed_ms: int = 0):
    """Blit door spawn sprites (shared by floor_with_doors_dump/
    combined_floor_dump; slices 186/189/194): kind resolves via
    the binary chain kind -> Stdres pobj template -> word@+0x8c
    sprt id -> sprt.sseq_id (FUN_423658 finds 'pobj' by kind id;
    FUN_423344 reads template+0x8c as its sprt lookup). The
    displayed frame is chosen from the sseq program's display
    frames at elapsed_ms (delay = seq.delay or 100, wrap via
    animation_frame_index; elapsed 0 = first display frame,
    preserving slices 186/189), blitted at spawn point MINUS
    seq anchor, per-(sseq,frame) cache; unresolved
    kinds/sprites skipped."""
    sblk, sdata = blk0.parse_file(Path(stdres_path))
    pobj_by_id = {e.id: assets.parse_pobj(assets._payload(sdata, e))
                  for e in sblk.entries if e.type == "pobj"}
    sprt_by_id = {e.id: assets.parse_sprt(assets._payload(sdata, e))
                  for e in sblk.entries if e.type == "sprt"}
    cache: dict = {}
    for door in doors:
        sp = assets.door_spawn_point(door)
        if sp is None:
            continue
        kind, px, py = sp
        tmpl = pobj_by_id.get(kind)
        if tmpl is None:
            continue
        sprt = sprt_by_id.get(tmpl.sprt_id)
        if sprt is None:
            continue
        sseq_id = sprt.sseq_id
        if sseq_id not in cache:
            try:
                seq = assets.parse_sseq(
                    assets._payload(sdata, sblk.entry("sseq", sseq_id)))
                frames = assets.sseq_display_frames(seq.events)
                cache[sseq_id] = (frames, seq.delay or 100,
                                  seq.anchor_x, seq.anchor_y)
            except (KeyError, ValueError, assets.AssetsError):
                cache[sseq_id] = None
        fr0 = cache[sseq_id]
        if fr0 is None:
            continue
        frames, delay, ax, ay = fr0
        if not frames:
            continue
        frame_pos = frames[animation_frame_index(delay, elapsed_ms,
                                                 len(frames))]
        fkey = (sseq_id, frame_pos)
        if fkey not in cache:
            try:
                sw, sh, srows = sprite_frame_rgba(stdres_path, sseq_id,
                                                  frame_pos)
                cache[fkey] = (sw, sh, srows, ax, ay)
            except (KeyError, ValueError, assets.AssetsError):
                cache[fkey] = None
        fr = cache[fkey]
        if fr is None:
            continue
        sw, sh, srows, ax, ay = fr
        cur = blit_rgba(cur, w, h, srows, sw, sh, px - ax, py - ay)
    return cur


def combined_floor_dump(map_path, stdres_path, segment: int = 0,
                        room_color: tuple = (255, 255, 0, 255),
                        elapsed_ms: int = 0) -> bytes:
    """One composed floor (slice 187): plain floor, then roof
    sprites (segment) UNDER door sprites, then room outlines
    on top (debug overlay last). segment<0 -> ValueError.
    elapsed_ms selects the door sprite frame (slice 194)."""
    if segment < 0:
        raise ValueError("segment must be non-negative")
    blk, data = blk0.parse_file(Path(map_path))
    w, h, rows, rooms, roofs, blk2, data2, palette = _floor_rgba_rows(
        map_path, blk, data)
    doors = [assets.parse_door(assets._payload(data2, e))
             for e in blk2.entries if e.type == "door"]
    cur = _blit_roofs(rows, w, h, roofs, blk2, data2, palette, segment)
    cur = _blit_doors(cur, w, h, doors, stdres_path, elapsed_ms)
    cur = overlay_room_outlines(cur, w, h, rooms, color=room_color)
    return sprite_dump_bytes(w, h, cur)


def animation_elapsed_ms(tick_count: int, ms_per_tick: int) -> int:
    """Virtual animation clock: elapsed_ms = tick_count *
    ms_per_tick. ms_per_tick is caller-supplied (the binary's
    tick duration is not modelled here — UNVERIFIED); both
    args must be non-negative / positive respectively."""
    if tick_count < 0:
        raise ValueError("tick_count must be non-negative")
    if ms_per_tick <= 0:
        raise ValueError("ms_per_tick must be positive")
    return tick_count * ms_per_tick


def select_animation_frame(entry: tuple, elapsed_ms: int) -> tuple:
    """Pick the dump for one sprite_animation_placements entry
    (dst_x, dst_y, sid, delay_ms, dumps) at elapsed_ms.
    Returns (frame_index, dump_bytes)."""
    _dst_x, _dst_y, _sid, delay_ms, dumps = entry
    idx = animation_frame_index(delay_ms, elapsed_ms, len(dumps))
    return (idx, dumps[idx])


def tick_animation_frames(level: Level, stdres_path, ticks: int,
                          ms_per_tick: int) -> list:
    """Drive the level through `ticks` engine ticks, snapshotting
    animation frames after each (slice 170): returns
    [(elapsed_ms, [(dst_x, dst_y, sid, dump_bytes), ...]), ...]
    where elapsed_ms = animation_elapsed_ms(level.tick_count,
    ms_per_tick) at snapshot time (so a pre-ticked level
    continues its clock) and each entity's frame is chosen by
    its own sequence delay. Placements are recomputed per tick,
    so template morphs from tick() are reflected."""
    if ticks < 0:
        raise ValueError("ticks must be non-negative")
    if ms_per_tick <= 0:
        raise ValueError("ms_per_tick must be positive")
    out = []
    for _ in range(ticks):
        tick(level)
        elapsed = animation_elapsed_ms(level.tick_count, ms_per_tick)
        frames = []
        for entry in sprite_animation_placements(level, stdres_path):
            _idx, dump = select_animation_frame(entry, elapsed)
            frames.append((entry[0], entry[1], entry[2], dump))
        out.append((elapsed, frames))
    return out


def _floor_rgba_rows(map_path, blk=None, data=None) -> tuple:
    """Decoded floor RGBA rows + parsed rooms/roofs (slices
    171/181/183, viewer build_scene parity): the map archive's
    plain cbmp matching mapd pixel dims (largest cbmp first),
    decoded with the map's first pal0 palette, RGB upgraded to
    opaque RGBA. Returns (w, h, rows, rooms, roofs, blk, data,
    palette); blk/data may be passed in to avoid re-parsing."""
    if blk is None:
        blk, data = blk0.parse_file(Path(map_path))
    try:
        md_entry = blk.entry("mapd", 0)
    except KeyError:
        raise ValueError(f"{map_path}: no mapd entry (not a map file?)")
    md = assets.parse_mapd(assets._payload(data, md_entry))
    pals = [e for e in blk.entries if e.type == "pal0"]
    if not pals:
        raise ValueError("no pal0 palette in map")
    palette = assets.parse_palette(assets._payload(data, pals[0]))
    rooms = [assets.parse_room(assets._payload(data, e))
             for e in blk.entries if e.type == "room"]
    roofs = [assets.parse_roof(assets._payload(data, e))
             for e in blk.entries if e.type == "roof"]
    floor = None
    for e in sorted((x for x in blk.entries if x.type == "cbmp"),
                    key=lambda x: -x.size):
        c = assets.parse_cbmp(assets._payload(data, e))
        if c.variant == "plain" and (c.width, c.height) == (md.width, md.height):
            floor = c
            break
    if floor is None:
        raise ValueError("no plain cbmp matching mapd pixel dims")
    w, h, rows, ch = assets.cbmp_to_png_bytes(floor, palette)
    if ch == 3:  # RGB -> RGBA opaque
        rows = [b"".join(r[i:i + 3] + b"\xff" for i in range(0, len(r), 3))
                for r in rows]
    return (w, h, rows, rooms, roofs, blk, data, palette)


def floor_dump_bytes(map_path) -> bytes:
    """Level floor image as an RGBA sprite dump (slice 171)."""
    w, h, rows, _r, _rf, _b, _d, _p = _floor_rgba_rows(map_path)
    return sprite_dump_bytes(w, h, rows)


def _line_points(x0: int, y0: int, x1: int, y1: int):
    """Integer Bresenham points from (x0,y0) to (x1,y1) inclusive."""
    dx = abs(x1 - x0)
    dy = -abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx + dy
    x, y = x0, y0
    while True:
        yield (x, y)
        if x == x1 and y == y1:
            return
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x += sx
        if e2 <= dx:
            err += dx
            y += sy


def overlay_room_outlines(rows: list, w: int, h: int, rooms: list,
                          color: tuple = (255, 255, 0, 255)) -> list:
    """Copy of RGBA rows with every room polygon outline drawn
    in color (slice 181): closed polygons (last->first edge
    included), Bresenham edges, out-of-bounds points clipped.
    Input rows are not mutated. color is an RGBA 4-tuple."""
    if len(color) != 4:
        raise ValueError("color must be an RGBA 4-tuple")
    out = [bytearray(r) for r in rows]
    cbytes = bytes(color)
    for room in rooms:
        pts = room.points
        for i in range(len(pts)):
            x0, y0 = pts[i]
            x1, y1 = pts[(i + 1) % len(pts)]
            for (x, y) in _line_points(x0, y0, x1, y1):
                if 0 <= x < w and 0 <= y < h:
                    out[y][x * 4:x * 4 + 4] = cbytes
    return [bytes(r) for r in out]


def floor_with_rooms_dump(map_path, color: tuple = (255, 255, 0, 255)) -> bytes:
    """Floor dump with room outlines overlaid (slice 181)."""
    w, h, rows, rooms, _rf, _b, _d, _p = _floor_rgba_rows(map_path)
    return sprite_dump_bytes(w, h, overlay_room_outlines(rows, w, h, rooms,
                                                         color=color))


def session_spec(level: Level, stdres_path, floor_path, dump_dir,
                 elapsed_ms: int, floor_dump: bytes = None) -> str:
    """One live-session frame spec for engine_sdl.c (slice 178):
    native-size header (grid_w*16 x grid_h*8 @1x, SDL_BG), the
    floor dump line, then one sprite directive per animation
    placement with the dump for elapsed_ms written to
    dump_dir/sprite_<i>_<sid>.rgba (i = placement index; the
    caller feeds specs sequentially — e.g. through a FIFO —
    synchronising on the C program's presented lines before
    rewriting). Movement/animation state comes from the level
    as-is; ticking/advancing is the caller's loop. With
    floor_dump bytes (slice 188: combined_floor_dump output),
    the floor is written to dump_dir/floor.rgba and that path
    used instead of floor_path."""
    dump_dir = Path(dump_dir)
    dump_dir.mkdir(parents=True, exist_ok=True)
    if floor_dump is not None:
        floor_path = dump_dir / "floor.rgba"
        floor_path.write_bytes(floor_dump)
    lines = [f"{level.grid_w * 16} {level.grid_h * 8} 1 "
             f"{SDL_BG[0]} {SDL_BG[1]} {SDL_BG[2]}",
             f"floor {floor_path} 0 0"]
    for i, entry in enumerate(
            sprite_animation_placements(level, stdres_path)):
        dst_x, dst_y, sid, _delay, _dumps = entry
        _idx, dump = select_animation_frame(entry, elapsed_ms)
        p = dump_dir / f"sprite_{i}_{sid}.rgba"
        p.write_bytes(dump)
        lines.append(f"sprite {p} {dst_x} {dst_y}")
    return "\n".join(lines) + "\n"


def sdl_spec(level: Level, scale: int = 4) -> str:
    """Text spec consumed by tools/engine_sdl.c (slice 162):
    header line "grid_w grid_h scale bg_r bg_g bg_b", then one
    "grid_x grid_y r g b" line per in-bounds entity in level
    order (the C side draws in file order, so later entities
    overwrite earlier ones at a shared cell, mirroring
    render_ascii; out-of-bounds entities are clipped here)."""
    lines = [f"{level.grid_w} {level.grid_h} {scale} "
             f"{SDL_BG[0]} {SDL_BG[1]} {SDL_BG[2]}"]
    for ent in level.entities:
        if 0 <= ent.grid_x < level.grid_w and 0 <= ent.grid_y < level.grid_h:
            r, g, b = entity_color(ent.template)
            lines.append(f"{ent.grid_x} {ent.grid_y} {r} {g} {b}")
    return "\n".join(lines) + "\n"


def pixel_to_grid(px: int, py: int, scale: int = 4) -> tuple:
    """Window pixel -> grid cell (inverse of the SDL spec draw:
    cell (gx,gy) covers pixels [gx*scale,(gx+1)*scale) x
    [gy*scale,(gy+1)*scale)). Python floor division, so
    negative pixels map to negative cells (clipped by
    callers). scale<=0 raises ValueError."""
    if scale <= 0:
        raise ValueError("scale must be positive")
    return (px // scale, py // scale)


def tick_specs(level: Level, ticks: int, scale: int = 4, **tick_kw) -> list:
    """Live-loop spec producer (slice 164): run tick(level,
    **tick_kw) `ticks` times, returning the sdl_spec snapshot
    taken AFTER each tick (so len(result) == ticks and the
    level is left ticked). Feeds engine_sdl.c frame-by-frame
    via a refreshed spec file/FIFO."""
    specs = []
    for _ in range(ticks):
        tick(level, **tick_kw)
        specs.append(sdl_spec(level, scale=scale))
    return specs


def render_ascii(level: Level) -> str:
    """Headless level view (slice 160): header line with title/
    grid/entity counts, then grid_h rows of grid_w cells ('.'
    empty, entity_char at entity grid positions; out-of-bounds
    entities clipped; later entities overwrite earlier)."""
    rows = [['.'] * level.grid_w for _ in range(level.grid_h)]
    for ent in level.entities:
        if 0 <= ent.grid_x < level.grid_w and 0 <= ent.grid_y < level.grid_h:
            rows[ent.grid_y][ent.grid_x] = entity_char(ent.template)
    header = (f"{level.title or '?'} {level.grid_w}x{level.grid_h} "
              f"entities={len(level.entities)} rooms={len(level.room_ids)}")
    return "\n".join([header] + ["".join(r) for r in rows])


def main(argv=None) -> int:
    root = Path(__file__).resolve().parent.parent / "Jogo original" / "Enemy Infestation"
    saves = sorted(set(root.glob("save*.res")) | set(root.glob("SAVE*.RES")))
    if not saves:
        print("no saves found")
        return 1
    level = load_save(saves[0])
    print(f"{Path(level.source).name}: {len(level.entities)} entities, "
          f"counts={level.counts}")
    for _ in range(3):
        acts = tick(level)
        print(f"tick {level.tick_count}: {len(acts)} actuations")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
