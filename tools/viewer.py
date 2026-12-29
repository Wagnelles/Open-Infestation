#!/usr/bin/env python3
"""Interactive scenario viewer for Enemy Infestation (slice 16).

Built entirely on the verified decoders in tools/assets.py + blk0.py:
floor bitmap (cbmp+pal0), room polygons, doors, map objects, and
scenario spawns (lply/lwea via grid_to_pixel). Pure scene building
(build_scene) is headless-testable; the tkinter GUI is a thin shell.

Usage:
  viewer.py MAP.res [--scen SCEN.res]
"""
from __future__ import annotations

import argparse
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assets  # noqa: E402
import blk0  # noqa: E402


@dataclass
class Spawn:
    kind: str                      # 'lply' | 'lwea'
    label: str
    x: int
    y: int
    room: str
    is_alien: bool = False         # engine kind: lply f46 in ALIEN_PATR_PORTRAITS (assets.is_alien_kind)
    sprite_a: int = 0              # lply portrait cbmp id (Stdres)
    f46: int = 0                   # lply patr template id @+46 (Stdres patr seek id)
    role: int = 0                  # lply role @+8 (sprite variant; engine randomizes roles 8/9)


@dataclass
class SpriteAnim:
    x: int                         # spawn pixel (anchor point)
    y: int
    anchor_x: int
    anchor_y: int
    frame_w: int
    frame_h: int
    delay_ms: int
    frame_indices: list[int]       # sheet frame numbers in play order (from sseq program frame events)
    sheet_rows: list[bytes]        # RGBA rows of the whole sheet
    sheet_id: int = 0              # cbmp sheet id (GUI frame-cache key)


@dataclass
class Scene:
    title: str
    width: int
    height: int
    floor_rows: list[bytes]        # RGB rows
    rooms: list[assets.Room]
    doors: list[assets.Door]
    lpobs: list[assets.Lpob]
    spawns: list[Spawn]
    sprites: list[SpriteAnim] = field(default_factory=list)


def _stdres_context(map_path: Path):
    """Parsed Stdres.res beside the map: (blk, data, palette, patr_by_id,
    sseq_by_id) or None when Stdres/palette is unavailable."""
    stdres = map_path.parent / "Stdres.res"
    if not stdres.exists():
        return None
    blk, data = blk0.parse_file(stdres)
    pals = [e for e in blk.entries if e.type == "pal0"]
    if not pals:
        return None
    pal_entry = next((x for x in pals if x.id == 100), pals[0])
    palette = assets.parse_palette(assets._payload(data, pal_entry))
    patr = {e.id: assets.parse_patr(assets._payload(data, e)) for e in blk.entries if e.type == "patr"}
    sseq = {e.id: assets.parse_sseq(assets._payload(data, e)) for e in blk.entries if e.type == "sseq"}
    return blk, data, palette, patr, sseq


def _cbmp_rgba(blk, data, palette, cache: dict, cbmp_id: int):
    """Decoded RGBA rows (rows, w, h) for a Stdres cbmp id, cached; None if absent."""
    if cbmp_id in cache:
        return cache[cbmp_id]
    try:
        ce = blk.entry("cbmp", cbmp_id)
    except KeyError:
        cache[cbmp_id] = None
        return None
    c = assets.parse_cbmp(assets._payload(data, ce))
    _w, _h, rows, ch = assets.cbmp_to_png_bytes(c, palette)
    if ch == 3:  # RGB -> RGBA opaque
        rows = [b"".join(r[i:i + 3] + b"\xff" for i in range(0, len(r), 3)) for r in rows]
    cache[cbmp_id] = (rows, c.width, c.height)
    return cache[cbmp_id]


