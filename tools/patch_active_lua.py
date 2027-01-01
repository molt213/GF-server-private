"""把合并后的 190333 Lua 热修脚本写入**活跃** asset_textlpatch 包并同步清单。

背景：
  * 客户端实际下载的 Lua 热修包是
      server/data/cdn/android3060/b8cda06cd1530368cc826d447442e1f7cd67f4f6asset_textlpatch.ab
    （清单条目 asset_textlpatch，hashString=b8cda…）。旧 00a0…assettextlpatch.ab
    是 legacy，patch_cdn_lua.py 仍指向它——不要拿它当活跃包。
  * 包里 TextAsset 的 m_Script 明文用 32 字节循环密钥 XOR 加密；UnityPy 读出
    的 str 必须 encode('utf-8','surrogateescape') 再 XOR 才能无损还原中文/高字节。
  * 190333 基线为 622 个 TextAsset/容器：旧 3050/AVGPicController 容器与正文
    原样保留（6,835 B）但不再被 PatchList 挂载；新增两项图鉴 pathID
    1580001/1580002 及容器/预载；PatchList 由 Lua 5.3 执行后 52 项唯一。
    TARGETS 固定整件替换 6 项（AppstoreLog、PassBuyPassBoxController、
    CommonCombatSettlementController、CommonAudioController、WebCameraManager、
    CafeGunMemoirListController），PR #3 另注入 ConnectionController 与 GunData
    （docs/patches/damage24_wip.lua 的 __AVAILABLE__ 替换为活跃包原 available
    表），ADDED_TARGETS 追加两项图鉴；共 8 替换 + 2 新增，其余 42 项逐字节保持。
    ResConfigLocal 的 assetAllRes 追加两行并更新 asset_textlpatch 的
    fileHash/fileHashs/sizeOriginal/sizeCompress/crc，resVison 递增 1。
    TARGETS、ADDED_TARGETS、patch_bundle、PR #3 辅助函数与 main() 等发布路径
    均由 tools/verify_test_isolation.py 的 PUBLICATION_REVIEW 固定 AST 摘要覆盖。

用法：
  python -X utf8 tools/patch_active_lua.py --dry
  python -X utf8 tools/patch_active_lua.py

落盘内容：
  1) 活跃 bundle（先备份到 server/data/cdn/_bak_android/<bundle>.pre_v022_luapatch.bak，
     只在备份不存在时创建）；
  2) server/data/cdn/ResConfigLocal（更新 asset_textlpatch 条目与两项图鉴
     assetAllRes 行，resVison 递增 1；用 trim_manifest.parse/serialize，
     serialize 长度必须等于基底 tail_off + 新增行增长且尾部不变，否则中止；
     备份 ResConfigLocal.pre_v022_luapatch.bak）；
  3) 序列化自检后用 _bak_android 中的事务标记和滚动回滚对保护两次替换；
     成对读回验证通过才解除标记。进程中断后用 --recover-pair 恢复上一完整代；
     make_assets.py 拒绝读取有待恢复事务或摘要不符的候选。
"""
import argparse
from contextlib import contextmanager
import copy
import hashlib
import json
import os
import pathlib
import sys
import tempfile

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
PAIR_PENDING = "active-lua-pair.pending"

sys.path.insert(0, BASE)
import trim_manifest as tm  # noqa: E402

