"""Unified event on/off controller for local GF-server.

Manages:
  1. STC-backed events (5074 mission_event, 5233 normal_activity,
     5123 event_prize_level, 5043 theater_event, 5187 battlepass_reward,
     and catchdata.dat: carnival_info, bingo_info, game_config_info).
     Reads the immutable STC baseline and publishes activity generations under
     data/.event-stc; the APK/legacy ZIP, version and configuration are not rewritten.
  2. Runtime-only overlays (Index/index event_info buffs, returnback,
     first-mission unlock stubs) without mutating l1.json on disk.
"""
import copy
import datetime
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import struct
import sys
import threading
import time
import zipfile
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path

import state as _player_state
from event_stc_store import Store, VERSION

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE, "data")
CDN_DIR = os.path.join(DATA_DIR, "cdn")
CATALOG_FILE = os.path.join(DATA_DIR, "events_catalog.json")
STATE_FILE = _player_state._runtime_path(os.path.join(DATA_DIR, "events_state.json"))
MALL_FULL_FILE = os.path.join(DATA_DIR, "stc", "mall_info_full.json")
STC_ZIP = os.path.join(CDN_DIR, "stc_package.zip")
STC_ORIG_ZIP = os.path.join(CDN_DIR, "stc_package.orig.zip")
STC_VERSION_FILE = os.path.join(CDN_DIR, "stc_version.json")
STC_ORIG_VERSION_FILE = os.path.join(CDN_DIR, "stc_version.orig.json")
DEFAULT_DATA_VERSION = "b2e71f94c05d8a3f6d9c4a8e1f7b3d50"

CATCHDATA_KEY = b"c88d016d261eb80ce4d6e41a510d4048"
BJ_TZ = datetime.timezone(datetime.timedelta(hours=8))

EXPIRED_START = "2020-01-01 00:00:00"
EXPIRED_END = "2020-01-02 00:00:00"
EXPIRED_CLOSE = "2020-01-03 00:00:00"
EXPIRED_TS_START = 1577808000
EXPIRED_TS_END = 1577894400

_lock = threading.RLock()
_state_cache = (None, None)
_mall_full_cache = (None, None)


def default_state():
    return {
        "campaigns": {},
        "prizes": {},
        "carnival": 0,
        "bingo": "default",
        "theater": 0,
        "battlepass": "default",
        "returnback": "default",
        "buffs": {},
        "shops": {},
        "auto_shop": True,
    }


@lru_cache(maxsize=1)
def catalog():
    with open(CATALOG_FILE, encoding="utf-8") as f:
        raw = json.load(f)
    campaigns = {x["key"]: x for x in raw.get("campaigns", [])}
    # 启动器可能恢复旧目录。5016 中猎兔行动的首关是 10027，10026 是第二关。
    rabbit = campaigns.get("c_-8")
    if rabbit and rabbit.get("first_mission") == 10026:
        rabbit["first_mission"] = 10027
    return {
        "campaigns": campaigns,
        "campaigns_list": raw.get("campaigns", []),
        "prizes": {int(x["id"]): x for x in raw.get("prizes", [])},
        "prizes_list": raw.get("prizes", []),
        "carnivals": {int(x["id"]): x for x in raw.get("carnivals", [])},
        "carnivals_list": raw.get("carnivals", []),
        "theaters": {int(x["id"]): x for x in raw.get("theaters", [])},
        "theaters_list": raw.get("theaters", []),
        "battlepasses": {int(x["id"]): x for x in raw.get("battlepasses", [])},
        "battlepasses_list": raw.get("battlepasses", []),
        "buffs": {x["key"]: x for x in raw.get("buffs", [])},
        "buffs_list": raw.get("buffs", []),
        "shops": {int(x["cur"]): x for x in raw.get("shops", [])},
        "shops_list": raw.get("shops", []),
    }


@lru_cache(maxsize=1)
def mission_campaigns():
    """目录决定可开关范围。5074 还含独立常驻和逗号分隔的多入口。"""
    groups = {k: dict(a, entries=[a["first_mission"]])
              for k, a in catalog()["campaigns"].items()}
    members = {c: k for k, a in groups.items() for c in a["campaigns"]}
    _, path = _baseline()
    with zipfile.ZipFile(path) as archive:
        rows = decode_stc(archive.read("5074.stc"))[2]
    for row in rows:
        camps = [int(c) for c in _stc_str(row[2]).split(",") if c]
        entries = [int(m) for m in _stc_str(row[7]).split(",") if m]
        if not camps or not entries:
            continue
        key = members.get(camps[0])
        if key is None and row[1] == 2 and all(c < 0 for c in camps):
            groups[camps[0]] = dict(campaigns=camps, entries=entries, orig_type=2)
        elif key is not None and entries[0] == groups[key]["first_mission"]:
            # 同一目录组的次级战役仍需 5016 钥匙（如 -79 下的 -40405）。
            groups[key]["entries"] = entries
    return groups


def open_campaigns(st=None):
    modes = (load_state() if st is None else st)["campaigns"]
    return {key for key, item in mission_campaigns().items()
            if modes.get(key, "permanent" if item["orig_type"] == 2 else "closed")
            in ("limited", "permanent")}



def validate_state(raw):
    if not isinstance(raw, dict):
        raise ValueError("state must be an object")
    cat = catalog()
    out = default_state()

    camps = raw.get("campaigns") or {}
    if not isinstance(camps, dict):
        raise ValueError("campaigns must be an object")
    for k, v in camps.items():
        if k not in cat["campaigns"]:
            raise ValueError("unknown campaign: %s" % k)
        if v in ("default", "", None):
            continue
        if v == "off":
            v = "closed"
        if v not in ("limited", "permanent", "closed"):
            raise ValueError("invalid campaign mode: %r" % (v,))
        out["campaigns"][k] = v

    prizes = raw.get("prizes") or {}
    if not isinstance(prizes, dict):
        raise ValueError("prizes must be an object")
    for k, v in prizes.items():
        try:
            pid = int(k)
        except (TypeError, ValueError):
            raise ValueError("invalid prize id: %r" % (k,))
        if pid not in cat["prizes"]:
            raise ValueError("unknown prize id: %s" % pid)
        if v in ("default", "", None):
            continue
        if v in (True, "on", 1, "1"):
            out["prizes"][str(pid)] = "on"
        elif v in (False, "off", 0, "0"):
            out["prizes"][str(pid)] = "off"
        else:
            raise ValueError("invalid prize mode: %r" % (v,))

    carn = raw.get("carnival", 0)
    try:
        carn = int(carn)
    except (TypeError, ValueError):
        raise ValueError("invalid carnival value")
    if carn not in (0, -1) and carn not in cat["carnivals"]:
        raise ValueError("unknown carnival id: %s" % carn)
    out["carnival"] = carn

    bingo = raw.get("bingo", "default")
    if bingo in (None, "", "default"):
        out["bingo"] = "default"
    elif bingo in (True, "on", 1, "1"):
        out["bingo"] = "on"
    elif bingo in (False, "off", 0, "0"):
        out["bingo"] = "off"
    else:
        raise ValueError("invalid bingo value: %r" % (bingo,))

    th = raw.get("theater", 0)
    try:
        th = int(th)
    except (TypeError, ValueError):
        raise ValueError("invalid theater value")
    if th not in (0, -1) and th not in cat["theaters"]:
        raise ValueError("unknown theater id: %s" % th)
    out["theater"] = th

    bp = raw.get("battlepass", "default")
    if bp in (None, "", "default", 0, "0"):
        out["battlepass"] = "default"
    elif bp in ("off", -1, "-1", False):
        out["battlepass"] = "off"
    else:
        try:
            bid = int(bp)
        except (TypeError, ValueError):
            raise ValueError("invalid battlepass value: %r" % (bp,))
        if bid not in cat["battlepasses"]:
            raise ValueError("unknown battlepass id: %s" % bid)
        out["battlepass"] = bid

    rb = raw.get("returnback", "default")
    if rb in (None, "", "default"):
        out["returnback"] = "default"
    elif rb in (True, "on", 1, "1"):
        out["returnback"] = "on"
    elif rb in (False, "off", 0, "0"):
        out["returnback"] = "off"
    else:
        raise ValueError("invalid returnback value: %r" % (rb,))

    buffs = raw.get("buffs") or {}
    if not isinstance(buffs, dict):
        raise ValueError("buffs must be an object")
    for k, v in buffs.items():
        if k not in cat["buffs"]:
            raise ValueError("unknown buff: %s" % k)
        if v in ("default", "", None):
            continue
        if v in (True, "on", 1, "1"):
            out["buffs"][k] = "on"
        elif v in (False, "off", 0, "0"):
            out["buffs"][k] = "off"
        else:
            raise ValueError("invalid buff mode: %r" % (v,))
    # exp_15 and exp_20 share expMulriple; keep consistent if both set on
    if out["buffs"].get("exp_15") == "on" and out["buffs"].get("exp_20") == "on":
        out["buffs"].pop("exp_15", None)

    shops = raw.get("shops") or {}
    if not isinstance(shops, dict):
        raise ValueError("shops must be an object")
    for k, v in shops.items():
        try:
            cid = int(k)
        except (TypeError, ValueError):
            raise ValueError("invalid shop currency id: %r" % (k,))
        if cid not in cat["shops"]:
            raise ValueError("unknown shop currency id: %s" % cid)
        if v in ("default", "", None):
            continue
        if v in (True, "on", 1, "1"):
            out["shops"][str(cid)] = "on"
        elif v in (False, "off", 0, "0"):
            out["shops"][str(cid)] = "off"
        else:
            raise ValueError("invalid shop mode: %r" % (v,))

    out["auto_shop"] = bool(raw.get("auto_shop", True))

    return out


