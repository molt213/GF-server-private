"""Rebuild the deleted D:\\claude\\gf\\port\\out reverse-engineering assets.

Sources (all still on disk):
  gfserver/apk_cn/lib/arm64-v8a/libil2cpp.so   ELF, .rela.dyn, Il2CppType table
  gfserver/tools/meta_mem2.bin                 decrypted in-memory global-metadata
  gfserver/server/data/cdn/stc_package.zip     250 .stc tables
  port/out/symmap.npz                          surviving method map

Outputs under D:\\claude\\gf\\port\\out:
  arm64-v8a_libil2cpp.so
  metadata.memfix.dat, metadata.final.dat
  cg_roff.npy, cg_radd.npy
  symmap.tsv
  typed_inventory.v2.tsv
  stc/stc_package.zip
  stc/tables2/<id>.json  (250 tables)
  stc/tables2/_columns.json, _index.json, unpack_seqs_cfg.json

Run:
  python gfserver/tools/rebuild_port_assets.py
"""
from __future__ import annotations

import json
import os
import shutil
import struct
import sys
import zipfile
from pathlib import Path

import numpy as np

ROOT = Path(r"D:\claude\gf")
PORT = ROOT / "port" / "out"
SO_SRC = ROOT / "gfserver" / "apk_cn" / "lib" / "arm64-v8a" / "libil2cpp.so"
META_SRC = ROOT / "gfserver" / "tools" / "meta_mem2.bin"
ZIP_SRC = ROOT / "gfserver" / "server" / "data" / "cdn" / "stc_package.zip"
SERVER_META = ROOT / "gfserver" / "server" / "data" / "stc" / "_table_meta.json"

SO = PORT / "arm64-v8a_libil2cpp.so"
META = PORT / "metadata.memfix.dat"
META_FINAL = PORT / "metadata.final.dat"
ZIP = PORT / "stc" / "stc_package.zip"
TABLES = PORT / "stc" / "tables2"
TYPED = PORT / "typed_inventory.v2.tsv"
SYM = PORT / "symmap.tsv"
CG_OFF = PORT / "cg_roff.npy"
CG_ADD = PORT / "cg_radd.npy"

SECTIONS = [
    "stringLiteral", "stringLiteralData", "string", "events", "properties",
    "methods", "parameterDefaultValues", "fieldDefaultValues",
    "fieldAndParameterDefaultValueData", "fieldMarshaledSizes", "parameters",
    "fields", "genericParameters", "genericParameterConstraints",
    "genericContainers", "nestedTypes", "interfaces", "vtableMethods",
    "interfaceOffsets", "typeDefinitions", "rgctxEntries", "images",
    "assemblies", "metadataUsageLists", "metadataUsagePairs", "fieldRefs",
    "referencedAssemblies", "attributesInfo", "attributeTypes",
    "unresolvedVirtualCallParameterTypes", "unresolvedVirtualCallParameterRanges",
    "windowsRuntimeTypeNames", "windowsRuntimeStrings",
]

TYPE_CHAR = {0x05: "i", 0x08: "i", 0x0B: "s", 0x09: "f", 0x01: "b"}
FIELD_CHAR = {"int": "i", "uint": "i", "long": "i", "ulong": "i",
              "short": "i", "ushort": "i", "byte": "i", "sbyte": "i",
              "string": "s", "float": "f", "double": "f", "bool": "b",
              "System.Int32": "i", "System.UInt32": "i", "System.Int64": "i",
              "System.UInt64": "i", "System.Int16": "i", "System.UInt16": "i",
              "System.Byte": "i", "System.SByte": "i",
              "System.String": "s", "System.Single": "f",
              "System.Double": "f", "System.Boolean": "b"}
TYPES_VA = 0x7479040