TARGETS = [
    {
        "container": "assets/resources/dabao/luapatch/3010/"
                     "appstorelog.lua.txt",
        "name": "AppstoreLog.lua",
        "source": "docs/patches/appstorelog_3010.lua",
        "markers": ('install(Panel, "LoadFirstVideo"', "LoadBackgroundVideo",
                    "CheckScalePos", "MoveXControlTimeline",
                    "TriggerSelectOPSMissionBase", "TriggerSelectOPSSpot",
                    "InitBackground", "GetFilePathBGM", "BGM_No_Why",
                    "PresentInfo", "get_dueTime", "98001", "gemToGiftbag",
                    "spend_before", "首充展示", "spendPoint"),
        "forbidden": (),
    },
    {
        "container": "assets/resources/dabao/luapatch/3010/"
                     "passbuypassboxcontroller.lua.txt",
        "name": "PassBuyPassBoxController.lua",
        "source": "docs/patches/pass_buy_3010.lua",
        "markers": ("local PRICE = 30", 'LABEL = "钻石 " .. PRICE',
                    "unlocked(row)", "myUnlockLevel",
                    "Resources.FindObjectsOfTypeAll", "RefreshListUI()",
                    "RefreshGetAllBtnStatus(true)", "pending[request]",
                    "SuccessHandleData",
                    "CS.RequestGetBonus(bpId, 99, 1, nil)", "battlepass_id",
                    "protect('refresh'", "myInitData",
                    "CS.PassBuyPassBoxController, 'Update'"),
        "forbidden": ("CS.UnityEngine.PlayerPrefs", "Object:FindObjectOfType"),
    },
    {
        "container": "assets/resources/dabao/luapatch/3020/"
                     "commoncombatsettlementcontroller.lua.txt",
        "name": "CommonCombatSettlementController.lua",
        "source": "docs/patches/settlement_3060.lua",
        "markers": ("listMission:GetDataById", "medal1", "medal2",
                    "JumpSence", "OnClickLastScene", "MissionSelection",
                    "gf_mission_select_stay", "is_main_mission_info",
                    "queuePerformance", "queued_performance", "mission_unlock",
                    "current mission missing; skip medal1",
                    "current mission missing; skip medal2", "resume_close"),
        "forbidden": (),
    },
    {
        # PR5 整文件版本（987 行音频，含欢迎语音与通用清理），不再追加片段。
        "container": "assets/resources/dabao/luapatch/3060/"
                     "commonaudiocontroller.lua.txt",
        "name": "CommonAudioController.lua",
        "source": "docs/patches/audio_3060.lua",
        "markers": ("GetCharacterDialog", "UpdateDialogText", "HELLO",
                    "UpdateHomeAdjutant", "PlayCharacterVoiceHandle",
                    "activeInHierarchy", "capture_welcome",
                    "InsteadConfigData", "CheckResConfigAgain", "CheckResData",
                    "CompareOldNewData",
                    "gf_audio_stale_cleanup_v022_sized987",
                    "capture0.usm", "ModMod"),
        "forbidden": (),
    },
    {
        "container": "assets/resources/dabao/luapatch/3070/"
                     "webcameramanager.lua.txt",
        "name": "WebCameraManager.lua",
        "source": "docs/patches/webcamera_3070.lua",
        "append_newlines": 2,
        "markers": ("xlua.private_accessible(CS.WebCameraManager)",
                    'GetField("__Hotfix0_Update"', "__Hotfix0_Update",
                    "util.hotfix_ex(target,'Update',Update)",
                    "util.hotfix_ex(CS.WebCameraManager,'Start',Start)"),
        "forbidden": (),
    },
    {
        "container": "assets/resources/dabao/luapatch/collaboration/va11/"
                     "cafegunmemoirlistcontroller.lua.txt",
        "name": "CafeGunMemoirListController.lua",
        "source": "docs/patches/memoir_va11.lua",
        "markers": ("InitUIElements", "GotoAVG",
                    "GetField(\"__Hotfix0_GotoAVG\"", "__Hotfix0_GotoAVG",
                    "CafeGunMemoirListController"),
        "forbidden": (),
    },
]

# PR5 新增的两个图鉴 TextAsset：固定对象号、preload 与容器条目。
ADDED_TARGETS = [
    {
        "container": "assets/resources/dabao/luapatch/3060/"
                     "illustratedbookdata.lua.txt",
        "name": "IllustratedBookData.lua",
        "logical": "3060/IllustratedBookData",
        "source": "docs/patches/3060/IllustratedBookData.lua",
        "path_id": 1580001,
        "size": 559715,
        "sha256": "18b9e5d74e41ff3949258f329c2c5a31e5476586a68ac3096019bc135adde8da",
        "markers": ("util.GF0158Data = {",),
    },
    {
        "container": "assets/resources/dabao/luapatch/3060/"
                     "illustratedbook506.lua.txt",
        "name": "IllustratedBook506.lua",
        "logical": "3060/IllustratedBook506",
        "source": "docs/patches/3060/IllustratedBook506.lua",
        "path_id": 1580002,
        "size": 44996,
        "sha256": "b23d7967eff6d3849a102bcf236367fce8ad285a1e11d710f652ec4f82d812d8",
        "markers": ("CS.IllustratedBookController",),
    },
]

PATCHLIST_CONTAINER = "assets/resources/dabao/luapatch/patchlist.lua.txt"
PATCHLIST_PATH = "assets/resources/dabao/luapatch/patchlist.lua.txt"
PATCHLIST_3060_NEEDLE = ("table.insert(patch3060, "
                         "\"3020/CommonCombatSettlementController\");")


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def atomic_publish(path, data, *, staging_dir=None):
    # Stage on the same volume, inside the excluded backup directory for pairs.
    # A killed process may leave a .part there, but it cannot enter the APK.
    staged = None
    try:
        with tempfile.NamedTemporaryFile(dir=staging_dir or path.parent, prefix=path.name + '.',
                                         suffix='.part', delete=False) as fh:
            staged = pathlib.Path(fh.name)
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(staged, path)
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)