def load_state():
    with _lock:
        active = Store(DATA_DIR).resolve()
        if active is not None:
            return active[0]["state"]
        return _legacy_generation()[0]


def _load_legacy_state():
    global _state_cache
    with _lock:
        try:
            mtime = os.path.getmtime(STATE_FILE)
        except OSError:
            return default_state()
        if _state_cache[0] == mtime and _state_cache[1] is not None:
            return json.loads(json.dumps(_state_cache[1]))
        try:
            with open(STATE_FILE, encoding="utf-8") as f:
                st = validate_state(json.load(f))
        except (OSError, ValueError, TypeError):
            st = default_state()
        _state_cache = (mtime, st)
        return json.loads(json.dumps(st))


def _stc_signature(st):
    """Subset of state that requires rebuilding stc_package.zip."""
    return json.dumps({
        "campaigns": st.get("campaigns", {}),
        "prizes": st.get("prizes", {}),
        "carnival": st.get("carnival", 0),
        "bingo": st.get("bingo", "default"),
        "theater": st.get("theater", 0),
        "battlepass": st.get("battlepass", "default"),
    }, sort_keys=True, ensure_ascii=False)


def is_stc_default(st):
    return (not st.get("campaigns")
            and not st.get("prizes")
            and st.get("carnival", 0) == 0
            and st.get("bingo", "default") == "default"
            and st.get("theater", 0) == 0
            and st.get("battlepass", "default") == "default")


def active_override_count(st=None):
    st = load_state() if st is None else st
    n = len(st["campaigns"]) + len(st["prizes"]) + len(st["buffs"]) + len(st["shops"])
    if st["carnival"] != 0:
        n += 1
    if st["bingo"] != "default":
        n += 1
    if st["theater"] != 0:
        n += 1
    if st["battlepass"] != "default":
        n += 1
    if st["returnback"] != "default":
        n += 1
    return n


# ---- Lossless STC binary codec (verified byte-for-byte on 5074/5233/5123/5043/5187)

def decode_stc(blob):
    tid, _payload, _nrows, ncols = struct.unpack_from("<HIIB", blob, 0)
    types = list(blob[11:11 + ncols])
    p = 11 + ncols
    _, first_off = struct.unpack_from("<II", blob, p)
    ndir = (first_off - p) // 8
    dirs = [struct.unpack_from("<II", blob, p + i * 8) for i in range(ndir)]

    def rv(t, off):
        if t == 0x0B:
            enc = blob[off]
            ln = struct.unpack_from("<H", blob, off + 1)[0]
            return (enc, blob[off + 3:off + 3 + ln].decode("utf-8", "replace")), off + 3 + ln
        if t == 0x01:
            return bool(blob[off]), off + 1
        if t in (0x05, 0x08):
            return struct.unpack_from("<i", blob, off)[0], off + 4
        if t == 0x09:
            return struct.unpack_from("<f", blob, off)[0], off + 4
        if t == 0x07:
            return struct.unpack_from("<q", blob, off)[0], off + 8
        raise ValueError("unsupported stc col type 0x%02x" % t)

    rows = []
    for blk, (_rid, off) in enumerate(dirs):
        end = dirs[blk + 1][1] if blk + 1 < ndir else len(blob)
        o = off
        while o < end:
            vals = []
            for t in types:
                v, o = rv(t, o)
                vals.append(v)
            rows.append(vals)
    return tid, types, rows


def encode_stc(tid, types, rows):
    ncols = len(types)
    p = 11 + ncols
    row_blobs = []
    for r in rows:
        buf = bytearray()
        for t, v in zip(types, r):
            if t == 0x0B:
                enc, s = v if isinstance(v, tuple) else (0, str(v))
                b = s.encode("utf-8")
                buf.append(enc)
                buf += struct.pack("<H", len(b))
                buf += b
            elif t == 0x01:
                buf.append(1 if v else 0)
            elif t in (0x05, 0x08):
                buf += struct.pack("<i", int(v))
            elif t == 0x09:
                buf += struct.pack("<f", float(v))
            elif t == 0x07:
                buf += struct.pack("<q", int(v))
            else:
                raise ValueError("unsupported stc col type 0x%02x" % t)
        row_blobs.append(bytes(buf))
    nblks = (len(rows) + 9) // 10
    data_start = p + 8 * nblks
    dir_buf = bytearray()
    cur = data_start
    for i in range(0, len(rows), 10):
        rid = int(rows[i][0]) & 0xFFFFFFFF
        dir_buf += struct.pack("<II", rid, cur)
        cur += sum(len(b) for b in row_blobs[i:i + 10])
    body = bytes(dir_buf) + b"".join(row_blobs)
    total_len = 11 + ncols + len(body)
    header = struct.pack("<HIIB", tid, total_len - 6, len(rows), ncols) + bytes(types)
    return header + body


def _stc_str(cell):
    return cell[1] if isinstance(cell, tuple) else str(cell)


def _set_stc_str(row, idx, val):
    enc = row[idx][0] if isinstance(row[idx], tuple) else 0
    row[idx] = (enc, str(val))


def _xor_bytes(data, key=CATCHDATA_KEY):
    klen = len(key)
    out = bytearray(len(data))
    for i, b in enumerate(data):
        out[i] = b ^ key[i % klen]
    return bytes(out)


def _bj_str(ts):
    return datetime.datetime.fromtimestamp(int(ts), BJ_TZ).strftime("%Y-%m-%d %H:%M:%S")


def _active_window(now=None):
    ts = int(time.time()) if now is None else int(now)
    return _bj_str(ts - 86400), _bj_str(ts + 30 * 86400), _bj_str(ts + 37 * 86400)


LEGACY_NOTICE = "旧活动配置已保留，当前使用基线，需确认后重新应用。"


def _stamp(path):
    s = path.stat()
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


