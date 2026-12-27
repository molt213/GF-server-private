"""把 v0.2.2 的 Lua 热修脚本写入**活跃**的 asset_textlpatch 包并同步清单。

背景：
  * 客户端实际下载的 Lua 热修包是
      server/data/cdn/android3060/b8cda06cd1530368cc826d447442e1f7cd67f4f6asset_textlpatch.ab
    （清单条目 asset_textlpatch，hashString=b8cda…）。旧 00a0…assettextlpatch.ab
    是 legacy，patch_cdn_lua.py 仍指向它——不要拿它当活跃包。
  * 包里 TextAsset 的 m_Script 明文用 32 字节循环密钥 XOR 加密；UnityPy 读出
    的 str 必须 encode('utf-8','surrogateescape') 再 XOR 才能无损还原中文/高字节。
  * 620 个 TextAsset 全部保留，只替换容器路径精确匹配的目标脚本（TARGETS 三项：
    3010 PassBuyPassBoxController、3020 CommonCombatSettlementController、
    3060 CommonAudioController 追加欢迎语音对话框段；另自动生成 PatchList.lua
    挂载目标共 4 个）；不改容器条目，只在 PatchList.lua 的 table.insert 区
    （沿用原文件行尾）补挂 patch3060 的 CommonCombatSettlement。

用法：
  python -X utf8 tools/patch_active_lua.py --dry
  python -X utf8 tools/patch_active_lua.py
  python -X utf8 tools/patch_active_lua.py \\
      --target "assets/resources/dabao/luapatch/3010/passbuypassboxcontroller.lua.txt|PassBuyPassBoxController.lua|tools/_lua_new/passbuypassbox.lua"

落盘内容：
  1) 活跃 bundle（先备份到 server/data/cdn/_bak_android/<bundle>.pre_v022_luapatch.bak，
     只在备份不存在时创建）；
  2) server/data/cdn/ResConfigLocal（仅更新 asset_textlpatch 条目的
     fileHash/fileHashs/crc/sizeOriginal/sizeCompress，resVison 递增 1；
     用 trim_manifest.parse/serialize，serialize 长度必须与基底 tail_off
     完全相等，否则中止；备份 ResConfigLocal.pre_v022_luapatch.bak）；
  3) 自检：重新加载 bundle 解密断言目标脚本文本、未改 TextAsset 字节不变、
     清单条目与实际 sha1_dashed/大小一致。
"""
import argparse
import hashlib
import json
import os
import pathlib
import shutil
import sys

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
CDN = pathlib.Path(ROOT, "server", "data", "cdn").resolve()
ANDROID = (CDN / "android3060").resolve()
ACTIVE_BUNDLE = ANDROID / "b8cda06cd1530368cc826d447442e1f7cd67f4f6asset_textlpatch.ab"
SHELL = CDN / "ResConfigLocal"
BACKUP_DIR = CDN / "_bak_android"
KEY = b"lvbb3zfc3faa8mq1rx0r0gl61b4338fa"
ENTRY_NAME = "asset_textlpatch"

sys.path.insert(0, BASE)
import trim_manifest as tm  # noqa: E402

