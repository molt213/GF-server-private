"""Build the illustrated book Lua side tables from STC, PC geometry and local mobile assets."""
import argparse
from collections import defaultdict
import gc
import hashlib
import json
from pathlib import Path
import struct
import zipfile

import UnityPy
import trim_manifest
from stc_table_extract import parse_stc

ROOT = Path(__file__).resolve().parents[1]
PATCHES = ROOT / "docs/patches/3060"
TABLES = {5044: (1417, 19), 5186: (51, 11), 5250: (104, 6), 5251: (209, 9), 5090: (375, 27)}
PAGES = {"Entrance": 73481, "Story": 79208, "Art": 80650, "Music": 81527}
FONTS = {"方正特雅宋_GBK", "Mohave", "MICROGME", "NotoSansHans-DemiLight", "JDJSTE",
         "NOTOSANSHANS-REGULAR"}


def check(cond, msg):
    if not cond:
        raise ValueError(msg)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_hash(data):
    return hashlib.sha1(data).digest().hex("-").upper()


def lua(value):
    if isinstance(value, dict):
        return "{\n" + "".join(f"[{lua(k)}]={lua(v)},\n" for k, v in sorted(value.items())) + "}"
    if isinstance(value, (list, tuple)):
        sep = ",\n" if len(value) > 50 else ","
        return "{" + sep.join(map(lua, value)) + "}"
    if isinstance(value, str):
        check(all(ord(c) >= 32 or c in "\n\r\t" for c in value), "control character")
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def read_tables(path):
    with zipfile.ZipFile(path) as z:
        tables = {}
        for key, (count, width) in TABLES.items():
            name = f"{key}.stc"
            raw = z.read(name)
            rows = parse_stc(z, name)["rows"]
            check(struct.unpack_from("<HIIB", raw) == (key, len(raw)-6, count, width), name)
            check(len(rows) == len({r[0] for r in rows}) == count, name + " count")
            check(all(len(r) == width for r in rows), name + " shape")
            tables[key] = rows
        missions = {r[0] for r in parse_stc(z, "5016.stc")["rows"]}
    db = {k: {r[0]: r for r in rows} for k, rows in tables.items()}
    for key, col, empty in [(5250, 5, 17), (5251, 7, 21)]:
        rows = tables[key]
        check(sum(r[col] == "" for r in rows) == empty, "default unlock")
        check(sum("," in r[col] for r in rows) == 5, "multi unlock")
        check(all(n.isdigit() and int(n) in missions for r in rows if r[col]
                  for n in r[col].split(",")), "missing mission")
    check(db[5251][10][2] == "11404" and db[5251][10][7] == "11418", "#10")
    check(db[5251][48][2] == "BGM_Room", "#48")
    check(db[5251][209][2] == "BGM_No_Why" and db[5251][209][6:] == [13, "11986", 236], "#209")
    check(db[5044][747][18] == "2021white_Factory_Old ", "#747")
    row = db[5044][1461]
    check(row[1] == "11983" and row[17] == 3 and
          row[3] == "-77-A-34,-77-A-36,-77-A-38,-77-A-40,-77-A-42", "#1461")
    check([db[5186][i][1] for i in (46, 47, 48)] == ["-75", "-76", "-78"], "campaigns")
    check(sum(r[26] for r in tables[5090]) == 69, "enemy split")
    check(len({r[3] for r in tables[5250]}) == 104, "duplicate CG")
    check(len({r[2] for r in tables[5251]}) == 209, "duplicate logical track")
    return tables


def manifest(data):
    env = UnityPy.load(data)
    obj, = (o for o in env.objects if o.type.name == "MonoBehaviour")
    raw = obj.get_raw_data()
    hd, sc, groups, enc, off = trim_manifest.parse(raw)
    check(0 < off < len(raw) and trim_manifest.serialize(hd, sc, groups, enc) == raw[:off],
          "ResData model or tail")
    return env, obj, hd, sc, groups, enc, raw[off:]


