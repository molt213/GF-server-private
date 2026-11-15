"""r45: null out the two particle material refs in resourceavglanguage.ab.

Surgery (from the r45 ask + read-only findings):
  - playerreturn.prefab has 2 ParticleSystemRenderer whose m_Materials[0]
    points at LTCX_curve02 (pathID 4733161651387407330) / LTCX_smoke
    (pathID -60341661554505096), both via external[2] = assetparticlesother.ab.
    Those materials use assetshader.ab 'SharpShader/sfx/mask'+'sfx/all' which
    only ship a platform-4 (PC) blob -> client (needs platform 5) crashes.
  - Fix: set those PPtrs to (0,0). The bundle already contains (0,0) material
    refs elsewhere (the Vedio MeshRenderer), so the client engine tolerates it.
    Leave everything else alone: PlayableDirectors, Animator, timeline
    bindings, the AssetBundle m_PreloadTable (per ask), other renderers.

Fallback (per ask): if nulling is unsafe we'd swap to a platforms=[5]
material inside this bundle -- NOT needed; nulling is the primary path and
matches the existing (0,0) precedent in the same prefab.

Manifest: refresh_bundle_entry-style update on server/data/cdn/ResConfigLocal
(fileHash=sha1-dashed, size, crc=0, resVison+1), same as
tools/patch_bundle_shader.py:246-268 / tools/trim_manifest.py.

Usage: python tools/patch_avglanguage_nullmats.py [--dry]
"""
import argparse
import gc
import hashlib
import json
import os
import pathlib
import re
import shutil
import sys

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
CDN = pathlib.Path(ROOT, "server", "data", "cdn").resolve()
ANDROID = pathlib.Path(CDN, "android3060").resolve()
SHELL = CDN / "ResConfigLocal"
BACKUP_DIR = pathlib.Path(CDN, "_bak_android")
TMP_BACKUP = pathlib.Path(ROOT, ".tmp", "r45", "backup")

BUNDLE = ANDROID / ("vgbqBEDeRefsdsP5lS85QcobUPQLJ4Qt8qtrMEKHT4xJoK93fuAUFLKuNtSyTP4"
                    "resourceavglanguage.ab")
EXPECT_SHA256 = "963d49d1c69394d232825036d3efa04bc2cfe9ab5b74727122fd8c9fe1281d5e"

# renderer path_id -> material path_id to null (external file_id checked too)
TARGETS = {
    -4220568345106390683: 4733161651387407330,   # LTCX_curve02
    1190719150296000130: -60341661554505096,     # LTCX_smoke
}
EXT_FILE_ID = 2  # -> assetparticlesother.ab

CONTAINER_ROOT_PID = -1034384152979992353  # container entry GO 'PlayerReturn'
MAIN_ROOT_PD_PID = -5161212968641608844    # root PlayableDirector
EXPECT_GO = 1997

sys.path.insert(0, BASE)
import trim_manifest as tm  # noqa: E402


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def type_counts(env):
    d = {}
    for o in env.objects:
        d[o.type.name] = d.get(o.type.name, 0) + 1
    return d


def snapshot(env):
    """Everything we compare before/after."""
    snap = {"types": type_counts(env)}
    snap["mats"] = {}      # material path_id -> (m_Name, m_Shader)
    snap["rend"] = {}      # renderer path_id -> m_Materials
    snap["pd"] = {}        # PlayableDirector path_id -> len(m_SceneBindings)
    for o in env.objects:
        if o.type.name == "Material":
            tt = o.read_typetree()
            snap["mats"][o.path_id] = (tt.get("m_Name"), dict(tt["m_Shader"]))
        elif o.type.name == "ParticleSystemRenderer":
            tt = o.read_typetree()
            snap["rend"][o.path_id] = [dict(x) for x in tt["m_Materials"]]
        elif o.type.name == "PlayableDirector":
            tt = o.read_typetree()
            snap["pd"][o.path_id] = len(tt["m_SceneBindings"])
    return snap


def null_pptrs(env, dry):
    """Null every m_Materials entry matching the 2 targets on the 2 renderers."""
    hits = []
    for o in env.objects:
        if o.type.name != "ParticleSystemRenderer":
            continue
        want_mat = TARGETS.get(o.path_id)
        if want_mat is None:
            continue
        tt = o.read_typetree()
        changed = 0
        for i, p in enumerate(tt["m_Materials"]):
            if p["m_FileID"] == EXT_FILE_ID and p["m_PathID"] == want_mat:
                if not dry:
                    tt["m_Materials"][i] = {"m_FileID": 0, "m_PathID": 0}
                changed += 1
        hits.append((o.path_id, want_mat, changed))
        if not dry and changed:
            o.save_typetree(tt)
    return hits