TARGETS = [
    {
        "container": "assets/resources/dabao/luapatch/3010/"
                     "passbuypassboxcontroller.lua.txt",
        "name": "PassBuyPassBoxController.lua",
        "source": "tools/_lua_new/passbuypassbox.lua",
        "markers": ("RefreshListUI", "RefreshGetAllBtnStatus", "unlock_items",
                    "FindObjectsOfTypeAll", "FindObjectsOfType(typeof(CS.PassOrderController))",
                    "RequestGetBonus(bpId, 99, 0, nil)",
                    "apply_failed_marker", "PASS_ITEM_BP_ID"),
        "forbidden": ("CS.UnityEngine.PlayerPrefs", "Object:FindObjectOfType"),
    },
    {
        "container": "assets/resources/dabao/luapatch/3020/"
                     "commoncombatsettlementcontroller.lua.txt",
        "name": "CommonCombatSettlementController.lua",
        "source": "tools/_cdn_lua/CommonCombatSettlementController.lua.lua",
        "markers": ("listMissionInfo", "mission_unlock", "medal1",
                    "m.open = true", "JumpSence", "OnClickLastScene",
                    "MissionSelection", "gf_mission_select_stay",
                    "is_main_mission_info", "queuePerformance",
                    "queued_performance"),
        "forbidden": (),
    },
    {
        # 活跃 3060 槽的 CommonAudioController 是精简版（不是 legacy 260KB 全量），
        # 只追加欢迎语音对话框和音频缓存迁移段，名单在打包时静态展开。
        "container": "assets/resources/dabao/luapatch/3060/"
                     "commonaudiocontroller.lua.txt",
        "name": "CommonAudioController.lua",
        "source": "tools/_lua_new/commonaudio_pcall.lua",
        "mode": "append_section",
        "section_begin": "-- >>> gf welcome dialog snippet begin",
        "section_end": "-- <<< gf audio stale cleanup end",
        "base_markers": ("PlayCharacterVoiceHandle", "OnClickButton"),
        "markers": ("GetCharacterDialog", "UpdateDialogText", "HELLO",
                    "GetAudioEventClass", "InitUIElements",
                    "gf_welcome_first_adjutant", "raw[0]",
                    "GF_WELCOME_PENDING_TIMEOUT", "gf_welcome_pending_at",
                    "activeInHierarchy", "pending timeout/rearm"),
        "forbidden": (),
    },
]

PATCHLIST_CONTAINER = "assets/resources/dabao/luapatch/patchlist.lua.txt"
PATCHLIST_PATH = "assets/resources/dabao/luapatch/patchlist.lua.txt"
PATCHLIST_3060_NEEDLE = ("table.insert(patch3060, "
                         "\"3020/CommonCombatSettlementController\");")


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def xor_stream(b):
    return bytes(v ^ KEY[i % 32] for i, v in enumerate(b))


def sha1_dashed_file(path):
    # SHA-1 不是安全选择：客户端清单协议 fileHash 字段固定用 SHA-1 十六进制
    # （XX-XX-… 大写），必须与客户端校验口径一致（同 trim_manifest.sha1_dashed）。
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    d = h.hexdigest().upper()
    return "-".join(d[i:i + 2] for i in range(0, 40, 2))


def sha1_dashed_bytes(data):
    # 同上：仅用于清单协议 fileHash 兼容，不作安全摘要。
    d = hashlib.sha1(data).hexdigest().upper()
    return "-".join(d[i:i + 2] for i in range(0, 40, 2))


def sha256_hex(data):
    return hashlib.sha256(data).hexdigest()


def read_text_raw(d):
    cur = d.m_Script
    if isinstance(cur, str):
        return cur.encode("utf-8", "surrogateescape")
    return bytes(cur)


def plain_from_raw(raw):
    return xor_stream(raw)


def raw_from_plain(plain):
    return xor_stream(plain).decode("utf-8", "surrogateescape")


def find_container_map(env):
    ab_o = None
    for o in env.objects:
        if o.type.name == "AssetBundle":
            ab_o = o
            break
    if ab_o is None:
        raise SystemExit("bundle 里没有 AssetBundle 对象")
    cont = {}
    for cp, ci in ab_o.read().m_Container:
        cont[str(cp).lower()] = ci.asset.m_PathID
    return cont


def snapshot_text_assets(env):
    snap = {}
    for o in env.objects:
        if o.type.name != "TextAsset":
            continue
        d = o.read()
        raw = read_text_raw(d)
        snap[o.path_id] = (d.m_Name, sha256_hex(raw), len(raw))
    return snap


def find_resdata(env):
    for o in env.objects:
        if o.type.name != "MonoBehaviour":
            continue
        name = None
        try:
            name = o.read().m_Name
        except Exception:
            name = None
        if name == "ResData":
            return o
    raise SystemExit("ResConfigLocal 里没有 ResData MonoBehaviour")