class Mobile:
    def __init__(self, build, cdn):
        self.build, self.cdn = build, cdn
        _, _, _, sc, groups, _, _ = manifest((build / "ResConfigLocal").read_bytes())
        check(str(sc["resVison"]) == "190325", "wrong mobile version")
        self.rows = {r["assetBundleName"]: r for group in ("Base", "Add") for r in groups[group]}
        self.audio = groups["bytes"]
        self.files = defaultdict(list)
        for base in (build / "android3060", build, cdn):
            for p in sorted(base.glob("*.ab")):
                self.files[p.stat().st_size].append(p)
        self.checked = {}

    def bundle(self, name):
        row = self.rows[name]
        for p in self.files[row["sizeOriginal"]]:
            buf = p.read_bytes()
            if file_hash(buf) != row["fileHash"]:
                continue
            env = UnityPy.load(buf)
            ob, = (o for o in env.objects if o.type.name == "AssetBundle")
            ab = ob.read()
            check(int(ob.assets_file.target_platform) == 13 and ab.m_Name == name, name)
            self.checked[name] = digest(buf)
            return ab
        raise FileNotFoundError(name)


def utf_rows(buf):
    """Read only CRI @UTF metadata. Sound data is never decoded or emitted."""
    check(buf[:4] == b"@UTF", "bad ACB metadata")
    size, _, ro, so, data, _, cols, stride, count = struct.unpack_from(">IHHIIIHHI", buf, 4)
    ro, so, data = ro+8, so+8, data+8
    check(32 <= ro <= ro+stride*count <= so <= data <= size+8 <= len(buf), "ACB offsets")

    def string(i):
        return buf[so+i:buf.index(0, so+i, data)].decode("utf8")

    def value(t, pos):
        if t == 11:
            i, n = struct.unpack_from(">II", buf, pos)
            check(data+i+n <= size+8, "ACB span")
            return memoryview(buf)[data+i:data+i+n], pos+8
        fmt = ">" + "BbHhIiQqfdI"[t]
        v, = struct.unpack_from(fmt, buf, pos)
        return (string(v) if t == 10 else v), pos+struct.calcsize(fmt)

    pos, fields, base = 32, [], {}
    for _ in range(cols):
        if not buf[pos]:
            pos += 3
        mode, typ = divmod(buf[pos], 16)
        key = string(struct.unpack_from(">I", buf, pos+1)[0])
        pos += 5
        if mode == 5:
            fields.append((key, typ))
        elif mode == 3:
            base[key], pos = value(typ, pos)
        else:
            check(mode == 1, "ACB storage")
            base[key] = "" if typ == 10 else 0
    check(pos <= ro, "ACB fields")
    for i in range(count):
        row, pos = base.copy(), ro+i*stride
        for key, typ in fields:
            row[key], pos = value(typ, pos)
        check(pos == ro+(i+1)*stride, "ACB row")
        yield row


def audio_map(mobile, music, report):
    template, = (x.asset.read().m_Script for key, x in mobile.bundle("asset_textes").m_Container
                 if Path(key).stem == "audiotemplate")
    mapping = defaultdict(set)
    for line in template.splitlines():
        if line.startswith("AudioBGM|"):
            fields = line.split("|")
            if len(fields) == 4 and fields[3].strip() == "BGM":
                mapping[fields[1]].add(fields[2])
    check(template.splitlines().count("AudioBGM|BGM_Room|BGM_Room|BGM") >= 2
          and mapping["BGM_Room"] == {"BGM_Room"}, "#48 template")
    by_cue = defaultdict(set)
    for item in mobile.audio:
        path = mobile.build / "audio_extra" / item["fileName"]
        if not path.is_file():
            path = mobile.cdn / item["resname"]
        raw = path.read_bytes()
        check(file_hash(raw) == item["fileHash"] and len(raw) == item["sizeOriginal"], item["fileName"])
        if item["fileName"].endswith(".acb"):
            head, = utf_rows(raw)
            for cue in utf_rows(bytes(head["CueNameTable"])):
                by_cue[cue["CueName"]].add(item["fileName"])
    # Retain reversible mappings for restoring the original scene track too.
    cues = {logic: next(iter(v)) for logic, v in mapping.items() if len(v) == 1}
    resolved = {}
    for row in music:
        name = row[2]
        cue = cues[name]
        bank, = by_cue[cue]
        resolved[row[0]] = [name, cue, bank]
    check(resolved[10][1] == "BGM_23S_ED" and resolved[209][2] == "BGM_No Why.acb", "cue aliases")
    check(len({r[2] for r in resolved.values()}) == 209, "duplicate ACB")
    report.update(audio_files=len(mobile.audio), cue_hits=len(resolved), cues=resolved)
    return cues


