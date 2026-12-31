"""capture0.usm 清单补回与 987 行音频契约的只读定向回归测试。

覆盖：
  * 种子末尾 capture0.usm 字段与官方一致，原有 986 行逐字节未变（canonical sha256 固定）；
  * ResConfigLocal bytes=987、resVison=190332，前 986 行 canonical 摘要固定；
  * capture0 裸文件与 .dat 自洽（size/sha1、zip 两条目真实音频且为 STORED）；
  * server/audio_index.py 987 条并与种子/清单一致；
  * Lua 清理模板与活跃 bundle 清理段含 capture0.usm、sizes 与种子同序一致、count==987。
只读，不写盘。
"""
import ast
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(ROOT / "server"))

import audio_dat as AD  # noqa: E402
import dump_manifest as dm  # noqa: E402
import trim_manifest as tm  # noqa: E402

CAP_NAME = "capture0.usm"
CAP_RES = "zug3ALtrxThAiQ0dzL2Dbd7tfsqclI8lx2PLBD8dzhNNf9Z4dVXeWMRNkz7oocapture0usm3060"
CAP_HASH = "E6-06-6D-C7-5B-59-83-4F-94-ED-B0-B5-49-83-89-81-DA-6B-B9-18"
CAP_OFFICIAL = [
    "3D-91-06-F4-6E-0F-81-6C-87-C9-34-FF-92-28-9D-EB-10-C3-6A-36",
    "56-CF-82-F4-BA-CB-AF-7B-21-38-29-08-BE-6E-C1-BD-17-62-23-22",
]
CAP_SIZE = 7749600
CAP_DAT_SHA1 = "DC-48-C7-54-C9-7F-D2-80-3A-12-2A-5F-AE-B7-64-00-D9-C3-BB-FA"
CAP_DAT_SIZE = 15499434
SEED_PREFIX_SHA256 = "e7285e7cf04b5573e1febb2864ce68f135bca020a93bbc39d0a1fbb2de58d981"
MANIFEST_PREFIX_SHA256 = "1ba2d61695a79bd3a8b88a936ee7e3e6dc9c5337cf2b77da11f811861035c3c2"
RES_VISON = "190332"


def need(ok, message):
    if not ok:
        raise AssertionError(message)


def canon_sha(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def check_seed():
    seed = json.loads((TOOLS / "audio_seed_rows.json").read_text(encoding="utf-8"))
    need(len(seed) == 987, "seed rows %d != 987" % len(seed))
    need(len({r["fileName"] for r in seed}) == 987, "seed duplicate fileName")
    need(len({r["resname"] for r in seed}) == 987, "seed duplicate resname")
    expected_last = {
        "fileHash": CAP_HASH,
        "fileHashsOfficial": CAP_OFFICIAL,
        "fileName": CAP_NAME,
        "resname": CAP_RES,
        "sizeOriginal": CAP_SIZE,
    }
    need(seed[-1] == expected_last, "seed last row != capture0.usm official fields")
    need([r["fileName"] for r in seed].count(CAP_NAME) == 1,
         "capture0.usm duplicated in seed")
    need(canon_sha(seed[:986]) == SEED_PREFIX_SHA256,
         "original 986 seed rows changed")
    need(sum(r["fileName"].endswith(".acb") for r in seed) == 954,
         "acb count changed")
    need(sum(r["fileName"].endswith(".usm") for r in seed) == 33,
         "usm count != 33")
    return seed


def check_manifest(seed):
    raw = dm.load_resdata(str(ROOT / "server/data/cdn/ResConfigLocal"))
    _h, sc, lists, _enc, tail = tm.parse(raw)
    need(sc["resVison"] == RES_VISON, "resVison %r != %s" % (sc["resVison"], RES_VISON))
    need(len(raw) - tail == 17624, "manifest tail len changed")
    rows = lists["bytes"]
    need(len(rows) == 987, "manifest bytes rows %d != 987" % len(rows))
    need(canon_sha(rows[:986]) == MANIFEST_PREFIX_SHA256,
         "manifest first 986 bytes rows changed")
    expected_last = {
        "fileName": CAP_NAME,
        "resname": CAP_RES,
        "fileInABC": 0,
        "fileHash": CAP_HASH,
        "fileHashs": [CAP_DAT_SHA1] + CAP_OFFICIAL,
        "sizeOriginal": CAP_SIZE,
        "sizeCompress": CAP_DAT_SIZE,
    }
    need(rows[-1] == expected_last,
         "manifest last row != capture0.usm contract: %r" % (rows[-1],))
    by_name = {r["fileName"]: r for r in rows}
    for s in seed:
        r = by_name.get(s["fileName"])
        need(r is not None, "manifest missing seed row %s" % s["fileName"])
        need(r["resname"] == s["resname"]
             and r["fileInABC"] == 0
             and r["fileHash"] == s["fileHash"]
             and int(r["sizeOriginal"]) == int(s["sizeOriginal"]),
             "manifest row mismatch: %s" % s["fileName"])
        whitelist = [r["fileHashs"][0]] + [
            h for h in s["fileHashsOfficial"] if h != r["fileHashs"][0]]
        need(r["fileHashs"] == whitelist,
             "manifest fileHashs whitelist mismatch: %s" % s["fileName"])
    return rows


def check_capture0_files():
    resdir = ROOT / "server/data/cdn/android3060"
    bare = resdir / CAP_RES
    dat = resdir / (CAP_RES + ".dat")
    need(bare.is_file(), "bare capture0 file missing")
    need(bare.stat().st_size == CAP_SIZE, "bare capture0 size != 7749600")
    need(AD.sha1_dashed_file(str(bare)) == CAP_HASH,
         "bare capture0 sha1 != fileHash")
    need(dat.is_file(), "capture0 .dat missing")
    need(dat.stat().st_size == CAP_DAT_SIZE, "capture0 .dat size mismatch")
    need(AD.sha1_dashed_file(str(dat)) == CAP_DAT_SHA1,
         "capture0 .dat sha1 mismatch")
    with zipfile.ZipFile(dat) as z:
        need(z.namelist() == [CAP_NAME, CAP_NAME + ".bytes"],
             "capture0 .dat entries unexpected: %r" % (z.namelist(),))
        for entry in z.namelist():
            info = z.getinfo(entry)
            need(info.file_size == CAP_SIZE and info.compress_type == zipfile.ZIP_STORED,
                 "capture0 .dat entry %s metadata mismatch" % entry)
            with z.open(entry) as fp:
                digest = AD.protocol_digest(iter(lambda: fp.read(1 << 20), b""))
            need(digest == CAP_HASH,
                 "capture0 .dat entry %s sha1 != fileHash" % entry)


def check_audio_index(seed, manifest_rows):
    src = (ROOT / "server/audio_index.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    rows = ast.literal_eval(next(
        n.value for n in tree.body
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)
        and n.targets[0].id == "AUDIO_ROWS"))
    need(len(rows) == 987, "audio_index rows %d != 987" % len(rows))
    need(rows[CAP_RES] == (CAP_NAME, CAP_SIZE, CAP_HASH, CAP_DAT_SHA1, CAP_DAT_SIZE),
         "audio_index capture0 entry mismatch")
    by_res = {r["resname"]: r for r in manifest_rows}
    for s in seed:
        r = by_res[s["resname"]]
        need(rows[s["resname"]] == (
            r["fileName"], int(r["sizeOriginal"]), r["fileHash"],
            r["fileHashs"][0], int(r["sizeCompress"])),
            "audio_index row mismatch: %s" % s["fileName"])