def find_manifest_entry(lists):
    hits = [(lst, it) for lst in ("Base", "Add") for it in lists[lst]
            if str(it.get("assetBundleName") or "") == ENTRY_NAME]
    if len(hits) != 1:
        raise SystemExit("清单里 %s 条目数=%d（应为 1）" % (ENTRY_NAME, len(hits)))
    return hits[0]


def ensure_patchlist_mount(by_pid, cont):
    """确保 3060 客户端实际加载的 patch3060 列表挂上 CommonCombatSettlement。

    patch3020 里原本就有 "3020/CommonCombatSettlementController"，但 3.06
    客户端只按 patch3060 表加载脚本；不挂到 patch3060 的话结算即时解锁/
    JumpSence 留在关卡选择都不会在实机生效。保留全部既有文本与条目，只在
    table.insert 区追加一行（幂等）。
    """
    pid = cont.get(PATCHLIST_PATH)
    if pid is None or pid not in by_pid:
        raise SystemExit("bundle 里没有 PatchList.lua 容器: %s" % PATCHLIST_PATH)
    d = by_pid[pid].read()
    old_plain = plain_from_raw(bytes(read_text_raw(d)))
    text = old_plain.decode("utf-8")
    if PATCHLIST_3060_NEEDLE in text:
        new_text = text
    else:
        # 保持插入行与相邻行同一行尾（原文件虽以 CRLF 为主，但 table.insert
        # Va11 区块本身是 LF）：不把插入行写成与相邻行不同的行尾（复核 2026-12-24）。
        lines = text.splitlines(keepends=True)

        def _eol_of(ln):
            if ln.endswith("\r\n"):
                return "\r\n"
            if ln.endswith("\n"):
                return "\n"
            if ln.endswith("\r"):
                return "\r"
            return "\n"

        in_3060 = False
        has_3060_entry = False
        for ln in lines:
            s = ln.strip()
            if s.startswith("patch3060="):
                in_3060 = True
                continue
            if in_3060 and s.startswith("patch3070="):
                in_3060 = False
            if in_3060 and '"3020/CommonCombatSettlementController"' in s:
                has_3060_entry = True
                break
        if has_3060_entry:
            new_text = text
        else:
            inserted = False
            base_needle = PATCHLIST_3060_NEEDLE.rstrip("\r\n")
            for i, ln in enumerate(lines):
                if ('table.insert(patch3060, '
                        '"collaboration/Va11/OPSPanelMissionBase")') in ln:
                    lines.insert(i + 1, base_needle + _eol_of(ln))
                    inserted = True
                    break
            if not inserted:
                for i, ln in enumerate(lines):
                    if 'print("load Va11")' in ln:
                        lines.insert(i, base_needle + _eol_of(ln))
                        inserted = True
                        break
            if not inserted:
                eol = _eol_of(lines[-1]) if lines else "\n"
                if lines and not lines[-1].endswith(("\n", "\r")):
                    lines[-1] += eol
                lines.append(base_needle + eol)
            new_text = "".join(lines)
    for needed in ('"3010/PassBuyPassBoxController"',
                   '"3020/CommonCombatSettlementController"'):
        if needed not in new_text:
            raise SystemExit("PatchList.lua 缺少必需条目 %s" % needed)
    return {
        "container": PATCHLIST_PATH,
        "name": "PatchList.lua",
        "source": "(generated patch3060 mount)",
        "src_path": "(generated)",
        "path_id": pid,
        "new_plain": new_text.encode("utf-8"),
        "markers": (),
        "forbidden": (),
    }


def parse_targets(args):
    if not args.target:
        return [dict(t) for t in TARGETS]
    out = []
    for spec in args.target:
        parts = spec.split("|")
        if len(parts) != 3:
            raise SystemExit("--target 需为 CONTAINER|NAME|FILE: %r" % spec)
        out.append({
            "container": parts[0].lower(),
            "name": parts[1],
            "source": parts[2],
            "markers": (),
            "forbidden": (),
        })
    return out