def pc_layout(pc):
    """Export geometry and UI references only, keeping the 506 scene root."""
    scripts = {o.path_id: o.read().m_ClassName
               for o in UnityPy.load((pc/"globalgamemanagers.assets").read_bytes()).objects
               if o.type.name == "MonoScript"}
    env = UnityPy.load((pc/"resources.assets").read_bytes())
    scene, = env.files.values()
    objects = scene.objects
    pages = {}
    required = set()

    def xy(v):
        return [round(v.x, 3), round(v.y, 3)]

    def visit(oid, parent=0, path=""):
        go = objects[oid].read()
        name = go.m_Name
        path = path + "/" + name
        kind, asset, value, color, label = "node", "", 0, [], ""
        for ref in go.m_Component:
            obj = objects[ref.component.m_PathID]
            if obj.type.name in ("RectTransform", "Transform"):
                tr = obj.read()
            if obj.type.name != "MonoBehaviour":
                continue
            raw = obj.get_raw_data()
            typ = scripts.get(struct.unpack_from("<q", raw, 20)[0])
            if typ == "ExButton":
                kind = "button"
            if typ not in ("ExImage", "Image", "ExText", "Text"):
                continue
            asset_id = struct.unpack_from("<q", raw, 72)[0]
            asset = objects[asset_id].read().m_Name if asset_id else ""
            if asset and (page != "Entrance" or "/Entrance/" in path):
                required.add(asset)
            value = struct.unpack_from("<i", raw, 80)[0]
            color = [round(v, 4) for v in struct.unpack_from("<4f", raw, 44)]
            if typ.endswith("Text"):
                kind = "text"
                n = struct.unpack_from("<I", raw, 124)[0]
                label = raw[128:128+n].decode("utf8")
            elif kind != "button":
                kind = "image"
        if page != "Entrance" or "/Entrance" in path:
            geom = sum((xy(v) for v in (tr.m_AnchorMin, tr.m_AnchorMax, tr.m_Pivot,
                                       tr.m_AnchoredPosition, tr.m_SizeDelta, tr.m_LocalScale)), [])
            geom += [round(getattr(tr.m_LocalRotation, a), 6) for a in "xyzw"]
            if page == "Entrance":
                rows.append([parent, name, kind, geom, asset, value, color, label, bool(go.m_IsActive)])
                parent = len(rows)
            else:
                # Keep named frame measurements. Dynamic content uses 506 ScrollRects.
                # Four equalizer bars have the same GameObject name.
                tag, index = path, 1
                while tag in rows:
                    index += 1
                    tag = f"{path}[{index}]"
                rows[tag] = geom
        for child in tr.m_Children:
            visit(objects[child.m_PathID].read().m_GameObject.m_PathID, parent, path)

    for page, pid in PAGES.items():
        rows = [] if page == "Entrance" else {}
        visit(pid)
        pages[page] = rows
    check(sum(n[2] == "button" for n in pages["Entrance"]) == 19, "PC buttons")
    check([len(pages[k]) for k in PAGES] == [142, 81, 38, 43], "PC layout changed")
    return pages, required