IL2CPP_TYPE = {
    0x01: "void", 0x02: "bool", 0x03: "char", 0x04: "sbyte", 0x05: "byte",
    0x06: "short", 0x07: "ushort", 0x08: "int", 0x09: "uint", 0x0A: "long",
    0x0B: "ulong", 0x0C: "float", 0x0D: "double", 0x0E: "string",
    0x0F: "ptr", 0x10: "byref", 0x11: "valuetype", 0x12: "class",
    0x13: "var", 0x14: "array", 0x15: "genericinst", 0x16: "typedbyref",
    0x18: "intptr", 0x19: "uintptr", 0x1B: "fnptr", 0x1C: "object",
    0x1D: "szarray", 0x1E: "mvar", 0x1F: "cmod_reqd", 0x20: "cmod_opt",
    0x21: "internal", 0x40: "modifier", 0x41: "sentinel", 0x45: "pinned",
}


def log(msg: str) -> None:
    print(msg, flush=True)


def ensure_base_files() -> None:
    PORT.mkdir(parents=True, exist_ok=True)
    TABLES.mkdir(parents=True, exist_ok=True)
    (PORT / "stc").mkdir(parents=True, exist_ok=True)
    for src, dst in ((SO_SRC, SO), (ZIP_SRC, ZIP), (META_SRC, META),
                     (META_SRC, META_FINAL)):
        if dst.exists() and dst.stat().st_size == src.stat().st_size:
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        log("copied %s" % dst)


class Elf:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.raw = path.read_bytes()
        b = self.raw
        self.e_phoff = struct.unpack_from("<Q", b, 0x20)[0]
        self.e_phentsize, self.e_phnum = struct.unpack_from("<HH", b, 0x36)
        self.e_shoff = struct.unpack_from("<Q", b, 0x28)[0]
        self.e_shentsize, self.e_shnum, self.e_shstrndx = struct.unpack_from(
            "<HHH", b, 0x3A)
        self.segments = []
        for i in range(self.e_phnum):
            o = self.e_phoff + i * self.e_phentsize
            p_type, p_flags = struct.unpack_from("<II", b, o)
            p_off, p_va, _pa, p_fsz, _msz = struct.unpack_from(
                "<QQQQQ", b, o + 8)
            if p_type == 1:
                self.segments.append((p_va, p_fsz, p_off, p_flags))
        self.sections = []
        for i in range(self.e_shnum):
            o = self.e_shoff + i * self.e_shentsize
            name, typ, flags, addr, offset, size, link, info, align, entsize = \
                struct.unpack_from("<IIQQQQIIQQ", b, o)
            self.sections.append({
                "name_off": name, "type": typ, "flags": flags, "addr": addr,
                "offset": offset, "size": size, "link": link, "info": info,
                "align": align, "entsize": entsize,
            })
        shstr = self.sections[self.e_shstrndx]
        base = shstr["offset"]

        def sname(n: int) -> str:
            s = base + n
            e = b.find(b"\0", s)
            return b[s:e].decode("latin1")

        for sec in self.sections:
            sec["name"] = sname(sec["name_off"])

    def v2o(self, va: int):
        for va0, fsz, off, _fl in self.segments:
            if va0 <= va < va0 + fsz:
                return off + (va - va0)
        return None

    def u64(self, va: int):
        o = self.v2o(va)
        if o is None or o + 8 > len(self.raw):
            return None
        return struct.unpack_from("<Q", self.raw, o)[0]

    def u32(self, va: int):
        o = self.v2o(va)
        if o is None or o + 4 > len(self.raw):
            return None
        return struct.unpack_from("<I", self.raw, o)[0]