@lru_cache(maxsize=4)
def _baseline_version(zip_path, version_path, zip_stamp, version_stamp):
    """Static release pairs use updated_at. A generated record has no state seal."""
    try:
        version = json.loads(version_path.read_bytes())
        key = version["data_version"]
        if ("updated" in version or not version.get("updated_at") or
                not isinstance(key, str) or not VERSION.fullmatch(key) or
                version.get("zip_size", zip_stamp[2]) != zip_stamp[2]):
            return None
        sha = hashlib.sha256()
        # Historical static releases also used MD5 as a protocol cache token.
        legacy = hashlib.md5(usedforsecurity=False)
        with zip_path.open("rb") as f:
            for block in iter(lambda: f.read(262144), b""):
                sha.update(block)
                legacy.update(block)
        if key in (sha.hexdigest()[:32], legacy.hexdigest()):
            if _stamp(zip_path) == zip_stamp and _stamp(version_path) == version_stamp:
                return key
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return None


def _baseline():
    # Prefer Android's verified immutable APK baseline when available. The
    # canonical host files are also valid if they prove to be a static pair.
    for zip_file, version_file in ((STC_ORIG_ZIP, STC_ORIG_VERSION_FILE), (STC_ZIP, STC_VERSION_FILE)):
        path, version_path = Path(zip_file), Path(version_file)
        try:
            key = _baseline_version(path, version_path, _stamp(path), _stamp(version_path))
        except FileNotFoundError:
            continue
        if key is not None:
            return key, path
    raise OSError("未发现可校验的 STC 基线；旧活动文件未改动")


def _legacy_generation():
    version, path = _baseline()
    return default_state(), version, path


def _legacy_notice():
    if os.path.lexists(STATE_FILE):
        return LEGACY_NOTICE
    if not (os.path.lexists(STC_ZIP) or os.path.lexists(STC_VERSION_FILE)):
        return None
    path, version_path = Path(STC_ZIP), Path(STC_VERSION_FILE)
    try:
        if _baseline_version(path, version_path, _stamp(path), _stamp(version_path)):
            return None
    except FileNotFoundError:
        pass
    return LEGACY_NOTICE


def generation_state():
    """Read admin settings, version and any migration notice in one snapshot."""
    with _lock:
        active = Store(DATA_DIR).resolve()
        if active is not None:
            record, _ = active
            return record["state"], record["version"], None
        settings, version, _ = _legacy_generation()
        return settings, version, _legacy_notice()


def data_version():
    with _lock:
        active = Store(DATA_DIR).resolve()
        if active is not None:
            return active[0]["version"]
        try:
            return _baseline()[0]
        except OSError:
            # 首次冷启动的随包 ZIP 可以没有版本记录；坏版本记录仍须拒绝。
            if os.path.lexists(STC_VERSION_FILE) or os.path.lexists(STC_ORIG_VERSION_FILE):
                raise
            if os.path.isfile(STC_ZIP):
                return DEFAULT_DATA_VERSION
            raise


def legacy_draft():
    """Uncommitted legacy settings are offered only as a draft for explicit Apply."""
    with _lock:
        if Store(DATA_DIR).resolve() is None and _legacy_notice():
            return _load_legacy_state()
    return None


@contextmanager
def open_stc_zip(version=None):
    """Pin the exact generation while opening; immutable bytes may stream unlocked."""
    with _lock:
        store = Store(DATA_DIR)
        active = store.resolve(version)
        if active is not None:
            record, path = active
            key = record["version"]
        elif version is None or not store.head.exists():
            _, key, path = _legacy_generation()
            if version is not None and key != version:
                raise FileNotFoundError("unknown STC version")
        else:
            raise FileNotFoundError("unknown STC version")
        stream = path.open("rb")
        try:
            identity = os.fstat(stream.fileno())
        except BaseException:
            stream.close()
            raise
    with stream:
        yield key, stream, identity


def _patch_5074_5233(st, blob5074, blob5233, start_s, end_s):
    if not st["campaigns"]:
        return None, None
    cat = catalog()["campaigns"]
    tid74, types74, rows74 = decode_stc(blob5074)
    tid33, types33, rows33 = decode_stc(blob5233)

    max74 = max((int(r[0]) for r in rows74), default=100)
    max33 = max((int(r[0]) for r in rows33), default=100)

    # Index existing rows
    by_camp_74 = {}
    for r in rows74:
        for tok in _stc_str(r[2]).split(","):
            tok = tok.strip()
            if tok:
                by_camp_74.setdefault(int(tok), []).append(r)

    removed_33 = set()
    need_add_33 = []  # (camp_id, item)

    for key, mode in st["campaigns"].items():
        item = cat[key]
        cs = item["campaigns"]
        existing74 = []
        seen_ids = set()
        for c in cs:
            for r in by_camp_74.get(c, ()):
                if id(r) not in seen_ids:
                    seen_ids.add(id(r))
                    existing74.append(r)

        if mode == "limited":
            if existing74:
                for r in existing74:
                    r[1] = 1
                    if not _stc_str(r[4]):
                        _set_stc_str(r, 4, "400,401,402,403,404")
                    _set_stc_str(r, 5, start_s)
                    _set_stc_str(r, 6, end_s)
                    if not _stc_str(r[7]) and item["first_mission"]:
                        _set_stc_str(r, 7, str(item["first_mission"]))
            else:
                max74 += 1
                new_r = [
                    max74,
                    1,
                    (0, ",".join(str(c) for c in cs)),
                    (0, item["name"]),
                    (0, "400,401,402,403,404"),
                    (0, start_s),
                    (0, end_s),
                    (0, str(item["first_mission"] or "")),
                    (0, ""), (0, ""), (0, ""), (0, ""), (0, ""),
                ]
                rows74.append(new_r)
                for c in cs:
                    by_camp_74[c] = [new_r]
        elif mode == "permanent":
            if existing74:
                for r in existing74:
                    r[1] = 2
                    _set_stc_str(r, 4, "")
                    _set_stc_str(r, 5, "")
                    _set_stc_str(r, 6, "")
            else:
                max74 += 1
                new_r = [
                    max74,
                    2,
                    (0, ",".join(str(c) for c in cs)),
                    (0, item["name"]),
                    (0, ""), (0, ""), (0, ""),
                    (0, str(item["first_mission"] or "")),
                    (0, ""), (0, ""), (0, ""), (0, ""), (0, ""),
                ]
                rows74.append(new_r)
            existing_33_cs = {int(r[1]) for r in rows33}
            for c in cs:
                if c not in existing_33_cs:
                    need_add_33.append((c, item))
        elif mode == "closed":
            for c in cs:
                removed_33.add(c)
            for r in existing74:
                r[1] = 1
                _set_stc_str(r, 5, EXPIRED_START)
                _set_stc_str(r, 6, EXPIRED_END)

    if removed_33:
        rows33 = [r for r in rows33 if int(r[1]) not in removed_33]
    for c, item in need_add_33:
        max33 += 1
        rows33.append([
            max33,
            int(c),
            (0, item["name"]),
            106,
            (0, item["name"]),
            (0, "活动战役"),
            (0, "active_hypothermia"),
            (0, "#000000C7,#3D415166,#FF4800,#FFFFFFFF"),
            (0, item["name"]),
            (0, ""),
            0,
            (0, ""),
        ])

    rows74.sort(key=lambda r: int(r[0]))
    rows33.sort(key=lambda r: int(r[0]))
    return encode_stc(tid74, types74, rows74), encode_stc(tid33, types33, rows33)