def asset_map(mobile, tables, report):
    out = {}
    for ab_name in ["atlasclips_illustratedbook", "atlasclips_common", "atlasclips_griffinlogo",
                    "asset_fonts"] + sorted(n for n in mobile.rows if n.startswith("resource_avgtexture")):
        ab = mobile.bundle(ab_name)
        for path, ref in ab.m_Container:
            kind = ref.asset.type.name
            if kind not in ("Font", "Sprite", "Texture2D"):
                continue
            if ab_name.startswith("resource_avgtexture"):
                if kind != "Texture2D":
                    continue
                obj = ref.asset.read()
                check(max(len(obj.image_data or b""), getattr(obj.m_StreamData, "size", 0)) > 0, path)
                key = obj.m_Name.lower()
            elif kind == "Font" or kind == "Sprite":
                key = ref.asset.read().m_Name
            else:
                continue
            out.setdefault(key, [ab_name, path, kind])
        del ab
        gc.collect()
    check(all(out[k][2] == "Font" for k in FONTS), "mobile fonts")
    names = set(FONTS)
    for key, col, hits in [(5250, 3, 104), (5251, 5, 209), (5044, 18, 1071)]:
        refs = [r[col].strip().lower() for r in tables[key] if r[col].strip() not in ("", "无")]
        missing = {n for n in refs if n not in out or out[n][2] != "Texture2D"}
        check(not missing and len(refs) == hits, f"{key} {len(refs)} missing {sorted(missing)[:4]}")
        if key == 5251:
            check(len(set(refs)) == 35, "music covers")
        report[f"textures_{key}"] = [len(refs), len(set(refs))]
        names.update(refs)
    for name, row in out.items():
        if row[0] == "atlasclips_illustratedbook" or name in ("透明", "白色块", "格里芬徽章透明", "backIcon"):
            names.add(name)
    return {k: out[k] for k in names}


def texts(mobile, tables, report):
    wanted = {"story_playback", "music_collection", "cg_collection", "story_util"}
    lang = {}
    for k, ref in mobile.bundle("asset_texttable").m_Container:
        if Path(k).stem in wanted:
            for line in ref.asset.read().m_Script.splitlines():
                name, sep, value = line.partition(",")
                if sep:
                    lang[name] = value
    for key, cols in [(5186, (2, 10)), (5250, (1, 2)), (5251, (3, 4))]:
        for row in tables[key]:
            for col in cols:
                check(row[col] in lang and (lang[row[col]] or (key, row[0], col) == (5250, 35, 1)),
                      row[col])
    check(lang["cg_collection-10000035"] == "", "CG #35")
    scripts = [s.lower() for r in tables[5044] if r[3] for s in r[3].split(",")]
    paths = {p for p, _ in mobile.bundle("asset_textavg").m_Container}
    check(len(scripts) == 1569 and all(f"assets/resources/dabao/avgtxt/{s}.txt" in paths
                                      for s in scripts), "AVG scripts")
    report.update(segments=len(scripts), chapter_labels=51, cg_labels=208, music_labels=418)


def generate(args):
    tables = read_tables(args.stc)
    report = {"stc_sha256": digest(args.stc.read_bytes()), "counts": {k: len(v) for k,v in tables.items()}}
    mobile = Mobile(args.build, args.cdn)
    texts(mobile, tables, report)
    assets = asset_map(mobile, tables, report)
    cues = audio_map(mobile, tables[5251], report)
    gc.collect()
    layout, required = pc_layout(args.pc)
    check(not (required - assets.keys()), f"missing sprite or font {sorted(required - assets.keys())}")
    report.update(bundles=mobile.checked, geometry={k: len(v) for k, v in layout.items()},
                  sprite_paths=sum(r[2] == "Sprite" for r in assets.values()),
                  pc_refs_found=len(required & assets.keys()))
    data = {"schema": 1, "revision": report["stc_sha256"], "tables": tables, "assets": assets,
            "layout": layout, "cues": cues}
    buf = ("-- Generated by tools/gen_illustratedbook_data.py. STC c0 is row[1].\n"
           "local util = require 'xlua.util'\nutil.GF0158Data = " + lua(data) + "\n").encode()
    report["lua_sha256"] = digest(buf)
    dest = PATCHES / "IllustratedBookData.lua"
    if args.check:
        check(dest.read_bytes() == buf, "side tables out of date")
    else:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(buf)
    logs = ROOT / "logs"
    logs.mkdir(exist_ok=True)
    (logs / "data.json").write_bytes(json.dumps(report, ensure_ascii=False, indent=2).encode())
    print("PASS GF-0158", report["counts"], report["geometry"], report["lua_sha256"])


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for arg in ("stc", "build", "cdn", "pc"):
        ap.add_argument("--" + arg, type=Path, required=True)
    ap.add_argument("--check", action="store_true")
    generate(ap.parse_args())