class Meta:
    def __init__(self, path: Path) -> None:
        self.raw = path.read_bytes()
        pairs = struct.unpack_from("<66I", self.raw, 8)
        self.off = {}
        self.cnt = {}
        for i, name in enumerate(SECTIONS):
            self.off[name], self.cnt[name] = pairs[2 * i], pairs[2 * i + 1]
        self.n_types = self.cnt["typeDefinitions"] // 100
        self.strtab = self.raw[self.off["string"]:
                               self.off["string"] + self.cnt["string"]]
        self._td_u16 = {}
        for key, rel in (("method_count", 76), ("property_count", 78),
                         ("field_count", 80), ("event_count", 82),
                         ("nested_type_count", 84), ("vtable_count", 86),
                         ("interfaces_count", 88),
                         ("interface_offsets_count", 90)):
            self._td_u16[key] = np.array([
                struct.unpack_from(
                    "<H", self.raw,
                    self.off["typeDefinitions"] + i * 100 + rel)[0]
                for i in range(self.n_types)
            ], dtype=np.int64)

    def s(self, idx: int) -> str:
        if idx <= 0:
            return ""
        e = self.strtab.find(b"\0", idx)
        return self.strtab[idx:e].decode("utf-8", "replace")

    def td(self, i: int) -> dict:
        if not (0 <= i < self.n_types):
            return {}
        rec = self.raw[self.off["typeDefinitions"] + i * 100:
                       self.off["typeDefinitions"] + (i + 1) * 100]
        name, ns, byval, byref, decl, parent = struct.unpack_from("<6i", rec, 0)
        # This build's record is shifted +8 bytes vs. the vanilla 2018.4
        # layout: fieldStart/methodStart live at 44/48, token at 96.
        field_start, method_start = struct.unpack_from("<ii", rec, 44)
        return {
            "nameIndex": name, "namespaceIndex": ns, "byvalTypeIndex": byval,
            "byrefTypeIndex": byref, "declaringTypeIndex": decl,
            "parent": parent, "fieldStart": field_start,
            "methodStart": method_start,
            "token": struct.unpack_from("<I", rec, 96)[0],
        }

    def td_u16(self, name: str) -> np.ndarray:
        return self._td_u16[name]

    def type_name(self, i: int) -> str:
        d = self.td(i)
        if not d:
            return "type#%d" % i
        name = self.s(d["nameIndex"])
        ns = self.s(d["namespaceIndex"])
        return (ns + "." + name) if ns else name

    def i32(self, section: str, k: int, rel: int) -> int:
        stride = {"methods": 52, "fields": 12, "typeDefinitions": 100}.get(
            section, 4)
        return struct.unpack_from(
            "<i", self.raw, self.off[section] + k * stride + rel)[0]

    def fields(self, i: int):
        d = self.td(i)
        fs, fc = d.get("fieldStart", -1), int(self.td_u16("field_count")[i])
        if fs < 0:
            return []
        out = []
        for k in range(fs, fs + fc):
            ni, ti, tok = struct.unpack_from(
                "<iii", self.raw, self.off["fields"] + k * 12)
            out.append((self.s(ni), ti, tok))
        return out


def make_type_at(elf: Elf, meta: Meta):
    def type_at_ptr(p: int, depth: int = 0) -> str:
        data = elf.u64(p)
        bits = elf.u32(p + 8)
        if data is None or bits is None:
            return "?"
        t = (bits >> 16) & 0xFF
        if t in (0x11, 0x12):
            idx = int(data)
            return meta.type_name(idx) if 0 <= idx < meta.n_types else \
                "typedef#%d" % idx
        if t == 0x15:
            gtd = elf.u32(data)
            class_inst = elf.u64(data + 8)
            args = []
            if class_inst:
                argc = elf.u32(class_inst)
                argv = elf.u64(class_inst + 8)
                if argc is not None and argc < 8 and argv:
                    for i in range(argc):
                        pa = elf.u64(argv + 8 * i)
                        if pa and depth < 3:
                            args.append(type_at_ptr(pa, depth + 1))
                        else:
                            args.append("?")
            try:
                base = meta.type_name(int(gtd))
            except Exception:
                base = "gtd#%s" % gtd
            return "%s<%s>" % (base, ",".join(args))
        if t in (0x14, 0x1D):
            elem = elf.u64(data)
            return "%s[]" % (type_at_ptr(elem, depth + 1) if elem else "?")
        if t == 0x0F:
            elem = elf.u64(data)
            return "%s*" % (type_at_ptr(elem, depth + 1) if elem else "?")
        return IL2CPP_TYPE.get(t, "t%d" % t)

    def type_at(tidx: int) -> str:
        p = elf.u64(TYPES_VA + 8 * tidx)
        if p is None:
            return "<no type#%d>" % tidx
        return type_at_ptr(p)

    return type_at