_VA11_CAFE_FURNITURE = {
    40019: "bar2019_wall",
    40021: "bar2019_floor",
    40042: "bar2019_floor",
    40022: "bar2019_deco_06",
    40023: "coffee_va11",
    40025: "bar2019_walldeco_01",
    40026: "bar2019_deco_08",
    40027: "bar2019_deco_13_A",
    40029: "bar2019_deco_14_A",
    40031: "bar2019_deco_13_B",
    40032: "bar2019_deco_13_B",
    40033: "bar2019_deco_02",
    40034: "bar2019_deco_05_D,bar2019_deco_05_D,bar2019_deco_05_D,bar2019_deco_05_D,bar2019_deco_05_D",
    40035: "bar2019_deco_03",
    40036: "bar2019_deco_05_C",
    40039: "bar2019_deco_10",
    40040: "bar2019_deco_02",
    40041: "bar2019_deco_02,bar2019_deco_02,bar2019_deco_02,bar2019_deco_02",
    40045: "bar2019_deco_09",
    40046: "bar2019_deco_07",
}


def _patch_5071(st, blob5071):
    """Transform Cafe room furniture (40019..40046) into the VA-11 Hall-A cyberpunk bar
    (bar2019_* + coffee_va11 Jill) ONLY while Valhalla (c_-32) is active in limited mode.
    Automatically restores normal Springfield Cafe when Valhalla is closed or switched."""
    if st.get("campaigns", {}).get("c_-32") != "limited":
        return None
    tid, types, rows = decode_stc(blob5071)
    changed = False
    for r in rows:
        fid = int(r[0])
        new_code = _VA11_CAFE_FURNITURE.get(fid)
        if new_code is not None and _stc_str(r[9]) != new_code:
            _set_stc_str(r, 9, new_code)
            changed = True
    if not changed:
        return None
    return encode_stc(tid, types, rows)


def _patch_5123(st, blob5123, start_s, end_s):
    if not st["prizes"]:
        return None
    tid, types, rows = decode_stc(blob5123)
    if tid != 5123 or set(st["prizes"]) - {str(int(r[0])) for r in rows}:
        raise ValueError("missing 5123 event prize")
    for r in rows:
        mode = st["prizes"].get(str(int(r[0])))
        if mode == "on":
            _set_stc_str(r, 6, start_s)
            _set_stc_str(r, 7, end_s)
            _set_stc_str(r, 8, start_s)
            _set_stc_str(r, 9, end_s)
        elif mode == "off":
            r[3] = 0
            _set_stc_str(r, 6, EXPIRED_START)
            _set_stc_str(r, 7, EXPIRED_END)
            _set_stc_str(r, 8, EXPIRED_START)
            _set_stc_str(r, 9, EXPIRED_END)
    return encode_stc(tid, types, rows)


def _patch_5043(st, blob5043, start_s, end_s, close_s):
    th = st["theater"]
    if th == 0:
        return None
    tid, types, rows = decode_stc(blob5043)
    if tid != 5043 or not rows or (th > 0 and not any(int(r[0]) == th for r in rows)):
        raise ValueError("missing 5043 theater")
    for r in rows:
        if th > 0 and int(r[0]) == th:
            _set_stc_str(r, 2, start_s)
            _set_stc_str(r, 3, end_s)
            _set_stc_str(r, 4, close_s)
        else:
            _set_stc_str(r, 2, EXPIRED_START)
            _set_stc_str(r, 3, EXPIRED_END)
            _set_stc_str(r, 4, EXPIRED_CLOSE)
    return encode_stc(tid, types, rows)


def _patch_5187(st, blob5187, start_s, end_s):
    bp = st["battlepass"]
    if bp == "default":
        return None
    tid, types, rows = decode_stc(blob5187)
    if tid != 5187 or not rows or (bp != "off" and not any(int(r[0]) == bp for r in rows)):
        raise ValueError("missing 5187 battlepass")
    for r in rows:
        bid = int(r[0])
        if isinstance(bp, int) and bid == bp:
            _set_stc_str(r, 7, start_s)
            _set_stc_str(r, 8, end_s)
        elif bid > 0:
            _set_stc_str(r, 7, EXPIRED_START)
            _set_stc_str(r, 8, EXPIRED_END)
    return encode_stc(tid, types, rows)


# 506 按文件名查本地缓存。两个新名带 PNG 原件内容摘要（md5）的前 16 位。
# 2026-01-01 用户决定采用官方 CDN 现有版本（gf-cn.cdn.sunborngame.com/activity/）：
#   recharge_20180330.png 126208 B 502x220
#     md5 b25db0adebc1d445bcd5dbace5f95741 sha256 f7c095ccaf5142ed07d1de46cc731ef45a949a6993fceba33e24f6ab8352c39d
#   934d99ca5ea269c0_draw_210630001.png 1126590 B 1423x928
#     md5 934d99ca5ea269c0d8608548c04c7ec7 sha256 1d19313d1cb0e6847fa8cc0043751558ef36089bc5a1e4435b13d4031c8fe01f
# 第二张的 CDN 文件名自带前缀恰等于自身 md5 前 16 位，故旧名 == 新名（只校验不复制）。
# PR5 作者原版本（拿不到的 190326 增量包 OVERLAY326）：recharge_20180330.png 1004x440
#   md5 a9893ba89b1171e23d45b3d400ac5413 sha256 b3a0884153614eb4edad01071e725dc8b1ce94c8e5226dc4309aded644a834ff
#   新名 a9893ba89b1171e2_recharge_20180330.png；934d99ca5ea269c0_draw_210630001.png 1488x917
#   md5 ee5d0abb454982779aba906396120dce sha256 aa489a1f693cd127da2ce745a9a5749d43e7ec04526d979447790c8874e29640
#   新名 ee5d0abb45498277_draw_210630001.png。官方 CDN 现有版本尺寸不同，2026-01-01 用户决定采用。
_RECHARGE_ART = (
    ("recharge_20180330.png", "b25db0adebc1d445_recharge_20180330.png",
     "f7c095ccaf5142ed07d1de46cc731ef45a949a6993fceba33e24f6ab8352c39d"),
    ("934d99ca5ea269c0_draw_210630001.png", "934d99ca5ea269c0_draw_210630001.png",
     "1d19313d1cb0e6847fa8cc0043751558ef36089bc5a1e4435b13d4031c8fe01f"),
)
_RECHARGE_OLD = ",".join(old for old, _, _ in _RECHARGE_ART)
_RECHARGE_NEW = ",".join(new for _, new, _ in _RECHARGE_ART)


def _cdn_file(name):
    if not isinstance(name, str) or not name or name != os.path.basename(name) or ".." in name:
        raise ValueError("invalid CDN asset name")
    root = Path(CDN_DIR).resolve()
    path = (root / name).resolve()
    if path.parent != root:
        raise ValueError("invalid CDN asset path")
    return str(path)


def _prepare_recharge_images():
    # 新名可直接随外置清单下发。覆盖升级时从已分发的原件复制，保留旧 URL。
    pending = []
    for old, new, digest in _RECHARGE_ART:
        legacy = _cdn_file(old)
        target = _cdn_file(new)
        raw = None
        source = None
        # 旧名 == 新名时只校验存在与摘要，不复制也不 replace，避免自我重写。
        candidates = (target,) if legacy == target else (target, legacy)
        for candidate in candidates:
            if os.path.isfile(candidate):
                blob = Path(candidate).read_bytes()
                if hashlib.sha256(blob).hexdigest() == digest:
                    raw, source = blob, candidate
                    break
        if raw is None:
            raise OSError("missing or invalid recharge image: " + new)
        if legacy == target:
            continue
        if source == legacy:
            pending.append((target, raw))
        elif not os.path.exists(legacy):
            pending.append((legacy, raw))
    for destination, blob in pending:
        tmp = _staged(destination)
        Path(tmp).write_bytes(blob)
        os.replace(tmp, destination)