def raw_mono_name(o):
    """MonoBehaviour raw m_Name (same trick as patch_bundle_shader.py:111)."""
    raw = o.get_raw_data()
    if len(raw) < 32:
        return None
    n = int.from_bytes(raw[28:32], "little", signed=True)
    if not (0 < n <= 64) or 32 + n > len(raw):
        return None
    try:
        return raw[32:32 + n].decode("utf-8")
    except UnicodeDecodeError:
        return None


def find_resdata(env):
    monos = [o for o in env.objects if o.type.name == "MonoBehaviour"]
    for o in monos:
        try:
            if o.read().m_Name == "ResData":
                return o
        except Exception:
            continue
    for o in monos:
        if raw_mono_name(o) == "ResData":
            return o
    return None


def count_refs_outside_preload(env, mat_pids):
    """Count PPtr refs to the 2 materials in every object EXCEPT the
    AssetBundle object's m_PreloadTable (ask: leave preload untouched)."""
    hits = []
    for o in env.objects:
        if o.type.name == "AssetBundle":
            continue
        try:
            tt = o.read_typetree()
        except Exception:
            hits.append((o.path_id, o.type.name, "typetree-fail", None))
            continue
        found = []

        def walk(v):
            if isinstance(v, dict):
                if set(v) >= {"m_FileID", "m_PathID"} and v.get("m_PathID") in mat_pids \
                        and v.get("m_FileID") == EXT_FILE_ID:
                    found.append(v["m_PathID"])
                for vv in v.values():
                    walk(vv)
            elif isinstance(v, list):
                for vv in v:
                    walk(vv)

        walk(tt)
        if found:
            hits.append((o.path_id, o.type.name, None, sorted(set(found))))
    return hits


def verify(path, before, label):
    env = UnityPy.load(str(path))
    after = snapshot(env)
    errs = []

    # 1. object counts unchanged
    if after["types"] != before["types"]:
        diff = {k: (before["types"].get(k), after["types"].get(k))
                for k in set(before["types"]) | set(after["types"])
                if before["types"].get(k) != after["types"].get(k)}
        errs.append("type counts changed: %s" % diff)
    if after["types"].get("GameObject") != EXPECT_GO:
        errs.append("GameObject count %s != %d"
                    % (after["types"].get("GameObject"), EXPECT_GO))

    # 2. container entry prefab still parses
    try:
        go = next(o for o in env.objects if o.path_id == CONTAINER_ROOT_PID)
        gtt = go.read_typetree()
        if go.type.name != "GameObject":
            errs.append("container pid %d is %s" % (CONTAINER_ROOT_PID, go.type.name))
        comps = gtt["m_Component"]
        for c in comps:
            cid = c["component"]["m_PathID"]
            co = next(o for o in env.objects if o.path_id == cid)
            co.read_typetree()
        log("%s: container GO %r parses, %d components read OK"
            % (label, gtt.get("m_Name"), len(comps)))
    except Exception as e:
        errs.append("container prefab parse failed: %r" % e)

    # 3. targets really nulled
    for pid, want in TARGETS.items():
        mats = after["rend"].get(pid)
        if not mats or mats[0] != {"m_FileID": 0, "m_PathID": 0}:
            errs.append("renderer %d m_Materials not nulled: %s" % (pid, mats))

    # 4. no other refs to the 2 materials (outside AssetBundle preload)
    refs = count_refs_outside_preload(env, set(TARGETS.values()))
    if refs:
        errs.append("refs to LTCX_curve02/LTCX_smoke still present: %s" % refs)

    # 5. other materials' shaders untouched
    if after["mats"] != before["mats"]:
        errs.append("material shader refs changed: %s -> %s"
                    % (before["mats"], after["mats"]))

    # 6. PlayableDirectors / timeline intact
    if after["pd"] != before["pd"]:
        errs.append("PlayableDirector bindings changed: %s -> %s"
                    % (before["pd"], after["pd"]))
    if MAIN_ROOT_PD_PID not in after["pd"]:
        errs.append("main-root PlayableDirector %d missing" % MAIN_ROOT_PD_PID)

    # 7. preload table still carries the 2 entries (ask: do not touch)
    abo = next(o for o in env.objects if o.type.name == "AssetBundle")
    abtt = abo.read_typetree()
    pre = [p["m_PathID"] for p in abtt["m_PreloadTable"]]
    for want in TARGETS.values():
        if want not in pre:
            errs.append("preload entry for %d missing (should be untouched)" % want)

    log("%s: types=%s" % (label, {k: after["types"][k] for k in
                                  ("GameObject", "ParticleSystemRenderer",
                                   "PlayableDirector", "Material")}))
    return errs