def rebuild_relocations(elf: Elf) -> None:
    sec = next((s for s in elf.sections if s["name"] == ".rela.dyn"), None)
    if sec is None:
        raise SystemExit(".rela.dyn not found")
    n = sec["size"] // 24
    offs, adds = [], []
    for i in range(n):
        o = sec["offset"] + i * 24
        r_offset, r_info, r_addend = struct.unpack_from("<QQq", elf.raw, o)
        if (r_info & 0xFFFFFFFF) == 1027:  # R_AARCH64_RELATIVE
            offs.append(r_offset)
            adds.append(r_addend)
    np.save(CG_OFF, np.asarray(offs, dtype=np.int64))
    np.save(CG_ADD, np.asarray(adds, dtype=np.int64))
    in_use = sum(1 for a in adds if 0x7E5F368 <= a < 0x7E5F368 + 8 * 200000)
    log("cg_roff/cg_radd: %d RELATIVE entries, %d in USAGE_BASE range"
        % (len(offs), in_use))


def rebuild_typed_inventory(meta: Meta, type_at) -> None:
    lines = []
    for k in range(meta.n_types):
        tn = meta.type_name(k)
        for fn, ti, tok in meta.fields(k):
            if fn.startswith("__Hotfix0_") or fn == "_c__Hotfix0_ctor":
                continue
            try:
                ft = type_at(int(ti))
            except Exception:
                ft = "?"
            lines.append("%s\t%s\t%s\t0x%x" % (tn, fn, ft, tok))
    TYPED.write_text("\n".join(lines) + "\n", encoding="utf-8")
    log("typed_inventory.v2.tsv: %d fields, %.1f MB"
        % (len(lines), TYPED.stat().st_size / 1e6))


def rebuild_symmap(meta: Meta) -> None:
    z = np.load(PORT / "symmap.npz")
    va, mi, token = z["va"], z["mi"], z["token"]
    good = np.nonzero(va > 0)[0]
    order = good[np.argsort(va[good], kind="stable")]
    next_va = {}
    for j, i in enumerate(order):
        if j + 1 < len(order):
            next_va[int(i)] = max(4, int(va[order[j + 1]]) - int(va[i]))
        else:
            next_va[int(i)] = 0x4000

    def method_name(i: int) -> str:
        mo = meta.off["methods"] + i * 52
        if mo + 52 > len(meta.raw):
            return "?"
        mname, decl = struct.unpack_from("<ii", meta.raw, mo)
        return "%s::%s" % (meta.type_name(decl), meta.s(mname))

    out = ["name\tgi\ttype\tmethod\tva\tsize\timage\ttoken"]
    for i in order:
        nm = method_name(int(i))
        if "::" in nm:
            typ, meth = nm.split("::", 1)
        else:
            typ, meth = "?", nm
        out.append("%s\t%d\t%s\t%s\t0x%x\t0x%x\t\t0x%x" % (
            nm, int(mi[i]), typ, meth, int(va[i]), next_va[int(i)],
            int(token[i])))
    SYM.write_text("\n".join(out) + "\n", encoding="utf-8")
    log("symmap.tsv: %d methods, %.1f MB" % (len(out) - 1,
                                             SYM.stat().st_size / 1e6))