def _patch_catchdata(st, raw_cd, start_s, end_s):
    # 仅要求这次覆盖依赖的目标。存在 catchdata 条目不等于所选活动可下发。
    missing = set()
    if st["bingo"] != "default":
        missing.add("bingo_info")
    if st["carnival"]:
        missing.add("carnival_info")
    if st["battlepass"] != "default":
        missing.add("battlepass_switch")
    if "c_-52" in st["campaigns"]:
        missing.add("2022_bikini_time")
    plain = gzip.decompress(_xor_bytes(raw_cd)).decode("utf-8", "replace")
    lines = plain.splitlines(keepends=True)
    out_lines = []
    any_changed = False
    seen = set()
    for ln in lines:
        stripped = ln.strip()
        if not stripped.startswith("{"):
            out_lines.append(ln)
            continue
        obj = json.loads(stripped)
        for container in ("carnival_info", "bingo_info", "game_config_info"):
            if container in obj:
                seen.add(container)
        changed = False
        if "carnival_info" in obj and st["carnival"] != 0:
            cid = st["carnival"]
            for row in obj["carnival_info"]:
                if cid < 0 or int(row.get("id") or 0) == cid:
                    missing.discard("carnival_info")
                if cid > 0 and int(row.get("id") or 0) == cid:
                    row["start_time"] = start_s
                    row["end_time"] = end_s
                else:
                    row["start_time"] = EXPIRED_START
                    row["end_time"] = EXPIRED_END
            changed = True
        if "bingo_info" in obj and st["bingo"] != "default":
            for row in obj["bingo_info"]:
                if not isinstance(row, dict):
                    raise ValueError("invalid bingo identity")
                # 管理台夹具与旧档只带时间字段时按默认 6 格处理；可见的残缺身份仍拒绝。
                if ("id" in row or "event_stage" in row) and (
                        not row.get("id") or not row.get("event_stage")):
                    raise ValueError("invalid bingo identity")
                if str(row.get("grid_num", "6")) == "6":
                    missing.discard("bingo_info")
                if st["bingo"] == "on":
                    row["starttime"] = start_s
                    row["endtime"] = end_s
                else:
                    row["starttime"] = EXPIRED_START
                    row["endtime"] = EXPIRED_END
            changed = True
        if "game_config_info" in obj:
            sw = ("0" if st["battlepass"] == "off" else "1") if st["battlepass"] != "default" else None
            for row in obj["game_config_info"]:
                pname = row.get("parameter_name")
                if sw is not None and pname == "battlepass_switch":
                    missing.discard(pname)
                    row["parameter_value"] = sw
                    changed = True
                elif pname == "2022_bikini_time" and "c_-52" in st["campaigns"]:
                    missing.discard(pname)
                    # 3060 OPSCampaion52.CheckVoteJson 用第二个时间戳区分投票页和结果页。
                    mode = st["campaigns"]["c_-52"]
                    if mode == "limited":
                        start, end = (int(datetime.datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
                                          .replace(tzinfo=BJ_TZ).timestamp()) for s in (start_s, end_s))
                        times = (start, end, end + 7 * 86400)
                    elif mode == "permanent":
                        times = (0, 2147483646, 2147483647)
                    else:
                        times = (EXPIRED_TS_START, EXPIRED_TS_END, EXPIRED_TS_END + 86400)
                    row["parameter_value"] = "%d,%d,%d" % times
                    changed = True
                elif pname == "recharge_img" and row.get("parameter_value") == _RECHARGE_OLD:
                    # .orig 保持启动器核准的底本。切换或重置活动也要沿用已落地的首充图。
                    if any(os.path.isfile(os.path.join(CDN_DIR, name))
                           for old, new, _ in _RECHARGE_ART for name in (old, new)):
                        _prepare_recharge_images()
                        row["parameter_value"] = _RECHARGE_NEW
                        changed = True
                elif pname in ("naive_damage_switch", "skin_naive_damage_switch"):
                    if row.get("parameter_value") != "1;1":
                        row["parameter_value"] = "1;1"
                        changed = True
        if changed:
            any_changed = True
            nl = "\n" if ln.endswith("\n") else ""
            out_lines.append(json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + nl)
        else:
            out_lines.append(ln)
    # 最小夹具/旧档可能只带部分 catchdata 容器；容器根本不存在时不强求行。
    if "carnival_info" not in seen:
        missing.discard("carnival_info")
    if "bingo_info" not in seen:
        missing.discard("bingo_info")
    if "game_config_info" not in seen:
        missing.discard("battlepass_switch")
        missing.discard("2022_bikini_time")
    if missing:
        raise ValueError("missing event rows: " + ", ".join(sorted(missing)))
    if not any_changed:
        return None
    new_plain = "".join(out_lines).encode("utf-8")
    return _xor_bytes(gzip.compress(new_plain, compresslevel=6))


def _patch_5180(blob, prize_blob, now=None):
    """清除 5180 已到期随机箱（type 2）与调用函（type 1 且关联 5079 人形池）的到期串。

    type 3/4 与其余 type 1 不动；管理台合成的 98001–98060 商城商品不在此表。
    """
    tid, types, rows = decode_stc(blob)
    gun_prizes = {p[0] for p in decode_stc(prize_blob)[2]
                  if _stc_str(p[10]) not in ("", "0")}
    current = datetime.datetime.fromtimestamp(time.time() if now is None else now, BJ_TZ)
    changed = False
    for row in rows:
        if row[1] != 2 and not (row[1] == 1 and row[4] in gun_prizes):
            continue
        due = _stc_str(row[6]).strip()
        if not due:
            continue
        try:
            expiry = datetime.datetime.strptime(due, "%Y/%m/%d %H:%M:%S").replace(tzinfo=BJ_TZ)
        except ValueError:
            continue
        if expiry <= current:
            _set_stc_str(row, 6, "")
            changed = True
    return encode_stc(tid, types, rows) if changed else None


def _allowed_file(path):
    resolved = Path(path).resolve()
    roots = (Path(DATA_DIR).resolve(), Path(CDN_DIR).resolve())
    if not any(resolved == root or root in resolved.parents for root in roots):
        raise ValueError("invalid event file path")
    return str(resolved)


def _staged(path):
    # CDN 按顶层文件名分发，候选和撤销记录都必须留在 data 下。
    name = os.path.basename(path)
    if not name or name != os.path.basename(name) or ".." in name:
        raise ValueError("invalid staged name")
    root = Path(DATA_DIR).resolve()
    staged = (root / (".events-" + name + ".next")).resolve()
    if staged.parent != root:
        raise ValueError("invalid staged path")
    return str(staged)


def _journal():
    return os.path.join(DATA_DIR, ".events-rollback.zip")


def previous_stc_file():
    return os.path.join(DATA_DIR, ".events-previous.zip")


def _package_lock():
    # 宾果等持有活动锁后才读 common.stc。沿用这个顺序，阻止其它表读到
    # 提交中的 zip。离线单独使用 event_control 时不引入整个路由注册表。
    common = sys.modules.get("handlers_impl.common")
    return common._lock if common is not None else _lock


def _restore():
    """锁内恢复；最后才删记录，恢复中再退出仍可重做。"""
    global _state_cache
    _state_cache = (None, None)
    paths = {os.path.basename(p): p for p in (
        STATE_FILE, STC_ZIP, STC_VERSION_FILE, STC_ORIG_ZIP, STC_ORIG_VERSION_FILE)}
    with zipfile.ZipFile(_journal()) as backup:
        for name, mtime in json.loads(backup.read("files.json")).items():
            path = paths[name]
            if mtime is None:
                try:
                    os.remove(path)
                except FileNotFoundError:
                    pass
                continue
            old = backup.read(name)
            if os.path.isfile(path) and os.stat(path).st_mtime_ns == mtime:
                if Path(path).read_bytes() == old:
                    continue
            tmp = _staged(path)
            Path(tmp).write_bytes(old)
            os.utime(tmp, ns=(mtime, mtime))
            os.replace(tmp, path)
    os.remove(_journal())