def build_scene(map_path: Path, scen_path: Path | None = None) -> Scene:
    blk, data = blk0.parse_file(map_path)
    try:
        md_entry = blk.entry("mapd", 0)
    except KeyError:
        raise assets.AssetsError(f"{map_path}: no mapd entry (not a map file?)")
    md = assets.parse_mapd(assets._payload(data, md_entry))
    pals = [e for e in blk.entries if e.type == "pal0"]
    if not pals:
        raise assets.AssetsError(f"{map_path}: no pal0 palette")
    palette = assets.parse_palette(assets._payload(data, pals[0]))
    floor = None
    for e in sorted((x for x in blk.entries if x.type == "cbmp"), key=lambda x: -x.size):
        c = assets.parse_cbmp(assets._payload(data, e))
        if c.variant == "plain" and (c.width, c.height) == (md.width, md.height):
            floor = c
            break
    if floor is None:
        raise assets.AssetsError(f"{map_path}: no plain cbmp matching mapd {md.width}x{md.height}")
    w, h, rows, _ch = assets.cbmp_to_png_bytes(floor, palette)
    rooms = [assets.parse_room(assets._payload(data, e)) for e in blk.entries if e.type == "room"]
    doors = [assets.parse_door(assets._payload(data, e)) for e in blk.entries if e.type == "door"]
    lpobs = [assets.parse_lpob(assets._payload(data, e)) for e in blk.entries if e.type == "lpob"]
    spawns: list[Spawn] = []
    if scen_path is not None:
        sblk, sdata = blk0.parse_file(scen_path)
        for e in sblk.entries:
            if e.type == "lply":
                v = assets.parse_lply(assets._payload(sdata, e))
                x, y = assets.grid_to_pixel(v.grid_x, v.grid_y)
                # Species by engine kind: f46 patr id in {5,6,7,8,9,11} is
                # alien (ctor portrait-forcing switch 0x413c10); all other
                # patr kinds (incl. Robot f46=10) spawn animated sprites.
                is_alien = assets.is_alien_kind(v.f46)
                spawns.append(Spawn("lply", f"{v.name} ({v.tag})", x, y, v.room, is_alien, v.sprite_a, v.f46, v.role))
            elif e.type == "lwea":
                v = assets.parse_lwea(assets._payload(sdata, e))
                x, y = assets.grid_to_pixel(v.grid_x, v.grid_y)
                spawns.append(Spawn("lwea", v.template, x, y, v.room))
    sprites: list[SpriteAnim] = []
    if scen_path is not None:
        ctx = _stdres_context(map_path)
        if ctx is not None:
            sblk, sdata, spalette, patr_by_id, sseq_by_id = ctx
            sheet_cache: dict[int, object] = {}
            # Every lply kind (colonist, robot, alien) spawns through the
            # same ctor path with an initial animated sequence:
            # sseq id = 1000 + 8*patr.fields0 + variant(role; 8/9 randomized
            # by the engine, viewer uses 0). Aliens are not special-cased.
            for s in spawns:
                if s.kind != "lply":
                    continue
                tmpl = patr_by_id.get(s.f46)
                if tmpl is None:
                    continue
                seq = sseq_by_id.get(assets.spawn_sseq_id(tmpl.fields[0], s.role))
                if seq is None:
                    continue
                got = _cbmp_rgba(sblk, sdata, spalette, sheet_cache, seq.sheet_id)
                if got is None:
                    continue
                sheet_rows, _sw, _sh = got
                frame_indices = [ev[1] for ev in seq.events if ev[0] == "frame"]
                if not frame_indices:
                    continue
                sprites.append(SpriteAnim(x=s.x, y=s.y, anchor_x=seq.anchor_x, anchor_y=seq.anchor_y,
                                          frame_w=seq.width, frame_h=seq.height,
                                          delay_ms=seq.delay or 100,
                                          frame_indices=frame_indices, sheet_rows=sheet_rows,
                                          sheet_id=seq.sheet_id))
    return Scene(title=md.title, width=w, height=h, floor_rows=rows,
                 rooms=rooms, doors=doors, lpobs=lpobs, spawns=spawns, sprites=sprites)