def parse_stc(z: zipfile.ZipFile, entry: str) -> dict:
    b = z.read(entry)
    if len(b) < 11:
        tid = struct.unpack_from("<H", b, 0)[0] if len(b) >= 2 else \
            int(Path(entry).stem)
        return {"id": tid, "nrows": 0, "ncols": 0, "col_types": "", "rows": []}
    tid, _payload, nrows, ncols = struct.unpack_from("<HIIB", b, 0)
    types = list(b[11:11 + ncols])
    ct = "".join(TYPE_CHAR.get(t, "?") for t in types)
    p = 11 + ncols
    _first_rowid, first_off = struct.unpack_from("<II", b, p)
    ndir = (first_off - p) // 8

    def read_val(t: int, off: int):
        if t == 0x0B:
            ln = struct.unpack_from("<H", b, off + 1)[0]
            return b[off + 3:off + 3 + ln].decode("utf-8", "replace"), off + 3 + ln
        if t == 0x01:
            return bool(b[off]), off + 1
        if t == 0x05:
            return struct.unpack_from("<i", b, off)[0], off + 4
        if t == 0x08:  # int64 in this build (verified on 5040/5041)
            return struct.unpack_from("<q", b, off)[0], off + 8
        if t == 0x09:
            return struct.unpack_from("<f", b, off)[0], off + 4
        raise ValueError("unknown col type %02X" % t)

    rows = []
    for blk in range(ndir):
        _rid, off = struct.unpack_from("<II", b, p + blk * 8)
        if blk + 1 < ndir:
            end = struct.unpack_from("<I", b, p + (blk + 1) * 8 + 4)[0]
        else:
            end = len(b)
        o = off
        while o < end and len(rows) < nrows:
            vals = []
            try:
                for t in types:
                    v, o = read_val(t, o)
                    vals.append(v)
            except (struct.error, ValueError):
                break
            rows.append(vals)
    return {"id": tid, "nrows": nrows, "ncols": ncols, "col_types": ct,
            "rows": rows}


def rewrite_typed_types(overrides: dict) -> None:
    """Replace metadata-derived field types with the .stc column signature.

    A handful of field type indices decode to IL2CPP sentinel/garbage in the
    on-disk image; the table signature is authoritative for serialization.
    """
    if not overrides:
        return
    counters = {}
    out = []
    for line in TYPED.read_text(encoding="utf-8").splitlines():
        p = line.split("\t")
        if len(p) >= 3 and p[0] in overrides:
            i = counters.get(p[0], 0)
            counters[p[0]] = i + 1
            ov = overrides[p[0]]
            if i < len(ov) and ov[i]:
                p[2] = ov[i]
        out.append("\t".join(p))
    TYPED.write_text("\n".join(out) + "\n", encoding="utf-8")
    log("typed_inventory: applied table-signature overrides for %d classes"
        % len(overrides))