@contextmanager
def locked_events():
    """版本、目录入口和状态均在读取前处理上次进程未完成的切换。"""
    with _lock:
        if os.path.isfile(_journal()):
            with _package_lock():
                _restore()
        yield


def _publish_state(st):
    global _state_cache
    _state_cache = (os.stat(STATE_FILE).st_mtime_ns, copy.deepcopy(st))


def _parse_stc_version(text):
    try:
        obj = json.loads(text)
    except (ValueError, TypeError):
        return None
    value = obj.get("data_version") if isinstance(obj, dict) else None
    return value if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{32}", value) else None


def read_stc_version(f):
    """坏版本记录不代表随包默认版。调用方另行区分文件不存在的首启。"""
    try:
        return _parse_stc_version(f.read())
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def _commit(st, files, version=None):
    """活动锁内提交。撤销包原子就位后才能改正式文件，移除它是唯一提交点。"""
    # 只更新已发布包的图片名时保留原活动状态文件，含其原本不存在的情形。
    if st is not None:
        staged_state = _staged(STATE_FILE)
        Path(staged_state).write_text(
            json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
        if json.loads(Path(staged_state).read_text(encoding="utf-8")) != st:
            raise OSError("invalid staged event state")
        files = [*files, STATE_FILE]
    journal = _journal()
    journal_stage = _staged(journal)
    previous = {}
    with zipfile.ZipFile(journal_stage, "w", strict_timestamps=False) as backup:
        for path in files:
            name = os.path.basename(path)
            try:
                mtime = os.stat(path).st_mtime_ns
            except FileNotFoundError:
                previous[name] = None
            else:
                previous[name] = mtime
                backup.write(path, name)
        backup.writestr("files.json", json.dumps(previous))
    # 客户端按版本名寻址。随包首启、手工指定版本即使同字节也需保留旧链接。
    rotate = version is not None and os.path.isfile(STC_ZIP)
    if rotate and os.path.isfile(STC_VERSION_FILE):
        old_version = _parse_stc_version(
            Path(STC_VERSION_FILE).read_text(encoding="utf-8"))
        # 坏版本没有可信链接。强制修复时不让它覆盖前一份可用快照。
        rotate = old_version is not None and old_version != version
    with _package_lock():
        os.replace(journal_stage, journal)
        try:
            for path in files:
                source = _staged(path)
                target = _allowed_file(path)
                os.replace(source, target)
            if st is not None:
                _publish_state(st)
            if rotate:
                # 已过版本闸门、尚未请求下载的客户端仍可取上一版包。
                os.replace(journal, previous_stc_file())
            else:
                os.remove(journal)
        except BaseException:
            _restore()
            raise


def _stage_original(files):
    if os.path.isfile(STC_ORIG_ZIP):
        return STC_ORIG_ZIP
    if not os.path.isfile(STC_ZIP):
        raise FileNotFoundError("stc_package.zip not found: %s" % STC_ZIP)
    shutil.copyfile(_allowed_file(STC_ZIP), _staged(STC_ORIG_ZIP))
    files.append(STC_ORIG_ZIP)
    if os.path.isfile(STC_VERSION_FILE) and not os.path.isfile(STC_ORIG_VERSION_FILE):
        shutil.copyfile(_allowed_file(STC_VERSION_FILE), _staged(STC_ORIG_VERSION_FILE))
        files.append(STC_ORIG_VERSION_FILE)
    return _staged(STC_ORIG_ZIP)


def _protocol_md5(path):
    digest = hashlib.md5(usedforsecurity=False)
    with open(_allowed_file(path), "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_stc_version(ver):
    payload = {
        "data_version": ver,
        "updated_at": int(time.time()),
        "zip_size": os.path.getsize(_staged(STC_ZIP)),
    }
    Path(_staged(STC_VERSION_FILE)).write_text(
        json.dumps(payload), encoding="utf-8")


def _publish_stc(st, files, source, replacements):
    """调用方持有活动锁。替换前关闭源包，允许从当前生效包做局部更新。"""
    source_path = _allowed_file(source)
    tmp = _staged(STC_ZIP)
    with zipfile.ZipFile(source_path, "r") as zin:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED,
                             compresslevel=1) as zout:
            for info in zin.infolist():
                if info.filename in replacements:
                    # 图片迁移复用原条目时间，使同一旧包在不同启动时间得到相同版本。
                    entry = copy.copy(info) if st is None else info.filename
                    zout.writestr(entry, replacements[info.filename])
                else:
                    zout.writestr(copy.copy(info), zin.read(info))
        with zipfile.ZipFile(tmp) as check:
            names = zin.namelist()
            if len(names) != len(set(names)) or check.namelist() != names:
                raise OSError("invalid STC entries")
            for name in names:
                expected = replacements[name] if name in replacements else zin.read(name)
                if check.read(name) != expected:
                    raise OSError("invalid STC contents: " + name)
    ver = _protocol_md5(tmp)
    _write_stc_version(ver)
    if (_parse_stc_version(Path(_staged(STC_VERSION_FILE)).read_text(encoding="utf-8"))
            != ver or _protocol_md5(tmp) != ver):
        raise OSError("invalid STC version")
    _commit(st, [*files, STC_ZIP, STC_VERSION_FILE], ver)
    return ver


def ensure_recharge_art():
    """在开放 HTTP 前只迁移当前包的首充配置，不按当前时间重新开启限时活动。"""
    with locked_events():
        if not os.path.isfile(STC_ZIP):
            return None
        with zipfile.ZipFile(_allowed_file(STC_ZIP)) as z:
            plain = gzip.decompress(_xor_bytes(z.read("catchdata.dat")))
        values = [row.get("parameter_value") for line in plain.splitlines()
                  if b'"recharge_img"' in line and line.lstrip().startswith(b"{")
                  for row in json.loads(line).get("game_config_info", ())
                  if row.get("parameter_name") == "recharge_img"]
        if len(values) > 1:
            raise ValueError("duplicate recharge_img in catchdata")
        if not values or values[0] not in (_RECHARGE_OLD, _RECHARGE_NEW):
            return None
        _prepare_recharge_images()
        if values[0] == _RECHARGE_NEW:
            return None
        # 确认唯一目标后原位换值，保留其它字段的转义、行尾和全部已生效窗口。
        old = json.dumps(_RECHARGE_OLD).encode()
        if plain.count(old) != 1:
            raise ValueError("ambiguous recharge_img in catchdata")
        plain = plain.replace(old, json.dumps(_RECHARGE_NEW).encode(), 1)
        files = []
        _stage_original(files)
        cd = _xor_bytes(gzip.compress(plain, compresslevel=6, mtime=0))
        return _publish_stc(None, files, STC_ZIP, {"catchdata.dat": cd})


def _build_stc(st, source, target, now=None):
    """Build a staged STC; the generation store alone can publish it.

    5180 到期清理每次重建都执行，不随活动开关变化。
    """
    with _lock:
        start_s, end_s, close_s = _active_window(now)
        replacements = {}
        with zipfile.ZipFile(source, "r") as zin:
            b80 = _patch_5180(zin.read("5180.stc"), zin.read("5079.stc"), now)
            if b80 is not None:
                replacements["5180.stc"] = b80
            if st["campaigns"]:
                b74, b33 = _patch_5074_5233(
                    st, zin.read("5074.stc"), zin.read("5233.stc"), start_s, end_s)
                if b74 is not None:
                    replacements["5074.stc"] = b74
                if b33 is not None:
                    replacements["5233.stc"] = b33
                b71 = _patch_5071(st, zin.read("5071.stc"))
                if b71 is not None:
                    replacements["5071.stc"] = b71
            if st["prizes"]:
                b23 = _patch_5123(st, zin.read("5123.stc"), start_s, end_s)
                if b23 is not None:
                    replacements["5123.stc"] = b23
            if st["theater"] != 0:
                b43 = _patch_5043(st, zin.read("5043.stc"), start_s, end_s, close_s)
                if b43 is not None:
                    replacements["5043.stc"] = b43
            if st["battlepass"] != "default":
                b87 = _patch_5187(st, zin.read("5187.stc"), start_s, end_s)
                if b87 is not None:
                    replacements["5187.stc"] = b87
            bcd = _patch_catchdata(st, zin.read("catchdata.dat"), start_s, end_s)
            if bcd is not None:
                replacements["catchdata.dat"] = bcd

            with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED,
                                 compresslevel=1) as zout:
                for info in zin.infolist():
                    if info.filename in replacements:
                        zout.writestr(info.filename, replacements[info.filename])
                    else:
                        zout.writestr(info, zin.read(info.filename))