def refresh_manifest(bundle_path, content_key):
    raw = SHELL.read_bytes()
    env = UnityPy.load(str(SHELL))
    target = find_resdata(env)
    if target is None:
        raise SystemExit("ResConfigLocal has no ResData")
    head, sc, lists, enc, tail_off = tm.parse(target.get_raw_data())
    hit = 0
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            if norm(it.get("assetBundleName") or "") != norm(content_key):
                continue
            fh = tm.sha1_dashed(str(bundle_path))
            old = (it.get("fileHash"), it.get("sizeCompress"))
            it["fileHash"] = fh
            it["fileHashs"] = [fh]
            it["crc"] = 0
            it["sizeOriginal"] = bundle_path.stat().st_size
            it["sizeCompress"] = bundle_path.stat().st_size
            log("manifest entry %s [%s]: fileHash %s -> %s, size %s -> %d"
                % (it["assetBundleName"], lst, old[0], fh, old[1],
                   bundle_path.stat().st_size))
            hit += 1
    if hit != 1:
        raise SystemExit("manifest has %d entries for %s (want 1)" % (hit, content_key))
    shutil.copyfile(SHELL, TMP_BACKUP / "ResConfigLocal.pre_patch.bak")
    if not (BACKUP_DIR / "ResConfigLocal.pre_shaderswap.bak").exists():
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(SHELL, BACKUP_DIR / "ResConfigLocal.pre_shaderswap.bak")
    sc["resVison"] = str(int(sc["resVison"]) + 1)
    new_raw = tm.serialize(head, sc, lists, enc) + raw[tail_off:]
    target.set_raw_data(new_raw)
    # same as tools/patch_bundle_shader.py:265-266
    SHELL.write_bytes(env.file.save(packer="lz4"))
    log("manifest written: resVison=%s" % sc["resVison"])
    # reload check
    chk = UnityPy.load(str(SHELL))
    t2 = find_resdata(chk)
    if t2 is None:
        raise SystemExit("manifest reload: ResData unreadable")
    h2, s2, l2, e2, o2 = tm.parse(t2.get_raw_data())
    log("manifest reload OK: resVison=%s" % s2["resVison"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    cur = sha256_file(BUNDLE)
    already = None
    if cur != EXPECT_SHA256:
        # not the audited file: only acceptable if it's our own patched output
        env = UnityPy.load(str(BUNDLE))
        already = null_pptrs(env, True)
        if all(h[2] == 0 for h in already):
            before = snapshot(env)
            log("bundle already patched (sha256=%s); bundle stage skipped" % cur)
        else:
            raise SystemExit("bundle sha256 mismatch and not patched: %s" % cur)

    if already is None:
        env = UnityPy.load(str(BUNDLE))
        before = snapshot(env)
        log("before: types=%s" % {k: before["types"][k] for k in
                                  ("GameObject", "ParticleSystemRenderer",
                                   "PlayableDirector", "Material")})
        sfile = next(v for v in env.file.files.values()
                     if type(v).__name__ == "SerializedFile")
        # m_FileID=N -> externals[N-1] (Unity rule); measured: external[1]
        # (== m_FileID 2) is cab-ec52ce25... = assetparticlesother.ab's CAB
        exts = sfile.externals
        ext2 = str(exts[EXT_FILE_ID - 1].path)
        if "ec52ce25772b4a9e7a6192e86ec99712" not in ext2.lower():
            raise SystemExit("m_FileID %d -> external %r, expected "
                             "cab-ec52ce25... (assetparticlesother)"
                             % (EXT_FILE_ID, ext2))
        log("external check OK: m_FileID %d -> %s" % (EXT_FILE_ID, ext2))
        hits = null_pptrs(env, a.dry)
        log("null hits: %s" % hits)
        if any(h[2] == 0 for h in hits):
            raise SystemExit("a target renderer had no matching PPtr: %s" % hits)
        if a.dry:
            log("[dry] no writes")
            return
        data = env.file.save(packer="lz4")
        del env
        gc.collect()
        # in-place write (os.replace hits WinError 5, same as M32/M33 tools)
        BUNDLE.write_bytes(data)
        log("bundle written: %d bytes (was %d)"
            % (BUNDLE.stat().st_size, len(open(TMP_BACKUP / BUNDLE.name, 'rb').read())))

    # post-write self-check
    errs = verify(BUNDLE, before, "after")
    if errs:
        # restore from backup before bailing
        shutil.copyfile(TMP_BACKUP / BUNDLE.name, BUNDLE)
        raise SystemExit("verify FAILED, restored backup: %s" % errs)
    log("bundle verify OK: %d bytes" % BUNDLE.stat().st_size)

    # manifest
    refresh_manifest(BUNDLE, "resourceavglanguage")


if __name__ == "__main__":
    main()