@contextmanager
def pair_writer(backup_dir):
    # One writer/recovery at a time; the OS releases this lock on process death.
    # Do not unlink the lock file: a waiter may already have it open.
    backup_dir.mkdir(parents=True, exist_ok=True)
    with (backup_dir / 'active-lua-pair.lock').open('a+b') as fh:
        fh.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def verify_pair(bundle_name, bundle_data, manifest_data):
    """Validate the exact bytes the packager will consume, not mutable paths."""
    raw = find_resdata(UnityPy.load(manifest_data)).get_raw_data()
    head, sc, lists, enc, tail = tm.parse(raw)
    _, row = find_manifest_entry(lists)
    digest = sha1_dashed_bytes(bundle_data)
    if (row['hashString'] + ENTRY_NAME + '.ab' != bundle_name
            or row['resname'] + '.ab' != bundle_name
            or row['fileHash'] != digest or row['fileHashs'] != [digest]
            or row['crc'] != 0 or row['sizeOriginal'] != len(bundle_data)
            or row['sizeCompress'] != len(bundle_data)):
        raise ValueError('活跃 Lua 包与清单不属于同一代')
    if (not 0 < tail < len(raw) or len(lists['bytes']) != 987
            or tm.serialize(head, sc, lists, enc) != raw[:tail]):
        raise ValueError('活跃 Lua 清单尾部、987 项音频或往返序列化检查失败')
    return sc['resVison']


def read_candidate_pair(bundle, manifest, backup_dir):
    pending = backup_dir / PAIR_PENDING
    if os.path.lexists(pending):
        raise ValueError('Lua 包/清单事务未完成；禁止生成候选，请先运行 patch_active_lua.py --recover-pair')
    bundle_data, manifest_data = bundle.read_bytes(), manifest.read_bytes()
    if os.path.lexists(pending):
        raise ValueError('读取中发现 Lua 包/清单事务；禁止生成候选')
    verify_pair(bundle.name, bundle_data, manifest_data)
    return bundle_data, manifest_data


def pair_sha256(pair):
    return [sha256_hex(data) for data in pair]


def recover_pair(bundle, manifest, backup_dir):
    pending = backup_dir / PAIR_PENDING
    if not os.path.lexists(pending):
        return False
    saved = tuple((backup_dir / name).read_bytes() for name in ('pair-old.ab', 'pair-old.manifest'))
    if pair_sha256(saved) != json.loads(pending.read_bytes())['old_sha256']:
        raise ValueError('Lua 事务的回滚副本摘要不符，保留阻断标记')
    verify_pair(bundle.name, *saved)
    for path, data in zip((bundle, manifest), saved):
        atomic_publish(path, data, staging_dir=backup_dir)
    restored = bundle.read_bytes(), manifest.read_bytes()
    if pair_sha256(restored) != pair_sha256(saved):
        raise ValueError('Lua 事务回滚读回不符，保留阻断标记')
    verify_pair(bundle.name, *restored)
    finish_pair(backup_dir)
    return True


def finish_pair(backup_dir):
    # This is the commit point. Keep the bounded rolling backups so a failure
    # cleaning them cannot make a committed operation report failure. The next
    # writer replaces them before marking its transaction pending.
    (backup_dir / PAIR_PENDING).unlink()


def publish_pair(bundle, manifest, backup_dir, before, after):
    """Caller holds the writer lock. Recoverable write-ahead marker + read-back."""
    if pair_sha256(read_candidate_pair(bundle, manifest, backup_dir)) != pair_sha256(before):
        raise ValueError('打包过程中 Lua 基底已变化，拒绝覆盖')
    verify_pair(bundle.name, *after)
    for name, data in zip(('pair-old.ab', 'pair-old.manifest'), before):
        atomic_publish(backup_dir / name, data)
    atomic_publish(backup_dir / PAIR_PENDING,
                   json.dumps({'old_sha256': pair_sha256(before)}).encode('ascii'))
    try:
        for path, data in zip((bundle, manifest), after):
            atomic_publish(path, data, staging_dir=backup_dir)
        actual = bundle.read_bytes(), manifest.read_bytes()
        if pair_sha256(actual) != pair_sha256(after):
            raise ValueError('Lua 事务读回摘要不符')
        verify_pair(bundle.name, *actual)
    except BaseException:
        recover_pair(bundle, manifest, backup_dir)
        raise
    finish_pair(backup_dir)
    return actual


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


PATCHLIST_AVGPIC_NEEDLE = ('table.insert(patch3060, '
                           '"3050/AVGPicController");')