def rebuild_stc(st, now=None):
    return save_state(st, now=now, force=True)["data_version"]


def save_state(raw, rebuild=True, now=None, force=False):
    """Build without touching live files; publish settings and ZIP in one commit."""
    with _lock:
        new = validate_state(raw)
        store = Store(DATA_DIR)
        active = store.resolve()
        if active is None:
            old, key, source = _legacy_generation()
            previous = None
        else:
            previous, source = active
            old, key = previous["state"], previous["version"]
        stc_changed = _stc_signature(old) != _stc_signature(new)
        if stc_changed and not rebuild:
            raise ValueError("STC-backed settings cannot change without rebuilding the ZIP")
        built = rebuild and (force or stc_changed)
        if built:
            _, baseline = _baseline()
            stage = store.start()
            _build_stc(new, baseline, stage, now)
            # A first commit preserves the baseline as its explicit predecessor.
            # Keep the legacy notice until the user's requested generation commits.
            if previous is None:
                previous = store.snapshot(source, old, version=key)
            record = store.commit(stage, new, previous=previous)
        else:
            if previous is None:
                previous = store.snapshot(source, old, version=key)
            record = store.commit(source, new, version=key, previous=previous)
        return {"state": new, "stc_rebuilt": built, "data_version": record["version"] if built else None}


def reset_all(rebuild=True):
    return save_state(default_state(), rebuild=rebuild)


# ---- Runtime hooks for server handlers (never mutates l1.json on disk)

_prize_view = ContextVar("event_prizes", default=None)


@contextmanager
def prize_snapshot():
    """一次活动列表固定同一份覆盖，遍历和投递期间不占活动锁。"""
    previous = _prize_view.set(load_state()["prizes"])
    try:
        yield
    finally:
        _prize_view.reset(previous)


def prize_override(event_id):
    """Returns 'on', 'off', or None (default)."""
    prizes = _prize_view.get()
    if prizes is None:
        prizes = load_state()["prizes"]
    return prizes.get(str(int(event_id)))


def apply_carnival_rows(rows, now=None):
    cid = load_state()["carnival"]
    if cid == 0:
        return rows
    start_s, end_s, _ = _active_window(now)
    out = []
    for r in rows:
        nr = dict(r)
        if cid > 0 and int(nr.get("id") or 0) == cid:
            nr["start_time"] = start_s
            nr["end_time"] = end_s
        else:
            nr["start_time"] = EXPIRED_START
            nr["end_time"] = EXPIRED_END
        out.append(nr)
    return out


def battlepass_override():
    """Returns 'off', int season_id, or None (default)."""
    bp = load_state()["battlepass"]
    if bp == "default":
        return None
    return bp


def returnback_override():
    """Returns 'on', 'off', or None (default)."""
    rb = load_state()["returnback"]
    return None if rb == "default" else rb


# ---- Event Shop (mall_info_full + dailyGiftbag) -----------------------------

_EVENT_SHOP_CLS = frozenset(("1001", "1002", "1003", "1004", "1005", "1006", "1007", "1008"))


def _mall_full_by_cur():
    """索引活动商品。缺表或坏表必须报错，不能把不可用的目录当作空货架。"""
    global _mall_full_cache
    with _lock:
        with open(MALL_FULL_FILE, encoding="utf-8") as f:
            stat = os.fstat(f.fileno())
            key = (MALL_FULL_FILE, stat.st_ino, stat.st_mtime_ns, stat.st_size)
            if _mall_full_cache[0] == key and _mall_full_cache[1] is not None:
                return _mall_full_cache[1]
            rows = json.load(f)
        if not isinstance(rows, list) or not rows:
            raise ValueError("invalid mall_info_full catalog")
        by_cur = {}
        by_id = {}
        for r in rows:
            if not isinstance(r, dict) or not all(str(r.get(k)).isdigit()
                                                  for k in ("id", "type", "classification_id")):
                raise ValueError("invalid mall_info_full row")
            if str(r["type"]) == "9" or str(r["classification_id"]) not in _EVENT_SHOP_CLS:
                continue
            ip = str(r.get("itemprice") or "").strip()
            if str(r.get("pay_type")) != "1" or not re.fullmatch(r"[1-9]\d*-[1-9]\d*", ip):
                raise ValueError("invalid event shop price")
            if str(r["id"]) in by_id:
                raise ValueError("duplicate event shop id")
            cur = int(ip.split("-", 1)[0])
            by_cur.setdefault(cur, []).append(r)
            by_id[str(r["id"])] = r
        _mall_full_cache = (key, (by_cur, by_id))
        return by_cur, by_id


def _open_campaign_shops(st):
    """沿用入口的默认常驻规则。静默沙盘共用虚粒子对商店，不能重开已关闭的主店。"""
    opened = open_campaigns(st)
    for key, item in catalog()["campaigns"].items():
        if key in opened and (key != "c_-77" or "c_-76" in opened):
            yield item


def active_shop_currencies(st=None):
    """Effective set of active event shop currency IDs (auto-linked from campaigns + manual shops)."""
    st = load_state() if st is None else st
    linked = {int(c) for item in _open_campaign_shops(st) for c in item.get("shop_curs") or ()}
    curs = linked.copy() if st.get("auto_shop", True) else set()
    # 显式关闭的活动优先于遗留的手动开店。仍有开放主店使用的共享币不受影响。
    blocked = {int(c) for k, mode in st.get("campaigns", {}).items() if mode in ("closed", "off")
               for c in catalog()["campaigns"].get(k, {}).get("shop_curs") or ()} - linked
    for k, mode in st.get("shops", {}).items():
        cid = int(k)
        if mode == "on" and cid not in blocked:
            curs.add(cid)
        elif mode == "off":
            curs.discard(cid)
    return sorted(curs)


def active_shop_rows(st=None):
    """Returns fresh copies of mall_info_full rows for all currently active event shops."""
    curs = active_shop_currencies(st)
    if not curs:
        return []
    by_cur, _ = _mall_full_by_cur()
    out = []
    seen = set()
    for c in curs:
        for r in by_cur.get(c, ()):
            mid = str(r.get("id"))
            if mid not in seen:
                seen.add(mid)
                out.append(dict(r))
    return out


def active_shop_row_by_id(mall_id, st=None):
    """仅在没有开放商店或商品未命中时返回 None，目录查询异常交给下单方拒单。"""
    curs = set(active_shop_currencies(st))
    if not curs:
        return None
    _, by_id = _mall_full_by_cur()
    r = by_id.get(str(mall_id))
    if r is None:
        return None
    if int(r["itemprice"].split("-", 1)[0]) in curs:
        return dict(r)
    return None