def load_source(rel_or_abs):
    p = pathlib.Path(rel_or_abs)
    if not p.is_absolute():
        p = pathlib.Path(ROOT, p)
    if not p.is_file():
        raise SystemExit("Lua 源文件不存在: %s" % p)
    data = p.read_bytes()
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    data = data.replace(b"\r\n", b"\n")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as e:
        raise SystemExit("Lua 源文件不是合法 UTF-8: %s (%s)" % (p, e))
    return p, data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--target", action="append",
                    help="自定义目标 CONTAINER|NAME|SRCFILE（可重复）；缺省用内置三项 TARGETS+自动生成 PatchList 目标")
    ap.add_argument("--skip-manifest", action="store_true",
                    help="只改 bundle 不刷清单（调试用）")
    a = ap.parse_args()

    if not ACTIVE_BUNDLE.is_file():
        raise SystemExit("活跃 Lua bundle 不存在: %s" % ACTIVE_BUNDLE)
    targets = parse_targets(a)
    for t in targets:
        t["container"] = t["container"].lower()
        t["src_path"], src_data = load_source(t["source"])
        if t.get("mode") == "append_section":
            text = src_data.decode("utf-8")
            begin = t["section_begin"]
            end = t["section_end"]
            bi = text.find(begin)
            ei = text.find(end, bi + len(begin)) if bi >= 0 else -1
            if bi < 0 or ei < 0:
                raise SystemExit("源文件 %s 缺少 snippet 标记 %r/%r"
                                 % (t["source"], begin, end))
            import re
            rows = json.loads(pathlib.Path(BASE, 'audio_seed_rows.json').read_text('utf-8'))
            names = [r['fileName'] for r in rows]
            section = text[bi:ei + len(end)]
            if (len(names) != 986 or len(set(names)) != 986
                    or sum(n.endswith('.acb') for n in names) != 954
                    or not all(re.fullmatch(r'[\w &()-]+\.(acb|usm)', n) for n in names)
                    or section.count('__GF_AUDIO_SEED_NAMES__') != 1):
                raise SystemExit('音频缓存迁移白名单或模板异常')
            snippet = section.replace('__GF_AUDIO_SEED_NAMES__', '\n'.join(names)).encode('utf-8')
            t["section_snippet"] = snippet
            t["new_plain"] = snippet
        else:
            t["new_plain"] = src_data
        if t.get("forbidden"):
            for bad in t["forbidden"]:
                if bad.encode("utf-8") in t["new_plain"]:
                    raise SystemExit("源文件 %s 含禁止标记 %r" % (t["source"], bad))
        for mk in t.get("markers", ()):
            if mk.encode("utf-8") not in t["new_plain"]:
                raise SystemExit("源文件 %s 缺少预期标记 %r" % (t["source"], mk))

    size_before = ACTIVE_BUNDLE.stat().st_size
    sha256_before = sha256_hex(ACTIVE_BUNDLE.read_bytes())
    log("活跃 Lua bundle %s (%d B, sha256=%s)"
        % (ACTIVE_BUNDLE.name, size_before, sha256_before))

    env = UnityPy.load(str(ACTIVE_BUNDLE))
    cont = find_container_map(env)
    by_pid = {}
    for o in env.objects:
        if o.type.name == "TextAsset":
            by_pid[o.path_id] = o
    snap_before = snapshot_text_assets(env)
    log("TextAsset 总数=%d, 容器数=%d" % (len(snap_before), len(cont)))

    # patch3060 是 3060 客户端实际加载的列表：确保挂了 CommonCombatSettlement。
    patchlist_target = ensure_patchlist_mount(by_pid, cont)
    targets.append(patchlist_target)
    log("PatchList 目标已生成（patch3060 挂载 3020/CommonCombatSettlementController）")

    patched = []
    seen_pids = set()
    for t in targets:
        pid = cont.get(t["container"])
        if pid is None:
            raise SystemExit("容器不存在: %s" % t["container"])
        if pid in seen_pids:
            raise SystemExit("多个目标指向同一 TextAsset path_id=%d" % pid)
        seen_pids.add(pid)
        o = by_pid.get(pid)
        if o is None:
            raise SystemExit("path_id 不是 TextAsset: %d" % pid)
        d = o.read()
        if d.m_Name != t["name"]:
            raise SystemExit("容器 %s 的 m_Name=%r 与预期 %r 不符"
                             % (t["container"], d.m_Name, t["name"]))
        old_raw = bytes(read_text_raw(d))
        old_plain = plain_from_raw(old_raw)
        try:
            old_text = old_plain.decode("utf-8")
        except UnicodeDecodeError as e:
            raise SystemExit("旧文本不是合法 UTF-8: %s (%s)" % (t["container"], e))
        printable = sum(1 for ch in old_text
                        if ch.isprintable() or ch in "\r\n\t") / max(1, len(old_text))
        if printable < 0.95:
            raise SystemExit("旧文本可打印率 %.2f 过低（密钥/对象不对？）: %s"
                             % (printable, t["container"]))
        if t.get("mode") == "append_section":
            snippet = t["section_snippet"]
            begin_b = t["section_begin"].encode("utf-8")
            idx = old_plain.find(begin_b)
            if idx >= 0:
                base = old_plain[:idx].rstrip()
            else:
                base = old_plain.rstrip()
            for mk in t.get("base_markers", ()):
                if mk.encode("utf-8") not in base:
                    raise SystemExit("容器 %s 现有脚本缺少基线标记 %r"
                                     "（是否选错版本槽？）" % (t["container"], mk))
            new_plain = base + b"\n\n" + snippet + b"\n"
            t["new_plain"] = new_plain
        else:
            new_plain = t["new_plain"]
        for bad in t.get("forbidden", ()):
            if bad.encode("utf-8") in new_plain:
                raise SystemExit("容器 %s 新明文含禁止标记 %r"
                                 % (t["container"], bad))
        for mk in t.get("markers", ()):
            if mk.encode("utf-8") not in new_plain:
                raise SystemExit("容器 %s 新明文缺少预期标记 %r"
                                 % (t["container"], mk))
        changed = old_plain != new_plain
        entry = {
            "container": t["container"],
            "name": t["name"],
            "source": str(t["src_path"]),
            "path_id": pid,
            "old_size": len(old_plain),
            "new_size": len(new_plain),
            "old_sha256": sha256_hex(old_plain),
            "new_sha256": sha256_hex(new_plain),
            "changed": changed,
        }
        log("  %-32s pid=%d 旧 %d B -> 新 %d B%s"
            % (t["name"], pid, len(old_plain), len(new_plain),
               "" if changed else " (相同，跳过替换)"))
        if changed and not a.dry:
            new_enc = raw_from_plain(new_plain)
            try:
                d.m_Script = new_enc
                d.save()
            except Exception:
                tt = o.read_typetree()
                tt["m_Script"] = new_enc
                o.save_typetree(tt)
        patched.append(entry)

    if a.dry:
        log("[dry] 不落盘：仅校验并预览")
        return

    new_data = env.file.save(packer="lz4")
    if not new_data or len(new_data) < 64:
        raise SystemExit("UnityPy 保存结果异常（%r 字节）" % (0 if not new_data else len(new_data)))
    new_size = len(new_data)
    new_sha1 = sha1_dashed_bytes(new_data)
    new_sha256 = sha256_hex(new_data)
    log("新 bundle 内存序列化完成：%d -> %d B, fileHash=%s"
        % (size_before, new_size, new_sha1))

    # ---------- 清单：先在内存里更新并做 serialize 长度预检 ----------
    manifest_written = None
    if not a.skip_manifest:
        menv = UnityPy.load(str(SHELL))
        mtarget = find_resdata(menv)
        mraw = mtarget.get_raw_data()
        head, sc, lists, enc, tail_off = tm.parse(mraw)
        lst, hit = find_manifest_entry(lists)
        expect_hash = ACTIVE_BUNDLE.name[:-len(ENTRY_NAME + ".ab")]
        if str(hit.get("hashString") or "") != expect_hash:
            raise SystemExit("清单条目 hashString=%r 与活跃包名不匹配（期望 %r）"
                             % (hit.get("hashString"), expect_hash))
        if str(hit.get("resname") or "") + ".ab" != ACTIVE_BUNDLE.name:
            raise SystemExit("清单条目 resname=%r 与活跃包名不匹配"
                             % hit.get("resname"))
        old_file_hash = hit.get("fileHash")
        old_size_manifest = hit.get("sizeOriginal")
        old_vison = sc["resVison"]
        hit["fileHash"] = new_sha1
        hit["fileHashs"] = [new_sha1]
        hit["crc"] = 0
        hit["sizeOriginal"] = new_size
        hit["sizeCompress"] = new_size
        sc["resVison"] = str(int(sc["resVison"]) + 1)
        log("清单条目 %s[%s]：fileHash %s -> %s, size %s -> %d, resVison %s -> %s"
            % (ENTRY_NAME, lst, old_file_hash, new_sha1, old_size_manifest,
               new_size, old_vison, sc["resVison"]))
        model = tm.serialize(head, sc, lists, enc)
        delta = len(model) - tail_off
        log("  serialize model len=%d base tail_off=%d delta=%d"
            % (len(model), tail_off, delta))
        if delta != 0:
            raise SystemExit("serialize 长度与基底 tail_off 不等（delta=%d），"
                             "拒绝写盘（会导致清单结构损坏）" % delta)
        if tail_off <= 0 or len(mraw) - tail_off <= 0:
            raise SystemExit("基底 tail 区异常（tail_off=%d, raw=%d），拒绝写盘"
                             % (tail_off, len(mraw)))
        new_mraw = model + mraw[tail_off:]
        mtarget.set_raw_data(new_mraw)
        new_manifest_data = menv.file.save(packer="lz4")
        manifest_written = {
            "entry_list": lst,
            "old_fileHash": old_file_hash,
            "new_fileHash": new_sha1,
            "old_sizeOriginal": old_size_manifest,
            "new_sizeOriginal": new_size,
            "new_sizeCompress": new_size,
            "old_resVison": old_vison,
            "new_resVison": sc["resVison"],
            "old_tail_len": len(mraw) - tail_off,
            "new_raw_len": len(new_mraw),
        }

    # ---------- 写盘（先备份一次） ----------
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    bak = BACKUP_DIR / (ACTIVE_BUNDLE.name + ".pre_v022_luapatch.bak")
    if not bak.exists():
        shutil.copyfile(ACTIVE_BUNDLE, bak)
        log("备份 %s" % bak)
    ACTIVE_BUNDLE.write_bytes(new_data)
    log("bundle 已写：%d B" % ACTIVE_BUNDLE.stat().st_size)

    if manifest_written is not None:
        mbak = CDN / "ResConfigLocal.pre_v022_luapatch.bak"
        if not mbak.exists():
            shutil.copyfile(SHELL, mbak)
            log("备份 %s" % mbak)
        SHELL.write_bytes(new_manifest_data)
        log("清单已写：resVison=%s" % manifest_written["new_resVison"])

    # ---------- 自检：重读 bundle/清单 ----------
    check_env = UnityPy.load(str(ACTIVE_BUNDLE))
    cont2 = find_container_map(check_env)
    by_pid2 = {o.path_id: o for o in check_env.objects if o.type.name == "TextAsset"}
    snap_after = snapshot_text_assets(check_env)
    if len(snap_after) != len(snap_before):
        raise SystemExit("自检失败：TextAsset 数量变化 %d -> %d"
                         % (len(snap_before), len(snap_after)))
    changed_pids = set()
    for pid, before in snap_before.items():
        after = snap_after.get(pid)
        if after is None:
            raise SystemExit("自检失败：path_id %d 丢失" % pid)
        if after != before:
            changed_pids.add(pid)
    expected_changed = {e["path_id"] for e in patched if e["changed"]}
    if changed_pids != expected_changed:
        raise SystemExit("自检失败：实际变更 path_id %s 与预期 %s 不符"
                         % (sorted(changed_pids), sorted(expected_changed)))
    for t, e in zip(targets, patched):
        o = by_pid2.get(e["path_id"])
        if o is None:
            raise SystemExit("自检失败：目标 path_id=%d 不存在" % e["path_id"])
        d = o.read()
        plain = plain_from_raw(bytes(read_text_raw(d)))
        if plain != t["new_plain"]:
            raise SystemExit("自检失败：%s 解密文本与新明文不一致" % t["container"])
        if cont2.get(t["container"]) != e["path_id"]:
            raise SystemExit("自检失败：容器 %s 映射不一致" % t["container"])
        log("自检 %-32s OK (%d B, sha256=%s)"
            % (e["name"], len(plain), sha256_hex(plain)))

    # PatchList 仍包含必要条目，且 3060 列表已挂载 CommonCombatSettlement
    pl_pid = cont2.get("assets/resources/dabao/luapatch/patchlist.lua.txt")
    if pl_pid is not None:
        pl_text = plain_from_raw(bytes(read_text_raw(by_pid2[pl_pid].read()))).decode(
            "utf-8", "replace")
        for needed in ('"3010/PassBuyPassBoxController"',
                       '"3020/CommonCombatSettlementController"'):
            if needed not in pl_text:
                raise SystemExit("自检失败：PatchList.lua 缺少条目 %s" % needed)
        if PATCHLIST_3060_NEEDLE not in pl_text:
            raise SystemExit("自检失败：PatchList patch3060 未挂载 CommonCombatSettlement")
        log("自检 PatchList.lua 条目 3010/PassBuyPassBoxController 与 "
            "3020/CommonCombatSettlementController 仍在（patch3060 已挂载）")

    if manifest_written is not None:
        chk = UnityPy.load(str(SHELL))
        ct = find_resdata(chk)
        craw = ct.get_raw_data()
        chead, csc, clists, cenc, ctail = tm.parse(craw)
        _, chit = find_manifest_entry(clists)
        real_fh = sha1_dashed_file(str(ACTIVE_BUNDLE))
        real_size = ACTIVE_BUNDLE.stat().st_size
        if str(chit.get("fileHash")) != real_fh:
            raise SystemExit("自检失败：清单 fileHash=%r != 实际 %s"
                             % (chit.get("fileHash"), real_fh))
        if chit.get("fileHashs") != [real_fh]:
            raise SystemExit("自检失败：清单 fileHashs=%r != [%s]"
                             % (chit.get("fileHashs"), real_fh))
        if int(chit.get("sizeOriginal") or -1) != real_size \
                or int(chit.get("sizeCompress") or -1) != real_size:
            raise SystemExit("自检失败：清单 size=%r/%r != 实际 %d"
                             % (chit.get("sizeOriginal"), chit.get("sizeCompress"),
                                real_size))
        if int(chit.get("crc") or 0) != 0:
            raise SystemExit("自检失败：清单 crc 非 0：%r" % chit.get("crc"))
        if csc.get("resVison") != manifest_written["new_resVison"]:
            raise SystemExit("自检失败：清单 resVison=%r 与写入值不符"
                             % csc.get("resVison"))
        if len(craw) - ctail <= 0:
            raise SystemExit("自检失败：清单 tail 区长度异常")
        log("自检清单 OK：fileHash=%s size=%d resVison=%s"
            % (real_fh, real_size, csc.get("resVison")))

    out = {
        "bundle": ACTIVE_BUNDLE.name,
        "size_before": size_before,
        "size_after": ACTIVE_BUNDLE.stat().st_size,
        "sha256_before": sha256_before,
        "sha256_after": sha256_hex(ACTIVE_BUNDLE.read_bytes()),
        "fileHash_after": sha1_dashed_file(str(ACTIVE_BUNDLE)),
        "patched": patched,
        "manifest": manifest_written,
    }
    print(json.dumps(out, ensure_ascii=False, indent=1))
    log("完成。重启 gfserver + 重启客户端（会重下该包）；"
        "同时更新 tools/verify_resource_manifest.py 的 asset_textlpatch 期望值与 EXPECTED_VISON。")


if __name__ == "__main__":
    main()