def ensure_patchlist_mount(by_pid, cont):
    """确保 3060 客户端实际加载的 patch3060 列表挂载结算与两份图鉴脚本。

    旧活跃包曾用 table.insert 挂 3050/AVGPicController（旧 181 行外壳版）；
    本次该槽保留旧 TextAsset 不替换，但最终 patch3060 采用本阶段核准的
    52 项唯一清单，因此移除该旧挂载行（容器与正文原样保留）。保留全部既有
    文本与条目，只在 table.insert 区追加结算与两项图鉴（幂等）。
    """
    pid = cont.get(PATCHLIST_PATH)
    if pid is None or pid not in by_pid:
        raise SystemExit("bundle 里没有 PatchList.lua 容器: %s" % PATCHLIST_PATH)
    d = by_pid[pid].read()
    old_plain = plain_from_raw(bytes(read_text_raw(d)))
    text = old_plain.decode("utf-8")

    def _eol_of(ln):
        if ln.endswith("\r\n"):
            return "\r\n"
        if ln.endswith("\n"):
            return "\n"
        if ln.endswith("\r"):
            return "\r"
        return "\n"

    lines = text.splitlines(keepends=True)
    kept_lines = []
    removed_avgpic = 0
    for ln in lines:
        if ln.strip() == PATCHLIST_AVGPIC_NEEDLE:
            removed_avgpic += 1
            continue
        kept_lines.append(ln)
    lines = kept_lines
    text = "".join(lines)

    if PATCHLIST_3060_NEEDLE not in text:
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
        text = "".join(lines)

    missing_added = []
    for spec in ADDED_TARGETS:
        line = 'table.insert(patch3060, "%s");' % spec["logical"]
        if line not in text and line not in missing_added:
            missing_added.append(line)
    if missing_added:
        lines = text.splitlines(keepends=True)
        anchor_idx = None
        for i, ln in enumerate(lines):
            if ln.strip() == PATCHLIST_3060_NEEDLE.rstrip("\r\n"):
                anchor_idx = i
                break
        if anchor_idx is None:
            raise SystemExit("PatchList.lua 缺少结算锚点行，无法插入图鉴")
        eol = _eol_of(lines[anchor_idx])
        for offset, line in enumerate(missing_added):
            lines.insert(anchor_idx + 1 + offset, line + eol)
        text = "".join(lines)

    required = ['"3010/PassBuyPassBoxController"',
                '"3020/CommonCombatSettlementController"']
    required.extend('"%s"' % spec["logical"] for spec in ADDED_TARGETS)
    for needed in required:
        if needed not in text:
            raise SystemExit("PatchList.lua 缺少必需条目 %s" % needed)
    if PATCHLIST_AVGPIC_NEEDLE in text:
        raise SystemExit("PatchList.lua 仍保留旧 AVGPic 挂载行")
    return {
        "container": PATCHLIST_PATH,
        "name": "PatchList.lua",
        "source": "(generated patch3060 mount)",
        "src_path": "(generated)",
        "path_id": pid,
        "new_plain": text.encode("utf-8"),
        "markers": (),
        "forbidden": (),
        "removed_avgpic": removed_avgpic,
    }


def load_added_targets():
    """读取两份图鉴 TextAsset 源，并核对固定字节数与 SHA-256。"""
    out = []
    for spec in ADDED_TARGETS:
        p, data = load_source(spec["source"])
        if len(data) != spec["size"] or sha256_hex(data) != spec["sha256"]:
            raise SystemExit(
                "图鉴源 %s 字节/摘要不符: %d B sha256=%s"
                % (spec["source"], len(data), sha256_hex(data)))
        for mk in spec.get("markers", ()):
            if mk.encode("utf-8") not in data:
                raise SystemExit("图鉴源 %s 缺少标记 %r" % (spec["source"], mk))
        out.append((spec, p, data))
    return out


