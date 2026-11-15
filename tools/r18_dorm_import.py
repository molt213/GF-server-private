#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R18: import the PC-captured dorm layout into the private-server player save.

Input  : D:\\claude\\gf\\.tmp\\r18_pc_dorm_capture.json
         {"rooms": {"<dorm>": [[furniture_id, x, y], ...], ...}}
Output : server/content/player/l1.json -> furniture_with_user_info

Rules enforced here (see the task's hard constraints):
  * every target room keeps exactly one 204 (floor, type=101) and one 207
    (wall, type=301) row at (0,0);
  * instance ids are unique, start at max(existing id, furniture_id_seq)+1,
    and furniture_id_seq is synced to the new maximum;
  * furniture_id must exist in data/stc/furniture.json (3107 rows);
  * coordinates must fit the room: dorm_floor_size=35,14 for floor layers,
    dorm_wall_size=35,23 for wall layers (301/302/303), footprint included;
  * invalid rows are dropped and reported, never written.

Modes:
  --dry      validate + print the plan, write nothing
  --apply    back up l1.json to l1.json.bak_r18_dorm, then write via
             state.mutate() (atomic replace + l1.changes.log)
  --restore  restore l1.json from l1.json.bak_r18_dorm via state.save()

All l1 writes go through server/state.py; handlers._refresh_dorm_meta() is
called inside the same mutation to recompute dorm_score_info / collection.
"""

import argparse
import hashlib
import json
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path

# Windows console / git-bash: keep Chinese output from dying on cp936.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:                                    # pragma: no cover
    pass

GF_DIR = Path(r"D:\claude\gf\gfserver")
SERVER_DIR = GF_DIR / "server"
CAPTURE = Path(r"D:\claude\gf\.tmp\r18_pc_dorm_capture.json")
L1_FILE = SERVER_DIR / "content" / "player" / "l1.json"
BACKUP = L1_FILE.with_name(L1_FILE.name + ".bak_r18_dorm")
FURNITURE_FILE = SERVER_DIR / "data" / "stc" / "furniture.json"

sys.path.insert(0, str(SERVER_DIR))
import state                                          # noqa: E402
import handlers                                       # noqa: E402

FLOOR_W, FLOOR_H = 35, 14      # game_config_info.dorm_floor_size
WALL_W, WALL_H = 35, 23        # game_config_info.dorm_wall_size
WALL_TYPES = {301, 302, 303}   # wall / wall-decor / wall-pattern layers
REQUIRED_FLOOR_ID = 204        # type=101
REQUIRED_WALL_ID = 207         # type=301

# ---------------------------------------------------------------------------
# Client-side asset gap found during the 2026-11-02 real-device check.
# These furniture pieces are valid in the server's 3107-row table, but the
# client's spine AB package is absent/corrupt in ResConfigLocal.  Placing them
# makes DormFurniturePieceController.InitSpine() -> StopAnim() throw
# NullReferenceException and DormController.LoadDorm() stays on the loading
# screen (logcat 11:39:19.558 / 11:37:23.821).  They are therefore written to
# the storage library (dorm="0", x=y=-1) instead of being placed: ownership is
# preserved, the room renders, and no row is deleted.
# Room 1: 20019 Booth + 20127 Fountain are named in the crashLog context; the
# other four are the remaining spine pieces in that room (bisected as a group
# because the client aborts the whole LoadDorm on the first failure).
# Rooms 2/3/5: the same spine group also appears there; quarantine per room.
# ---------------------------------------------------------------------------
CLIENT_ASSET_QUARANTINE = {
    "1": {
        20019: "2021SummerActivity_Booth spine AB missing (crashLog context)",
        20127: "202404Activity_fountain spine AB missing (crashLog context)",
        20000: "room-1 spine group; client NRE on InitSpine (bisected as group)",
        20168: "room-1 spine group; client NRE on InitSpine (bisected as group)",
        11602: "room-1 spine group; client NRE on InitSpine (bisected as group)",
        20176: "room-1 spine group; client NRE on InitSpine (bisected as group)",
    },
    "2": {20176: "same spine group as room 1"},
    "3": {2096: "2021Winter_Rolypoly spine; client NRE on InitSpine"},
    "5": {20019: "2021SummerActivity_Booth spine AB missing"},
}


def quarantine_reason(room, fid):
    return CLIENT_ASSET_QUARANTINE.get(str(room), {}).get(int(fid))


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_furniture():
    rows = json.loads(FURNITURE_FILE.read_text(encoding="utf-8"))
    by_id = {}
    for r in rows:
        by_id[int(r["id"])] = r
    return by_id


def as_int(value):
    if isinstance(value, bool):
        raise ValueError("bool")
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value.strip())
    raise ValueError("not an int: %r" % (value,))


def footprint(furn):
    """Return (w, h) from furniture.space ('w,h,...'); (1,1) when unparsable."""
    raw = str(furn.get("space") or "")
    parts = raw.split(",")
    try:
        w, h = int(parts[0]), int(parts[1])
        if w >= 1 and h >= 1:
            return w, h
    except (ValueError, IndexError):
        pass
    return 1, 1


def is_wall_type(ftype):
    return ftype in WALL_TYPES


def layer_name(ftype):
    if ftype == 101:
        return "floor"
    if ftype == 301:
        return "wall"
    if is_wall_type(ftype):
        return "wall-layer"
    return "floor-layer"


def room_supported(room, maxdorm, maxdorm_spare):
    """Normal rooms 1..maxdorm and spare rooms 101..maxdorm_spare.

    handlers._dorm_room_count() reads user_info.maxdorm (11 here, not the
    DORM_ROOMS=10 constant); _dorm_spare_ids() reads maxdorm_spare (106), so
    101..106 ARE supported even though DORM_ROOMS is 10.
    """
    try:
        n = int(room)
    except (TypeError, ValueError):
        return False
    if 1 <= n <= maxdorm:
        return True
    if 101 <= n <= maxdorm_spare:
        return True
    return False


def validate_capture(capture, furn_by_id, maxdorm, maxdorm_spare):
    """Return (kept_rows, drops, same_cell_groups, exact_dups).

    kept_rows: list of dicts {room, fid, x, y, type, deco_rate}
    drops:     list of (room, raw, reason)
    """
    kept = []
    drops = []
    seen_exact = {}
    exact_dups = []
    # room -> cell -> list of kept indices, used for same-cell reporting
    cell_map = defaultdict(lambda: defaultdict(list))

    rooms = capture.get("rooms")
    if not isinstance(rooms, dict):
        raise SystemExit("capture JSON has no 'rooms' object")

    for room_key, rows in rooms.items():
        room = str(room_key).strip()
        if not room_supported(room, maxdorm, maxdorm_spare):
            for raw in rows if isinstance(rows, list) else []:
                drops.append((room, raw, "room not supported by save model"))
            continue
        if not isinstance(rows, list):
            drops.append((room, rows, "room value is not a list"))
            continue
        for raw in rows:
            if not isinstance(raw, (list, tuple)) or len(raw) < 3:
                drops.append((room, raw, "malformed row (need [fid,x,y])"))
                continue
            try:
                fid = as_int(raw[0])
                x = as_int(raw[1])
                y = as_int(raw[2])
            except (TypeError, ValueError) as exc:
                drops.append((room, raw, "non-integer field: %s" % exc))
                continue
            furn = furn_by_id.get(fid)
            if furn is None:
                drops.append((room, raw,
                              "furniture_id %d not in 3107-row furniture.json" % fid))
                continue
            try:
                ftype = int(furn.get("type") or 0)
            except (TypeError, ValueError):
                ftype = 0
            if ftype <= 0:
                drops.append((room, raw, "furniture_id %d has no usable type" % fid))
                continue
            w, h = footprint(furn)
            if is_wall_type(ftype):
                max_w, max_h = WALL_W, WALL_H
            else:
                max_w, max_h = FLOOR_W, FLOOR_H
            if x < 0 or y < 0:
                drops.append((room, raw, "negative coordinate (%d,%d)" % (x, y)))
                continue
            if x + w > max_w or y + h > max_h:
                drops.append((room, raw,
                              "out of bounds: (%d,%d)+%dx%d exceeds %dx%d (%s)"
                              % (x, y, w, h, max_w, max_h, layer_name(ftype))))
                continue
            key = (room, fid, x, y)
            if key in seen_exact:
                exact_dups.append(key)
                drops.append((room, raw, "exact duplicate of an earlier row "
                                         "(room,fid,x,y)"))
                continue
            seen_exact[key] = True
            rec = {"room": room, "fid": fid, "x": x, "y": y,
                   "type": ftype, "deco_rate": int(furn.get("deco_rate") or 0)}
            cell_map[room][(x, y)].append(rec)
            kept.append(rec)

    # Same-cell groups: multiple layers may legitimately share a cell
    # (floor at 0,0 + wall at 0,0 + hanging decor). Same TYPE in one cell is a
    # real conflict: keep the higher deco_rate (tie -> first seen), drop rest.
    same_cell_groups = []
    same_layer_drops = []
    final_kept = []
    drop_keys = set()
    for room, cells in cell_map.items():
        for cell, recs in cells.items():
            if len(recs) < 2:
                continue
            types = [r["type"] for r in recs]
            same_cell_groups.append({
                "room": room, "cell": cell,
                "items": [(r["fid"], r["type"]) for r in recs],
                "same_layer": len(set(types)) != len(types),
            })
            by_type = defaultdict(list)
            for r in recs:
                by_type[r["type"]].append(r)
            for _t, group in by_type.items():
                if len(group) < 2:
                    continue
                winner = max(group, key=lambda r: (r["deco_rate"], -group.index(r)))
                for r in group:
                    if r is winner:
                        continue
                    drop_keys.add((room, r["fid"], r["x"], r["y"]))
                    same_layer_drops.append((room, r["fid"], r["x"], r["y"],
                                             r["type"], winner["fid"]))
    for rec in kept:
        if (rec["room"], rec["fid"], rec["x"], rec["y"]) in drop_keys:
            drops.append((rec["room"], [rec["fid"], rec["x"], rec["y"]],
                          "same-layer cell conflict; kept higher deco_rate"))
        else:
            final_kept.append(rec)
    return final_kept, drops, same_cell_groups, exact_dups, same_layer_drops


def scan_existing(d, target_rooms):
    """Inspect existing placed rows in target rooms.

    Returns per-room stats and the list of rows that will be moved to storage.
    Exactly one 204/207 row per target room is kept (first one); duplicates
    and every other row in the room are moved to dorm 0 / (-1,-1), because the
    capture is the authoritative layout for these rooms.
    """
    rows = d.get("furniture_with_user_info") or []
    per_room = {}
    move_to_storage = []
    keep = []
    repaired = []
    for room in sorted(target_rooms, key=lambda s: (len(s), s)):
        old = [r for r in rows if isinstance(r, dict) and str(r.get("dorm")) == room]
        kept_deco = {}
        for r in old:
            try:
                fid = int(r.get("furniture_id"))
            except (TypeError, ValueError):
                fid = -1
            if fid in (REQUIRED_FLOOR_ID, REQUIRED_WALL_ID) and fid not in kept_deco:
                try:
                    pos = (int(r.get("x")), int(r.get("y")))
                except (TypeError, ValueError):
                    pos = None
                if pos != (0, 0):
                    r["x"], r["y"] = 0, 0
                    repaired.append((room, fid, pos))
                kept_deco[fid] = r
                keep.append(r)
            else:
                move_to_storage.append(r)
        per_room[room] = {
            "existing": len(old),
            "kept_deco": sorted(kept_deco),
            "move_to_storage": len(old) - len(kept_deco),
        }
    return per_room, keep, move_to_storage, repaired


def room_layout_counter(rows, room):
    """(fid,x,y) multiset for one room, excluding the required 204/207 rows."""
    return Counter(
        (int(r["furniture_id"]), int(r["x"]), int(r["y"]))
        for r in rows
        if isinstance(r, dict) and str(r.get("dorm")) == str(room)
        and str(r.get("furniture_id")) not in
        (str(REQUIRED_FLOOR_ID), str(REQUIRED_WALL_ID)))


def build_plan(d, kept_rows, furn_by_id, maxdorm, maxdorm_spare):
    """Compute everything --apply would write, against the live l1 dict."""
    rows = d.get("furniture_with_user_info")
    if not isinstance(rows, list):
        raise SystemExit("l1.furniture_with_user_info is not a list")
    target_rooms = sorted({r["room"] for r in kept_rows},
                          key=lambda s: (len(s), int(s)))

    # Idempotency: a room whose non-204/207 layout already equals the capture
    # is left untouched (a rerun of --apply must not move/re-add everything).
    want_by_room = defaultdict(Counter)
    for rec in kept_rows:
        if quarantine_reason(rec["room"], rec["fid"]):
            continue
        want_by_room[rec["room"]][(rec["fid"], rec["x"], rec["y"])] += 1
    already_rooms = set()
    for room in target_rooms:
        have = room_layout_counter(rows, room)
        req = [r for r in rows if isinstance(r, dict)
               and str(r.get("dorm")) == str(room)
               and str(r.get("furniture_id")) in
               (str(REQUIRED_FLOOR_ID), str(REQUIRED_WALL_ID))]
        if have == want_by_room[room] and len(req) == 2:
            already_rooms.add(room)
    pending_rooms = [r for r in target_rooms if r not in already_rooms]

    existing_stats, keep_deco, move_to_storage, repaired = scan_existing(
        d, pending_rooms)

    used_ids = set()
    max_id = 0
    for r in rows:
        if not isinstance(r, dict):
            continue
        try:
            rid = int(str(r.get("id")))
        except (TypeError, ValueError):
            continue
        used_ids.add(rid)
        max_id = max(max_id, rid)
    try:
        seq = int(d.get("furniture_id_seq") or 0)
    except (TypeError, ValueError):
        seq = 0
    next_id = max(max_id, seq) + 1

    # Ensure the required floor/wall row exists (exactly one, at 0,0).
    missing_required = []
    for room in pending_rooms:
        have = {int(r.get("furniture_id"))
                for r in keep_deco if str(r.get("dorm")) == room}
        for fid in (REQUIRED_FLOOR_ID, REQUIRED_WALL_ID):
            if fid not in have:
                missing_required.append((room, fid))

    new_rows = []
    quarantined = []
    nid = next_id
    allocated = []
    # Missing 204/207 go BEFORE the captured rows so the captured room's own
    # wall/floor (e.g. 2044/2046) is processed later and wins on screen.
    for room, fid in missing_required:
        rec = {"id": str(nid), "dorm": room, "x": 0, "y": 0,
               "furniture_id": str(fid)}
        new_rows.append(rec)
        allocated.append((nid, room, fid, 0, 0))
        nid += 1
    for rec in kept_rows:
        if rec["room"] in already_rooms:
            continue
        why = quarantine_reason(rec["room"], rec["fid"])
        if why:
            row = {"id": str(nid), "dorm": "0", "x": -1, "y": -1,
                   "furniture_id": str(rec["fid"])}
            quarantined.append((nid, rec["room"], rec["fid"], why))
        else:
            row = {"id": str(nid), "dorm": rec["room"], "x": rec["x"],
                   "y": rec["y"], "furniture_id": str(rec["fid"])}
        new_rows.append(row)
        allocated.append((nid, rec["room"], rec["fid"], rec["x"], rec["y"]))
        nid += 1
    new_seq = allocated[-1][0] if allocated else max(max_id, seq)

    before_room_rows = Counter()
    for r in rows:
        if isinstance(r, dict):
            before_room_rows[str(r.get("dorm"))] += 1
    before_score = {room: handlers._dorm_score_rows(rows, room)
                    for room in target_rooms}
    # Remember where the rows came from before the in-memory relocation below.
    moved_info = [{"id": r.get("id"), "room": str(r.get("dorm")),
                   "fid": r.get("furniture_id"), "x": r.get("x"),
                   "y": r.get("y")} for r in move_to_storage]

    after_rows = list(rows)
    for r in move_to_storage:
        r["dorm"] = "0"
        r["x"], r["y"] = -1, -1
    after_rows.extend(new_rows)
    after_room_rows = Counter()
    for r in after_rows:
        if isinstance(r, dict):
            after_room_rows[str(r.get("dorm"))] += 1
    after_score = {room: handlers._dorm_score_rows(after_rows, room)
                   for room in target_rooms}
    return {
        "target_rooms": target_rooms,
        "already_rooms": already_rooms,
        "pending_rooms": pending_rooms,
        "want_by_room": want_by_room,
        "existing_stats": existing_stats,
        "repaired": repaired,
        "move_to_storage": move_to_storage,
        "moved_info": moved_info,
        "new_rows": new_rows,
        "quarantined": quarantined,
        "allocated": allocated,
        "missing_required": missing_required,
        "next_id": next_id,
        "new_seq": new_seq,
        "old_seq": seq,
        "old_max_id": max_id,
        "used_ids": used_ids,
        "before_room_rows": before_room_rows,
        "after_room_rows": after_room_rows,
        "before_score": before_score,
        "after_score": after_score,
        "total_before": len(rows),
        "total_after": len(after_rows),
    }


def print_validation(kept, drops, same_cell, exact_dups, same_layer_drops,
                     capture):
    total_capture = sum(len(v) for v in capture.get("rooms", {}).values()
                        if isinstance(v, list))
    print("capture: %d rooms / %d rows" % (len(capture.get("rooms", {})),
                                           total_capture))
    print("validated: kept %d, dropped %d" % (len(kept), len(drops)))
    if drops:
        print("drop reasons:")
        for reason, count in Counter(x[2] for x in drops).most_common():
            print("  - %d x %s" % (count, reason))
        print("dropped rows (room, raw, reason):")
        for room, raw, reason in drops:
            print("  room %-3s %-42s %s" % (room, json.dumps(raw)[:42], reason))
    else:
        print("drop reasons: none (0 rows dropped)")

    print("same-cell groups: %d (all multi-layer unless marked)" % len(same_cell))
    for g in same_cell:
        items = ", ".join("id%d/type%d" % (fid, t) for fid, t in g["items"])
        tag = "SAME-LAYER CONFLICT" if g["same_layer"] else "all kept (distinct layers)"
        print("  room %-3s cell %-8s %s -> %s"
              % (g["room"], "(%d,%d)" % g["cell"], items, tag))
    print("same-layer cell conflicts: %d" % len(same_layer_drops))
    for room, fid, x, y, ftype, winner in same_layer_drops:
        print("  room %s cell (%d,%d) type %d: dropped id%d, kept id%d"
              % (room, x, y, ftype, fid, winner))
    print("exact duplicate (room,fid,x,y) rows: %d" % len(exact_dups))
    for key in exact_dups:
        print("  %s" % (key,))


def print_plan(plan, kept_rows, capture_counts=None, drop_counts=None):
    capture_counts = capture_counts or {}
    drop_counts = drop_counts or {}
    print("\nper-room plan (kept includes rows quarantined to storage):")
    print("room  capture kept  drop  existing  keep204/207  ->storage  "
          "rows before->after   score before->after")
    kept_by_room = Counter(r["room"] for r in kept_rows)
    rooms = sorted(plan["target_rooms"], key=lambda s: (len(s), int(s)))
    for room in rooms:
        if room in plan.get("already_rooms", set()):
            ex = {"existing": 0, "kept_deco": [], "move_to_storage": 0}
            kept = 0
        else:
            ex = plan["existing_stats"].get(
                room, {"existing": 0, "kept_deco": [], "move_to_storage": 0})
            kept = kept_by_room.get(room, 0)
        before = plan["before_room_rows"].get(room, 0)
        after = plan["after_room_rows"].get(room, 0)
        print("%-4s  %-7d %-5d %-5d %-9d %-12s %-9d %-4d -> %-12d %d -> %d%s"
              % (room, capture_counts.get(room, kept), kept,
                 drop_counts.get(room, 0), ex["existing"],
                 "/".join(str(x) for x in ex["kept_deco"]) or "-",
                 ex["move_to_storage"], before, after,
                 plan["before_score"][room], plan["after_score"][room],
                 "  [already imported, skipped]" if room in
                 plan.get("already_rooms", set()) else ""))
    print("\ntotal rows: %d -> %d (+%d new)"
          % (plan["total_before"], plan["total_after"],
             len(plan["new_rows"])))
    print("new instance ids: %d..%d (%d rows)"
          % (plan["next_id"], plan["new_seq"], len(plan["new_rows"])))
    print("furniture_id_seq: %d -> %d" % (plan["old_seq"], plan["new_seq"]))
    if plan.get("repaired"):
        print("repaired required 204/207 rows to (0,0): %d" % len(plan["repaired"]))
        for room, fid, oldpos in plan["repaired"]:
            print("  room %s: %d %s -> (0,0)" % (room, fid, oldpos))
    print("quarantined to storage (client spine AB gap, not deleted): %d"
          % len(plan["quarantined"]))
    for nid, room, fid, why in plan["quarantined"]:
        print("  id %-5d room %-3s fid %-6d %s" % (nid, room, fid, why))
    print("missing required 204/207 rows: %d"
          % len(plan["missing_required"]))
    for room, fid in plan["missing_required"]:
        print("  room %s: add %d at (0,0)" % (room, fid))
    print("existing non-204/207 rows moved to storage (dorm=0,x=y=-1): %d"
          % len(plan["moved_info"]))
    for r in plan["moved_info"]:
        print("  id %-5s room %-3s fid %-6s at (%s,%s)"
              % (r["id"], r["room"], r["fid"], r["x"], r["y"]))
    # sanity: allocated ids are unique and do not collide with existing ids
    alloc_ids = [a[0] for a in plan["allocated"]]
    clashes = sorted(plan["used_ids"].intersection(alloc_ids))
    if clashes:
        print("!! ID CLASH with existing rows: %s" % clashes[:10])
    else:
        print("id check: %d allocated, 0 clashes with %d existing ids"
              % (len(alloc_ids), len(plan["used_ids"])))


def verify_saved(capture_kept, target_rooms):
    d = state.load()
    rows = d.get("furniture_with_user_info") or []
    problems = []
    ids = []
    for r in rows:
        try:
            ids.append(int(str(r.get("id"))))
        except (TypeError, ValueError):
            problems.append("non-numeric id: %r" % (r.get("id"),))
    if len(ids) != len(set(ids)):
        problems.append("duplicate instance ids")
    for room in target_rooms:
        room_rows = [r for r in rows if str(r.get("dorm")) == room]
        for fid in (REQUIRED_FLOOR_ID, REQUIRED_WALL_ID):
            hits = [r for r in room_rows if str(r.get("furniture_id")) == str(fid)]
            if len(hits) != 1:
                problems.append("room %s has %d rows of %d (need 1)"
                                % (room, len(hits), fid))
            elif (int(hits[0].get("x")), int(hits[0].get("y"))) != (0, 0):
                problems.append("room %s %d not at (0,0)" % (room, fid))
        got = room_layout_counter(rows, room)
        want = Counter((r["fid"], r["x"], r["y"]) for r in capture_kept
                       if r["room"] == room
                       and not quarantine_reason(r["room"], r["fid"]))
        if got != want:
            missing = want - got
            extra = got - want
            problems.append("room %s layout mismatch missing=%s extra=%s"
                            % (room, list(missing)[:5], list(extra)[:5]))
    for rec in capture_kept:
        why = quarantine_reason(rec["room"], rec["fid"])
        if not why:
            continue
        placed = [r for r in rows if str(r.get("dorm")) == str(rec["room"])
                  and str(r.get("furniture_id")) == str(rec["fid"])]
        stored = [r for r in rows if str(r.get("dorm")) == "0"
                  and str(r.get("furniture_id")) == str(rec["fid"])
                  and int(r.get("x")) == -1 and int(r.get("y")) == -1]
        if placed:
            problems.append("quarantined fid %d still placed in room %s"
                            % (rec["fid"], rec["room"]))
        if not stored:
            problems.append("quarantined fid %d not found in storage"
                            % rec["fid"])
    seq = int(d.get("furniture_id_seq") or 0)
    if ids and seq != max(ids):
        problems.append("furniture_id_seq=%d but max(id)=%d" % (seq, max(ids)))
    scores = d.get("dorm_score_info") or {}
    for room in target_rooms:
        if str(room) in scores:
            want = handlers._dorm_score_rows(rows, room)
            if int(scores[str(room)].get("score") or 0) != want:
                problems.append("dorm_score_info[%s]=%s but recomputed=%d"
                                % (room, scores[str(room)].get("score"), want))
    return d, rows, problems


def cmd_dry(furn_by_id):
    d = state.load()
    capture = json.loads(CAPTURE.read_text(encoding="utf-8"))
    maxdorm = handlers._dorm_room_count(d)
    try:
        maxdorm_spare = int(state.ui(d).get("maxdorm_spare") or 0)
    except (TypeError, ValueError):
        maxdorm_spare = 0
    kept, drops, same_cell, exact_dups, same_layer_drops = validate_capture(
        capture, furn_by_id, maxdorm, maxdorm_spare)
    print("== R18 dorm import : DRY RUN (nothing written) ==")
    print("capture file : %s  sha256=%s" % (CAPTURE, sha256(CAPTURE)))
    print("furniture    : %s  %d rows" % (FURNITURE_FILE, len(furn_by_id)))
    print("save         : %s  %d rows" % (L1_FILE, len(
        d.get("furniture_with_user_info") or [])))
    print("maxdorm=%d maxdorm_spare=%s -> supported rooms 1..%d, 101..%d"
          % (maxdorm, maxdorm_spare or "-", maxdorm, maxdorm_spare))
    print("note: DORM_ROOMS constant is 10, but _dorm_room_count() reads "
          "user_info.maxdorm=%d; spare 101..106 ARE handled by "
          "_dorm_spare_ids()/_ensure_spare_furniture(), so they are NOT filtered."
          % maxdorm)
    print("backup path  : %s (created only by --apply)" % BACKUP)
    print()
    print_validation(kept, drops, same_cell, exact_dups, same_layer_drops,
                     capture)
    plan = build_plan(d, kept, furn_by_id, maxdorm, maxdorm_spare)
    cap_counts = Counter(str(k) for k, v in capture["rooms"].items()
                         if isinstance(v, list) for _ in v)
    drop_counts = Counter(str(room) for room, _raw, _why in drops)
    print_plan(plan, kept, cap_counts, drop_counts)
    print("\nDRY RUN: 未写入 l1.json（无备份、无日志）")


def cmd_apply(furn_by_id):
    d0 = state.load()
    capture = json.loads(CAPTURE.read_text(encoding="utf-8"))
    maxdorm = handlers._dorm_room_count(d0)
    try:
        maxdorm_spare = int(state.ui(d0).get("maxdorm_spare") or 0)
    except (TypeError, ValueError):
        maxdorm_spare = 0
    kept, drops, same_cell, exact_dups, same_layer_drops = validate_capture(
        capture, furn_by_id, maxdorm, maxdorm_spare)
    if not kept:
        raise SystemExit("nothing valid to import; refusing to write")
    if drops:
        print("!! %d invalid rows dropped (not written):" % len(drops))
        for room, raw, reason in drops:
            print("   room %s %r -> %s" % (room, raw, reason))
    else:
        print("validation: 0 rows dropped")
    if same_layer_drops:
        print("!! %d same-layer conflicts resolved" % len(same_layer_drops))

    # ---- backup before any write -------------------------------------
    before_sha = sha256(L1_FILE)
    if BACKUP.exists():
        print("backup: %s already exists (kept; not overwritten)" % BACKUP)
        print("        backup sha256=%s" % sha256(BACKUP))
    else:
        shutil.copy2(L1_FILE, BACKUP)
        print("backup: %s created" % BACKUP)
        print("        l1 sha256=%s" % before_sha)
        print("        bak sha256=%s" % sha256(BACKUP))
    json.loads(BACKUP.read_text(encoding="utf-8"))     # must parse

    # ---- apply inside state.mutate (atomic write + change log) --------
    held = {}

    def apply(d):
        # Recompute the plan against the freshly loaded save so the write is
        # based on what is actually on disk at mutation time.
        nonlocal kept
        plan = build_plan(d, kept, furn_by_id, maxdorm, maxdorm_spare)
        for r in plan["move_to_storage"]:
            r["dorm"] = "0"
            r["x"], r["y"] = -1, -1
        d["furniture_with_user_info"].extend(plan["new_rows"])
        d["furniture_id_seq"] = plan["new_seq"]
        handlers._refresh_dorm_meta(d)
        held["plan"] = plan
        held["before"] = plan["before_score"]
        held["after"] = plan["after_score"]
        return len(plan["new_rows"])

    target_rooms = sorted({r["room"] for r in kept},
                          key=lambda s: (len(s), int(s)))
    n = state.mutate(apply, "r18_dorm_import --apply rooms=%d rows=%d"
                     % (len(target_rooms), len(kept)))
    plan = held["plan"]
    print("\n== APPLY done: %d new rows written ==" % n)
    cap_counts = Counter(str(k) for k, v in capture["rooms"].items()
                         if isinstance(v, list) for _ in v)
    drop_counts = Counter(str(room) for room, _raw, _why in drops)
    print_plan(plan, kept, cap_counts, drop_counts)
    after_sha = sha256(L1_FILE)
    print("l1 sha256: %s -> %s" % (before_sha, after_sha))
    print("change log: %s" % (SERVER_DIR / "content" / "player" /
                              "l1.changes.log"))

    # ---- post-write verification -------------------------------------
    d, rows, problems = verify_saved(kept, plan["target_rooms"])
    print("\npost-write verification:")
    print("  rows total           : %d" % len(rows))
    print("  target rooms         : %d" % len(plan["target_rooms"]))
    print("  max instance id      : %d" % max(int(r["id"]) for r in rows))
    print("  furniture_id_seq     : %s" % d.get("furniture_id_seq"))
    print("  dorm_score_info rooms: %d" % len(d.get("dorm_score_info") or {}))
    if problems:
        print("  RESULT: FAIL")
        for p in problems:
            print("   - %s" % p)
        raise SystemExit(1)
    print("  RESULT: PASS (unique ids, 204/207 present once at (0,0), "
          "layout matches capture, seq synced, scores recomputed)")


def cmd_restore():
    if not BACKUP.exists():
        raise SystemExit("no backup at %s" % BACKUP)
    bak = json.loads(BACKUP.read_text(encoding="utf-8"))
    cur_rows = len(state.load().get("furniture_with_user_info") or [])

    def apply(d):
        d.clear()
        d.update(bak)
        return True

    # state.mutate: same atomic L1_TMP.replace + l1.changes.log path as every
    # other write (the task requires all writes to go through it).
    state.mutate(apply, "r18_dorm_import --restore from %s" % BACKUP.name)
    d, rows, problems = verify_saved([], [])
    print("restored l1.json from %s" % BACKUP)
    print("  rows before restore: %d" % cur_rows)
    print("  rows after restore : %d" % len(rows))
    print("  sha256 l1          : %s" % sha256(L1_FILE))
    print("  sha256 backup      : %s" % sha256(BACKUP))
    if problems:
        print("  RESULT: FAIL")
        for p in problems:
            print("   - %s" % p)
        raise SystemExit(1)
    print("  RESULT: PASS")


def main(argv=None):
    ap = argparse.ArgumentParser(description="R18 dorm layout import")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--dry", action="store_true", help="validate and print plan")
    g.add_argument("--apply", action="store_true", help="backup then write")
    g.add_argument("--restore", action="store_true", help="restore from backup")
    args = ap.parse_args(argv)

    for path in (CAPTURE, L1_FILE, FURNITURE_FILE):
        if not path.exists():
            raise SystemExit("missing input: %s" % path)

    if args.restore:
        cmd_restore()
        return
    furn_by_id = load_furniture()
    if args.dry:
        cmd_dry(furn_by_id)
    else:
        cmd_apply(furn_by_id)


if __name__ == "__main__":
    main()