def rebuild_stc_tables(meta: Meta) -> None:
    z = zipfile.ZipFile(ZIP)
    entries = {}
    for name in z.namelist():
        base = name.rsplit("/", 1)[-1]
        if base.endswith(".stc") and base[:-4].isdigit():
            entries[int(base[:-4])] = name
    log("stc zip: %d tables" % len(entries))

    # Signature -> classes, using the typed inventory we just wrote.
    typed = {}
    with TYPED.open(encoding="utf-8") as f:
        for line in f:
            p = line.rstrip("\r\n").split("\t")
            if len(p) < 3 or not p[0].startswith("Cmd.Stc"):
                continue
            typed.setdefault(p[0], []).append((p[1], p[2]))
    sig_map = {}
    typed_by = {}
    for cls, fs in typed.items():
        typed_by[cls] = fs
        if cls.startswith("Cmd."):
            typed_by[cls[4:]] = fs
        sig = "".join(FIELD_CHAR.get(t, "?") for _, t in fs)
        sig_map.setdefault(sig, []).append(cls)
    count_map = {}
    for cls, fs in typed.items():
        count_map.setdefault(len(fs), []).append(cls)

    known = {}
    if SERVER_META.exists():
        for tid, meta_row in json.loads(
                SERVER_META.read_text(encoding="utf-8")).items():
            known[int(tid)] = meta_row.get("class")

    index = []
    columns = {}
    unpack = {}
    mismatches = []
    skipped = []
    ambiguous = 0
    type_overrides = {}
    type_names = {"i": "int", "s": "string", "f": "float", "b": "bool"}
    for tid in sorted(entries):
        try:
            t = parse_stc(z, entries[tid])
        except Exception as exc:  # noqa: BLE001
            skipped.append((tid, str(exc)))
            continue
        cls = known.get(tid)
        candidates = sig_map.get(t["col_types"], [])
        if cls is None:
            by_count = count_map.get(t["ncols"], [])
            if len(by_count) == 1:
                cls = by_count[0]
            elif len(candidates) == 1:
                cls = candidates[0]
            elif candidates:
                cls = candidates[0]
                ambiguous += 1
            else:
                cls = None
        cols = None
        if cls:
            if ("Cmd." + cls) in typed_by:
                key = "Cmd." + cls
            elif cls in typed_by:
                key = cls
            else:
                key = None
            if key:
                fs = typed_by[key]
                if len(fs) == t["ncols"]:
                    # Exact field count: positional mapping is authoritative.
                    cols = [n for n, _ in fs]
                    cls = key
                elif len(fs) > t["ncols"]:
                    cand = [n for n, _ in fs[:t["ncols"]]]
                    sig = "".join(FIELD_CHAR.get(ty, "?")
                                  for _, ty in fs[:t["ncols"]])
                    if sig == t["col_types"]:
                        cols = cand
                        cls = key
        if cols is None:
            cols = ["col%d" % i for i in range(t["ncols"])]
        if cls and cls in typed_by:
            ov = type_overrides.setdefault(
                cls, [""] * len(typed_by[cls]))
            for i, ch in enumerate(t["col_types"]):
                if i < len(ov):
                    ov[i] = type_names.get(ch, "")
        obj = {
            "id": t["id"], "nrows": t["nrows"], "ncols": t["ncols"],
            "col_types": t["col_types"], "class": cls, "columns": cols,
            "class_guess": [cls] if cls else [], "rows": t["rows"],
        }
        (TABLES / ("%d.json" % tid)).write_text(
            json.dumps(obj, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8")
        if len(t["rows"]) != t["nrows"]:
            mismatches.append((tid, t["nrows"], len(t["rows"])))
        index.append({"id": t["id"], "types": t["col_types"],
                      "nrows": t["nrows"], "ncols": t["ncols"],
                      "class": cls})
        columns[str(tid)] = {"class": cls, "columns": cols}
        unpack[str(tid)] = {"class": cls, "types": t["col_types"],
                            "signature": t["col_types"], "ncols": t["ncols"]}

    (TABLES / "_index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    (TABLES / "_columns.json").write_text(
        json.dumps(columns, ensure_ascii=False, indent=1), encoding="utf-8")
    (TABLES / "unpack_seqs_cfg.json").write_text(
        json.dumps(unpack, ensure_ascii=False, indent=1), encoding="utf-8")
    rewrite_typed_types(type_overrides)
    log("tables2: %d JSON, %d resolved class, %d ambiguous, %d row mismatches,"
        " %d skipped" % (len(index), sum(1 for x in index if x["class"]),
                         ambiguous, len(mismatches), len(skipped)))
    if mismatches:
        log("row mismatches: %s" % mismatches[:10])
    if skipped:
        log("skipped tables: %s" % skipped[:20])

    # Cross-check the 18 tables the server already uses.
    for tid_s in sorted(known):
        sp = ROOT / "gfserver" / "server" / "data" / "stc" / ("%s.json" % tid_s)
        tp = TABLES / ("%s.json" % tid_s)
        if not sp.exists() or not tp.exists():
            continue
        sd = json.loads(sp.read_text(encoding="utf-8"))
        td = json.loads(tp.read_text(encoding="utf-8"))
        ok = (sd.get("nrows") == td["nrows"] and sd.get("rows") == td["rows"])
        log("  server %s: %s" % (tid_s, "OK" if ok else "MISMATCH"))


def main() -> None:
    ensure_base_files()
    elf = Elf(SO)
    meta = Meta(META)
    log("metadata: %d types, %d fields, %d methods" % (
        meta.n_types, meta.cnt["fields"] // 12, meta.cnt["methods"] // 52))
    type_at = make_type_at(elf, meta)
    rebuild_relocations(elf)
    rebuild_typed_inventory(meta, type_at)
    rebuild_symmap(meta)
    rebuild_stc_tables(meta)
    log("done")


if __name__ == "__main__":
    main()