def install_added_text_assets(env, cont, added_sources, patchlist_pid):
    """为两份图鉴新增（或在重跑时更新）TextAsset + preload/容器条目。"""
    ab_obj = None
    for o in env.objects:
        if o.type.name == "AssetBundle":
            ab_obj = o
            break
    if ab_obj is None:
        raise SystemExit("bundle 里没有 AssetBundle 对象")
    ab = ab_obj.read()
    pl_node = ab_obj.assets_file.objects[patchlist_pid]
    pointer_cls = type(ab.m_PreloadTable[0])
    entry_cls = type(ab.m_Container[0][1])
    results = []
    for spec, src_path, plain in added_sources:
        container = spec["container"]
        old_pid = cont.get(container)
        added_new = old_pid is None
        old_plain = None
        if added_new:
            pid = spec["path_id"]
            if pid in ab_obj.assets_file.objects or pid in set(cont.values()):
                raise SystemExit("新增图鉴 path_id 冲突: %d" % pid)
            clone = copy.copy(pl_node)
            clone.path_id = pid
            ab_obj.assets_file.objects[pid] = clone
            asset = clone.read()
            asset.m_Name = spec["name"]
            asset.m_Script = raw_from_plain(plain)
            asset.save()
            pointer = pointer_cls(m_FileID=0, m_PathID=pid,
                                  assetsfile=ab_obj.assets_file)
            entry = entry_cls(asset=pointer,
                              preloadIndex=len(ab.m_PreloadTable),
                              preloadSize=1)
            ab.m_PreloadTable.append(pointer)
            ab.m_Container.append((container, entry))
        else:
            pid = old_pid
            node = ab_obj.assets_file.objects.get(pid)
            if node is None or node.type.name != "TextAsset":
                raise SystemExit("图鉴容器 path_id 不是 TextAsset: %d" % pid)
            asset = node.read()
            if asset.m_Name != spec["name"]:
                raise SystemExit("图鉴容器 %s m_Name=%r 与预期 %r 不符"
                                 % (container, asset.m_Name, spec["name"]))
            old_plain = plain_from_raw(bytes(read_text_raw(asset)))
            if old_plain != plain:
                asset.m_Script = raw_from_plain(plain)
                asset.save()
        results.append({
            "container": container,
            "name": spec["name"],
            "logical": spec["logical"],
            "source": str(src_path),
            "path_id": pid,
            "old_size": len(old_plain) if old_plain is not None else None,
            "new_size": len(plain),
            "old_sha256": sha256_hex(old_plain) if old_plain is not None else None,
            "new_sha256": sha256_hex(plain),
            "changed": True if added_new else old_plain != plain,
            "added_new": added_new,
            "new_plain": plain,
        })
    ab.m_Container.sort(key=lambda pair: str(pair[0]))
    ab.save()
    return results


def add_manifest_rows(lists, hit):
    """给 asset_textlpatch.assetAllRes 追加图鉴行，字段结构与现有行一致。"""
    all_rows = [r for g in ("passivity", "Base", "Add", "JP", "CN")
                for b in lists[g] for r in b["assetAllRes"]]
    existing_paths = {r["pathKey"] for r in all_rows}
    used_codes = {r["hashCode"] for r in all_rows}
    max_code = max(used_codes) if used_codes else 0
    own_paths = {r["pathKey"] for r in hit["assetAllRes"]}
    added = []
    for spec in ADDED_TARGETS:
        path_key = ("Assets/Resources/DaBao/LuaPatch/"
                    + spec["logical"] + ".lua.txt")
        if path_key in own_paths:
            continue
        if path_key in existing_paths:
            raise SystemExit("图鉴 pathKey 已被其他条目占用: %s" % path_key)
        max_code += 1
        if max_code in used_codes:
            raise SystemExit("图鉴 hashCode 冲突: %d" % max_code)
        row = {
            "pathKey": path_key,
            "resName": spec["logical"].split("/")[-1] + ".lua.txt",
            "abName": ENTRY_NAME,
            "prefabName": "",
            "hashCode": max_code,
            "packing": False,
            "hasCodes": [],
        }
        hit["assetAllRes"].append(row)
        own_paths.add(path_key)
        existing_paths.add(path_key)
        used_codes.add(max_code)
        added.append(row)
    return added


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


def pr3_lua_targets():
    """PR #3 客户端 Lua 热修的两槽：3060 ConnectionController 与 3010 GunData。

    GunData 源 docs/patches/damage24_wip.lua 第 2 行以 __AVAILABLE__ 占位；读取
    源文件时由 substitute_available() 用活跃包 3010/gundata.lua.txt 第二行
    local available= 的右侧表达式替换（见 install_pr3_lua_targets 对
    load_source 的包装）。
    """
    return [
        {
            "container": "assets/resources/dabao/luapatch/3060/"
                         "connectioncontroller.lua.txt",
            "name": "ConnectionController.lua",
            "source": "docs/patches/connection_3060.lua",
            "markers": ("gf_enemy_surround", "[gf-surround]",
                        "RequestStartTurnHandle", "InitAdjutant",
                        "StartPlayPV", "RequestStartAutoMission",
                        "gf_gift_after", "gf_gun_add_list",
                        "gf_guide_roster", "[BUG-14]", "[returnback]",
                        "InvokeShowSkipLeft", "ChangeGuideStatus",
                        "SetGuideFinish",
                        "UpdateCurrentGashaPoolExchangCoin"),
            "forbidden": (),
        },
        {
            "container": "assets/resources/dabao/luapatch/3010/"
                         "gundata.lua.txt",
            "name": "GunData.lua",
            "source": "docs/patches/damage24_wip.lua",
            "placeholder": "__AVAILABLE__",
            "markers": ("SwichPicLive2D", "OnClickPic", "LoadPic",
                        "OnClickReturn", "CheckSkinIdCanShowDamage",
                        "CheckHexieOpen", "InitUIElements"),
            "forbidden": (),
        },
    ]