def check_lua_cleanup(seed):
    section_begin = "-- >>> gf audio stale cleanup begin"
    section_end = "-- <<< gf audio stale cleanup end"
    template = (TOOLS / "_lua_new/commonaudio_pcall.lua").read_text(encoding="utf-8")
    section = template.split(section_begin, 1)[1].split(section_end, 1)[0]
    need(section.count("__GF_AUDIO_SEED_NAMES__") == 1,
         "Lua template missing seed names placeholder")
    need("assert(count == 987 and failed == 0)" in section,
         "Lua template count assertion != 987")
    sizes_text = re.search(r"local sizes = \{([0-9,\s]+)\}", section)[1]
    sizes = [int(n) for n in sizes_text.replace("\n", "").split(",") if n.strip()]
    need(len(sizes) == 987, "Lua template sizes count %d != 987" % len(sizes))
    need(sizes == [int(r["sizeOriginal"]) for r in seed],
         "Lua template sizes not aligned with seed rows")
    need(sizes[-1] == CAP_SIZE, "Lua template last size != 7749600")

    import patch_active_lua as patch
    env = patch.UnityPy.load(str(ROOT / "server/data/cdn/android3060/"
                                   "b8cda06cd1530368cc826d447442e1f7cd67f4f6"
                                   "asset_textlpatch.ab"))
    cont = patch.find_container_map(env)
    pid = cont["assets/resources/dabao/luapatch/3060/"
               "commonaudiocontroller.lua.txt"]
    asset = next(o for o in env.objects if o.path_id == pid)
    text = patch.plain_from_raw(bytes(patch.read_text_raw(asset.read()))).decode("utf-8")
    _before, cleanup = text.split(section_begin, 1)
    cleanup = cleanup.split(section_end, 1)[0]
    expected = section.replace(
        "__GF_AUDIO_SEED_NAMES__", "\n".join(r["fileName"] for r in seed))
    need(cleanup.rstrip() == expected.rstrip(),
         "active bundle cleanup != expanded Lua template")
    names = re.search(r"local names = \[=\[\n(.*?)\n\]=\]", cleanup, re.S)[1].splitlines()
    need(len(names) == 987 and names[-1] == CAP_NAME,
         "active bundle cleanup names != 987 or capture0 not last")
    need(names.count(CAP_NAME) == 1, "capture0.usm duplicated in active cleanup")


def main():
    seed = check_seed()
    manifest_rows = check_manifest(seed)
    check_capture0_files()
    check_audio_index(seed, manifest_rows)
    check_lua_cleanup(seed)
    print("CAPTURE0_MANIFEST_OK 987 rows, resVison=%s, capture0.usm .dat=%d B sha1=%s"
          % (RES_VISON, CAP_DAT_SIZE, CAP_DAT_SHA1))


if __name__ == "__main__":
    main()