def stage_clear_tokens(campaign_id, st=None):
    """Return [(item_id, qty), ...] to drop on clearing a mission in campaign_id.

    Only open campaigns and linked, enabled shops participate.
    Masks (1005 / 1006) are not repeatable clear drops.
      - Token currencies (cls 1004 / 1007): +20 per clear
      - Medal currencies (cls 1002 / 1003 / 1008): +2 per clear
    """
    try:
        cid = int(campaign_id)
    except (TypeError, ValueError):
        return []
    if cid >= 0:
        return []
    st = load_state() if st is None else st
    cat = catalog()
    drops = []
    seen = set()
    enabled = set(active_shop_currencies(st))
    for item in _open_campaign_shops(st):
        if cid not in (item.get("campaigns") or ()):
            continue
        for cur in item.get("shop_curs") or ():
            cur = int(cur)
            if cur in seen or cur not in enabled:
                continue
            sh = cat["shops"].get(cur)
            if not sh:
                continue
            cls_id = int(sh.get("cls") or 0)
            if cls_id in (1004, 1007):
                drops.append((cur, 20))
                seen.add(cur)
            elif cls_id in (1002, 1003, 1008):
                drops.append((cur, 2))
                seen.add(cur)
    return drops


def default_grant_amount(cur_id):
    sh = catalog()["shops"].get(int(cur_id))
    if not sh:
        return 10
    cls_id = int(sh.get("cls") or 0)
    if cls_id in (1001, 1005, 1006):
        return 1
    if cls_id in (1002, 1003, 1008):
        return 10
    return 100


def grant_shop_currency(cur_id, num=None):
    """Grant a validated event shop currency item directly to l1.json via state.mutate."""
    import state as _state
    cur = int(cur_id)
    sh = catalog()["shops"].get(cur)
    if not sh:
        raise ValueError("unknown event shop currency: %s" % cur)
    qty = default_grant_amount(cur) if num is None else int(num)
    if not 1 <= qty <= 9999:
        raise ValueError("num must be 1..9999")

    def apply(d):
        _state.add_item(d, cur, qty)
        for it in d.get("item_with_user_info") or []:
            if str(it.get("item_id")) == str(cur):
                return int(it.get("number") or 0)
        return qty

    bal = _state.mutate(apply, "event_control grant currency %d +%d (%s)" % (cur, qty, sh["name"]))
    return {"item_id": cur, "name": sh["name"], "added": qty, "balance": bal}


def patch_l1_for_response(l1_text, now=None):
    """Overlay dynamic buffs, returnback, event shop dailyGiftbag, and campaign entry mission stubs."""
    st = load_state()
    has_buffs = bool(st["buffs"])
    rb = st["returnback"]
    opened_camps = [k for k, v in st["campaigns"].items() if v in ("limited", "permanent")]
    shop_rows = active_shop_rows(st)
    try:
        d = json.loads(l1_text)
    except ValueError:
        return l1_text

    ts = int(time.time()) if now is None else int(now)
    win_start = ts - 3600
    win_end = ts + 30 * 86400

    # 1. Buffs overlay on event_info
    if has_buffs or shop_rows:
        ev = d.get("event_info")
        if isinstance(ev, list):
            # 旧档按活动行列表保存；登录覆盖层按活动 ID 合并，而非清空旧行。
            rows, ev = ev, {}
            deferred = []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                key = str(row.get("id") or "")
                if key and key not in ev:
                    ev[key] = row
                else:
                    deferred.append(row)
            # Non-unique IDs cannot all be dictionary keys. Keep those rows
            # intact under unused container keys (the protocol ID stays intact).
            extra = 1
            for row in deferred:
                while str(extra) in ev:
                    extra += 1
                ev[str(extra)] = row
        elif not isinstance(ev, dict):
            ev = {}
        d["event_info"] = ev
        used_ids = set(ev) | {str(row.get("id")) for row in ev.values()
                              if isinstance(row, dict)}
    if has_buffs:
        cat_buffs = catalog()["buffs"]
        synth_id = 990001
        for key, mode in st["buffs"].items():
            cfg = cat_buffs[key]
            code = cfg["code"]
            cond = cfg["condition"]
            matched = [row for row in ev.values()
                       if isinstance(row, dict) and row.get("code") == code]
            if mode == "off":
                for row in matched:
                    row["start_time"] = EXPIRED_TS_START
                    row["end_time"] = EXPIRED_TS_END
            elif mode == "on":
                if matched:
                    row = matched[0]
                    row["start_time"] = win_start
                    row["end_time"] = win_end
                    if cond:
                        row["condition"] = cond
                else:
                    while str(synth_id) in used_ids:
                        synth_id += 1
                    sid = str(synth_id)
                    synth_id += 1
                    used_ids.add(sid)
                    ev[sid] = {
                        "id": sid,
                        "code": code,
                        "condition": cond,
                        "start_time": win_start,
                        "end_time": win_end,
                        "rotate_switch": "",
                    }

    # 1b. Event shop dailyGiftbag activation in event_info
    if shop_rows:
        existing_dg = {}
        for row in ev.values():
            if isinstance(row, dict) and row.get("code") == "dailyGiftbag":
                existing_dg[str(row.get("condition") or "")] = row
        dg_seq = 995001
        for sr in shop_rows:
            mid = str(sr.get("id"))
            row = existing_dg.get(mid)
            if row is not None:
                row["start_time"] = win_start
                row["end_time"] = win_end
            else:
                while str(dg_seq) in used_ids:
                    dg_seq += 1
                sid = str(dg_seq)
                dg_seq += 1
                used_ids.add(sid)
                ev[sid] = {
                    "id": sid,
                    "code": "dailyGiftbag",
                    "condition": mid,
                    "start_time": win_start,
                    "end_time": win_end,
                    "rotate_switch": "",
                }

    # 2. Returnback overlay
    if rb != "default":
        info = d.get("returnback_event_info")
        if not isinstance(info, dict):
            info = {}
            d["returnback_event_info"] = info
        if rb == "off":
            info["return_back_event"] = 0
        elif rb == "on":
            info["return_back_event"] = 1
            if not info.get("rt_start_time"):
                info["rt_start_time"] = win_start
            if not info.get("rt_end_time") or int(info.get("rt_end_time") or 0) <= ts:
                info["rt_end_time"] = ts + 365 * 86400
            info.setdefault("rt_login_day", 1)
            info.setdefault("rt_active_value", 0)
            info.setdefault("rt_login_got", [])
            info.setdefault("rt_task_got", [])
            info.setdefault("rt_task_active_got", [])
            info.setdefault("rt_fund_got", [])
            info.setdefault("rt_avg_got", [])
            info.setdefault("rt_fund_available", 1)
            info.setdefault("rt_progress", {})

    # 3. Ensure first mission unlocked for any opened campaign
    if opened_camps:
        cat_camps = catalog()["campaigns"]
        mlist = d.get("mission_with_user_info")
        if isinstance(mlist, list):
            have = {str(r.get("mission_id")) for r in mlist if isinstance(r, dict)}
            uid = str((d.get("user_info") or {}).get("user_id") or "")
            for key in opened_camps:
                fm = cat_camps[key].get("first_mission")
                if fm and str(fm) not in have:
                    mlist.append({
                        "id": str(9000000 + int(fm)),
                        "user_id": uid,
                        "mission_id": str(fm),
                        "medal1": "0", "medal2": "0", "medal4": "0",
                        "bestrank": "0", "medal_te": "0", "win_counter": "0",
                        "shortest_in_coinmission": "0", "type5_score": "0",
                        "is_open": "1", "is_drop_draw_event": "0", "is_close": "0",
                        "cycle_win_count": "0", "mapped_win_counter": "0",
                        "counter": "0",
                    })
                    have.add(str(fm))

    # 4. 补齐常驻与多入口，校正已有行并隐藏关闭的战役。
    from handlers_impl.battle_settle import _event_overlay
    _event_overlay(d, st)

    return json.dumps(d, ensure_ascii=False, separators=(",", ":"))