def substitute_available(data, placeholder):
    """把 __AVAILABLE__ 换成活跃包 3010/gundata.lua.txt 第二行 local available= 的右侧表达式。"""
    env = UnityPy.load(ACTIVE_BUNDLE.read_bytes())
    cont = find_container_map(env)
    pid = cont.get("assets/resources/dabao/luapatch/3010/gundata.lua.txt")
    if pid is None:
        raise SystemExit("活跃包缺少 3010/gundata.lua.txt 容器")
    asset = None
    for o in env.objects:
        if o.type.name == "TextAsset" and o.path_id == pid:
            asset = o
            break
    if asset is None:
        raise SystemExit("3010/gundata.lua.txt 不是 TextAsset")
    old_text = plain_from_raw(bytes(read_text_raw(asset.read()))).decode("utf-8")
    expr = None
    for ln in old_text.splitlines():
        if ln.startswith("local available="):
            expr = ln[len("local available="):]
            break
    if not expr or expr.startswith("local available="):
        raise SystemExit("活跃包 3010/gundata.lua.txt 缺少 local available= 表达式行")
    mark = placeholder.encode("utf-8")
    count = data.count(mark)
    if count != 1:
        raise SystemExit("源文件 3010 GunData 的占位符 %s 出现 %d 次（应为 1）"
                         % (placeholder, count))
    resolved = data.replace(mark, expr.encode("utf-8"))
    if mark in resolved:
        raise SystemExit("3010 GunData 新明文仍残留占位符 %s" % placeholder)
    return resolved


def install_pr3_lua_targets():
    """把 PR #3 两槽注入 TARGETS，并包装 load_source 做 __AVAILABLE__ 占位替换。

    PR #3 两槽与占位符替换逻辑（本函数、pr3_lua_targets、substitute_available
    及 main）均由 tools/verify_test_isolation.py 的 PUBLICATION_REVIEW 固定
    摘要覆盖。重复调用幂等。
    """
    pr3 = pr3_lua_targets()
    present = {t["container"] for t in TARGETS}
    for target in pr3:
        if target["container"] not in present:
            TARGETS.append(target)
    placeholders = {t["source"]: t["placeholder"] for t in pr3
                    if t.get("placeholder")}
    global load_source
    base_loader = load_source
    if getattr(base_loader, "pr3_available_substitution", False):
        return

    def _pr3_load_source(rel_or_abs):
        path, data = base_loader(rel_or_abs)
        placeholder = placeholders.get(str(rel_or_abs))
        if placeholder:
            data = substitute_available(data, placeholder)
        return path, data

    _pr3_load_source.pr3_available_substitution = True
    load_source = _pr3_load_source


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", action="append",
                    help="自定义目标 CONTAINER|NAME|SRCFILE（可重复）；缺省用内置 PR5/PR3 TARGETS+自动生成 PatchList 目标+两项图鉴新增")
    action = ap.add_mutually_exclusive_group()
    action.add_argument("--recover-pair", action="store_true", help="恢复中断事务的上一完整代")
    action.add_argument("--dry", action="store_true", help="预览而不写入")
    a = ap.parse_args()
    if a.recover_pair:
        if a.target:
            ap.error('--recover-pair 不可与 --target 同用')
        with pair_writer(BACKUP_DIR):
            log('已恢复上一完整代' if recover_pair(ACTIVE_BUNDLE, SHELL, BACKUP_DIR)
                else '没有未完成的 Lua 包/清单事务')
    else:
        if not a.target:
            install_pr3_lua_targets()
        if a.dry:
            patch_bundle(a)
        else:
            with pair_writer(BACKUP_DIR):
                patch_bundle(a)