def describe_at(scene: Scene, x: int, y: int) -> str:
    near = sorted(scene.spawns, key=lambda s: (s.x - x) ** 2 + (s.y - y) ** 2)
    if near and (near[0].x - x) ** 2 + (near[0].y - y) ** 2 <= 16 * 16:
        s = near[0]
        return f"{s.kind} {s.label} in {s.room} at ({s.x},{s.y})"
    for r in scene.rooms:
        if assets.point_in_polygon((x, y), r.points):
            return f"{r.room_id} {r.name}"
    for d in scene.doors:
        if abs(d.x - x) <= 8 and abs(d.y - y) <= 8:
            return f"door at ({d.x},{d.y})"
    return f"nothing at ({x},{y})"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("map", type=Path)
    ap.add_argument("--scen", type=Path, default=None)
    args = ap.parse_args(argv)
    try:
        scene = build_scene(args.map, args.scen)
    except (assets.AssetsError, blk0.Blk0Error, OSError, KeyError) as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1

    import tkinter as tk

    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
        tmp_png = tf.name
    assets.write_png(Path(tmp_png), scene.width, scene.height, scene.floor_rows, 3)

    root = tk.Tk()
    root.title(f"Enemy Infestation viewer — {scene.title} ({args.map.name})")
    frame = tk.Frame(root)
    frame.pack(fill="both", expand=True)
    canvas = tk.Canvas(frame, width=1100, height=700, bg="black")
    hbar = tk.Scrollbar(frame, orient="horizontal", command=canvas.xview)
    vbar = tk.Scrollbar(frame, orient="vertical", command=canvas.yview)
    canvas.configure(xscrollcommand=hbar.set, yscrollcommand=vbar.set)
    canvas.grid(row=0, column=0, sticky="nsew")
    vbar.grid(row=0, column=1, sticky="ns")
    hbar.grid(row=1, column=0, sticky="ew")
    frame.rowconfigure(0, weight=1)
    frame.columnconfigure(0, weight=1)
    img = tk.PhotoImage(file=tmp_png)
    canvas.create_image(0, 0, anchor="nw", image=img)
    canvas.configure(scrollregion=(0, 0, scene.width, scene.height))
    for r in scene.rooms:
        pts = [v for p in r.points for v in p]
        canvas.create_polygon(pts, outline="#ff00ff", fill="", width=1)
    for d in scene.doors:
        canvas.create_oval(d.x - 3, d.y - 3, d.x + 3, d.y + 3, outline="#ffff00", width=2)
    for o in scene.lpobs:
        canvas.create_oval(o.x - 2, o.y - 2, o.x + 2, o.y + 2, fill="#ff0000", outline="")
    for s in scene.spawns:
        color = "#00ff00" if s.kind == "lply" else "#00ffff"
        canvas.create_oval(s.x - 4, s.y - 4, s.x + 4, s.y + 4, fill=color, outline="")
    # Animated spawn sprites (per-class sequences; see spawn_sseq_id)
    sprite_items: list[tuple[int, list, int, list]] = []  # (item id, images, delay_ms, [frame_idx, elapsed_ms])
    frame_cache: dict[tuple[int, int], object] = {}  # (sheet_id, frame_index) -> PhotoImage
    for sp in scene.sprites:
        imgs = []
        for fi in sp.frame_indices:
            key = (sp.sheet_id, fi)
            if key not in frame_cache:
                frows = sp.sheet_rows[fi * sp.frame_h:(fi + 1) * sp.frame_h]
                frows = [r[:sp.frame_w * 4] for r in frows]
                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
                    assets.write_png(Path(tf.name), sp.frame_w, sp.frame_h, frows, 4)
                    frame_cache[key] = tk.PhotoImage(file=tf.name)
            imgs.append(frame_cache[key])
        if imgs:
            item = canvas.create_image(sp.x - sp.anchor_x, sp.y - sp.anchor_y,
                                       anchor="nw", image=imgs[0])
            sprite_items.append((item, imgs, sp.delay_ms, [0, 0]))

    def tick():
        # Per-sprite delays differ by kind (50/60/70 ms shipped): advance
        # each sprite's frame only when its own delay has elapsed.
        for item, imgs, delay, state in sprite_items:
            state[1] += 10
            if state[1] >= delay:
                state[1] -= delay
                state[0] = (state[0] + 1) % len(imgs)
                canvas.itemconfigure(item, image=imgs[state[0]])
        if sprite_items:
            root.after(10, tick)

    if sprite_items:
        root.after(10, tick)
    status = tk.Label(root, text=f"{scene.title}: {len(scene.rooms)} rooms, "
                                  f"{len(scene.doors)} doors, {len(scene.spawns)} spawns — click map to inspect",
                      anchor="w")
    status.pack(fill="x")

    def on_click(event):
        x = int(canvas.canvasx(event.x))
        y = int(canvas.canvasy(event.y))
        status.configure(text=describe_at(scene, x, y))

    canvas.bind("<Button-1>", on_click)
    canvas.xview_moveto(0.32)
    canvas.yview_moveto(0.30)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