def patch_bundle(a):
    before = read_candidate_pair(ACTIVE_BUNDLE, SHELL, BACKUP_DIR)
    targets = parse_targets(a)
    for t in targets:
        t["container"] = t["container"].lower()
        t["src_path"], src_data = load_source(t["source"])
        if t.get("append_newlines"):
            src_data = src_data + b"\n" * int(t["append_newlines"])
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
            if (len(names) != 987 or len(set(names)) != 987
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

    added_sources = [] if a.target else load_added_targets()
    for spec, src_path, plain in added_sources:
        log("新增图鉴源 %s (%d B, sha256=%s)"
            % (spec["logical"], len(plain), sha256_hex(plain)))

    size_before = len(before[0])
    sha256_before = sha256_hex(before[0])
    log("活跃 Lua bundle %s (%d B, sha256=%s)"
        % (ACTIVE_BUNDLE.name, size_before, sha256_before))

    env = UnityPy.load(before[0])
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
    log("PatchList 目标已生成（patch3060 挂载结算与两项图鉴，移除旧 AVGPic 挂载 %d 处）"
        % patchlist_target.get("removed_avgpic", 0))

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

    installed = install_added_text_assets(
        env, cont, added_sources, cont[PATCHLIST_PATH]) if added_sources else []
    for item in installed:
        log("  %-32s pid=%d 新增=%s 新 %d B sha256=%s"
            % (item["name"], item["path_id"], item["added_new"],
               item["new_size"], item["new_sha256"]))
    installed_plain = {item["path_id"]: item["new_plain"] for item in installed}
    cont_expected = dict(cont)
    for item in installed:
        cont_expected[item["container"]] = item["path_id"]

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
    menv = UnityPy.load(before[1])
    mtarget = find_resdata(menv)
    mraw = mtarget.get_raw_data()
    head, sc, lists, enc, tail_off = tm.parse(mraw)
    lst, hit = find_manifest_entry(lists)
    old_file_hash = hit['fileHash']
    old_size_manifest = hit['sizeOriginal']
    old_vison = sc['resVison']
    added_rows = add_manifest_rows(lists, hit)
    hit.update(fileHash=new_sha1, fileHashs=[new_sha1], crc=0,
               sizeOriginal=new_size, sizeCompress=new_size)
    sc['resVison'] = str(int(old_vison) + 1)
    model = tm.serialize(head, sc, lists, enc)
    growth_writer = tm.W()
    for row in added_rows:
        tm.write_resdata_item(growth_writer, row)
    if len(growth_writer.b) % 4 != 0:
        raise SystemExit('新增 assetAllRes 行未按 4 字节对齐')
    if len(model) != tail_off + len(growth_writer.b):
        raise SystemExit('serialize 长度不等于基底 tail_off + 新增行，拒绝写盘')
    new_mraw = model + mraw[tail_off:]
    mtarget.set_raw_data(new_mraw)
    new_manifest_data = menv.file.save(packer='lz4')
    # 自检序列化后的实际字节，失败时不触碰现有候选。
    if find_resdata(UnityPy.load(new_manifest_data)).get_raw_data() != new_mraw:
        raise SystemExit('自检失败：清单序列化读回（含尾部）不符')
    _, chk_sc, chk_lists, _, chk_tail = tm.parse(new_mraw)
    chk_hit = find_manifest_entry(chk_lists)[1]
    if (chk_sc['resVison'] != sc['resVison']
            or chk_hit['assetAllRes'] != hit['assetAllRes']
            or len(new_mraw) - chk_tail != len(mraw) - tail_off
            or new_mraw[chk_tail:] != mraw[tail_off:]):
        raise SystemExit('自检失败：清单 assetAllRes/resVison/尾部读回不符')
    check_env = UnityPy.load(new_data)
    cont2 = find_container_map(check_env)
    by_pid2 = {o.path_id: o for o in check_env.objects if o.type.name == "TextAsset"}
    snap_after = snapshot_text_assets(check_env)
    if cont2 != cont_expected:
        raise SystemExit('自检失败：容器映射变化')
    new_count = sum(1 for item in installed if item["added_new"])
    if len(snap_after) != len(snap_before) + new_count:
        raise SystemExit("自检失败：TextAsset 数量变化 %d -> %d"
                         % (len(snap_before), len(snap_after)))
    changed_pids = set()
    for pid, old_asset in snap_before.items():
        after = snap_after.get(pid)
        if after is None:
            raise SystemExit("自检失败：path_id %d 丢失" % pid)
        if after != old_asset:
            changed_pids.add(pid)
    expected_changed = {e["path_id"] for e in patched if e["changed"]}
    expected_changed.update(item["path_id"] for item in installed
                            if item["changed"])
    if changed_pids != expected_changed:
        raise SystemExit("自检失败：实际变更 path_id %s 与预期 %s 不符"
                         % (sorted(changed_pids), sorted(expected_changed)))
    for item in installed:
        pid = item["path_id"]
        o = by_pid2.get(pid)
        if o is None:
            raise SystemExit("自检失败：新增图鉴 path_id=%d 不存在" % pid)
        d = o.read()
        if d.m_Name != item["name"]:
            raise SystemExit("自检失败：新增图鉴 m_Name=%r 与预期 %r 不符"
                             % (d.m_Name, item["name"]))
        plain = plain_from_raw(bytes(read_text_raw(d)))
        if plain != item["new_plain"]:
            raise SystemExit("自检失败：%s 解密文本与源不一致" % item["container"])
        if cont2.get(item["container"]) != pid:
            raise SystemExit("自检失败：新增图鉴容器 %s 映射不一致"
                             % item["container"])
        log("自检新增 %-28s OK (%d B, sha256=%s)"
            % (item["name"], len(plain), sha256_hex(plain)))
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

    # PatchList 仍包含必要条目、两项图鉴挂载，且旧 AVGPic 挂载已移除
    pl_pid = cont2.get("assets/resources/dabao/luapatch/patchlist.lua.txt")
    if pl_pid is not None:
        pl_text = plain_from_raw(bytes(read_text_raw(by_pid2[pl_pid].read()))).decode(
            "utf-8", "replace")
        needs = ['"3010/PassBuyPassBoxController"',
                 '"3020/CommonCombatSettlementController"']
        needs.extend('"%s"' % spec["logical"] for spec in ADDED_TARGETS)
        for needed in needs:
            if needed not in pl_text:
                raise SystemExit("自检失败：PatchList.lua 缺少条目 %s" % needed)
        for spec in ADDED_TARGETS:
            needle = 'table.insert(patch3060, "%s");' % spec["logical"]
            if pl_text.count(needle) != 1:
                raise SystemExit("自检失败：PatchList 图鉴挂载数异常 %s" % needle)
        if PATCHLIST_3060_NEEDLE not in pl_text:
            raise SystemExit("自检失败：PatchList patch3060 未挂载 CommonCombatSettlement")
        if PATCHLIST_AVGPIC_NEEDLE in pl_text:
            raise SystemExit("自检失败：PatchList 仍含旧 AVGPic 挂载行")
        log("自检 PatchList.lua 已挂载结算与两项图鉴，旧 AVGPic 挂载移除")

    # Retain the existing first-run backups as well as the rolling recovery pair.
    for backup, data in zip((BACKUP_DIR / (ACTIVE_BUNDLE.name + '.pre_v022_luapatch.bak'),
                             CDN / 'ResConfigLocal.pre_v022_luapatch.bak'), before):
        if not backup.exists():
            atomic_publish(backup, data, staging_dir=BACKUP_DIR)
            log('备份 %s' % backup)
    actual_bundle, actual_manifest = publish_pair(ACTIVE_BUNDLE, SHELL, BACKUP_DIR,
                                                  before, (new_data, new_manifest_data))
    real_fh = sha1_dashed_bytes(actual_bundle)
    actual_raw = find_resdata(UnityPy.load(actual_manifest)).get_raw_data()
    _, actual_sc, actual_lists, _, actual_tail_off = tm.parse(actual_raw)
    actual_hit = find_manifest_entry(actual_lists)[1]
    if actual_hit['assetAllRes'] != hit['assetAllRes']:
        raise SystemExit('提交后读回 assetAllRes 与预期不符')
    if len(actual_raw) - actual_tail_off != len(mraw) - tail_off:
        raise SystemExit('提交后读回尾部长度变化')
    log('成对提交自检 OK：fileHash=%s size=%d resVison=%s'
        % (real_fh, len(actual_bundle), actual_sc['resVison']))
    manifest_written = {
        'entry_list': lst,
        'old_fileHash': old_file_hash,
        'new_fileHash': real_fh,
        'old_sizeOriginal': old_size_manifest,
        'new_sizeOriginal': len(actual_bundle),
        'new_sizeCompress': len(actual_bundle),
        'old_resVison': old_vison,
        'new_resVison': actual_sc['resVison'],
        'old_tail_len': len(mraw) - tail_off,
        'new_tail_len': len(actual_raw) - actual_tail_off,
        'new_raw_len': len(actual_raw),
        'new_sha256': sha256_hex(actual_manifest),
        'new_rows': added_rows,
        'model_delta': len(model) - tail_off,
    }
    out = {
        "bundle": ACTIVE_BUNDLE.name,
        "size_before": size_before,
        "size_after": len(actual_bundle),
        "sha256_before": sha256_before,
        "sha256_after": sha256_hex(actual_bundle),
        "fileHash_after": real_fh,
        "patched": patched,
        "added": [{k: v for k, v in item.items() if k != "new_plain"}
                  for item in installed],
        "manifest": manifest_written,
    }
    print(json.dumps(out, ensure_ascii=False, indent=1))
    log("完成。重启 gfserver + 重启客户端（会重下该包）；"
        "同时更新 tools/verify_resource_manifest.py 的 asset_textlpatch 期望值与 EXPECTED_VISON。")


if __name__ == "__main__":
    main()
