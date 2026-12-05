"""把 assettextlpatch.ab 里某个 Lua 脚本（TextAsset）的内容换成新明文，并刷清单。

背景（2026-10-10，前线协议「钻石解锁」）：客户端跑的 Lua 热修来自我们分发的
`server/data/cdn/android3060/00a0cd67…assettextlpatch.ab`（620 个 TextAsset，
内容 = 明文 XOR 32 字节循环密钥 `lvbb3zfc3faa8mq1rx0r0gl61b4338fa`）。
包内**容器键**形如 `assets/resources/dabao/luapatch/<版本>/<名字>.lua.txt`，
客户端按 `PatchList.lua` 里的 `"<版本>/<类名>"` 条目逐个 `DoStringWithPath` 加载。
所以：改一个脚本 = 换它 TextAsset 的 m_Script；让它生效 = 在 PatchList.lua 里
加一条同名条目。两者都只动**已有对象**，不新增容器条目。

用法：
  python tools/patch_cdn_lua.py --script "PassBuyPassBoxController.lua" \
      --file tools/_lua_new/passbuy.txt --dry
  python tools/patch_cdn_lua.py --script "PassBuyPassBoxController.lua" \
      --file tools/_lua_new/passbuy.txt
  python tools/patch_cdn_lua.py --script "PatchList.lua" --file tools/_lua_new/patchlist.txt
"""
import argparse
import hashlib
import os
import pathlib
import shutil
import sys

import UnityPy

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
CDN = pathlib.Path(ROOT, "server", "data", "cdn").resolve()
ANDROID = pathlib.Path(CDN, "android3060").resolve()
LUA_BUNDLE = ANDROID / "00a0cd67eb68e1fd3818369331bf65adassettextlpatch.ab"
SHELL = CDN / "ResConfigLocal"
KEY = b"lvbb3zfc3faa8mq1rx0r0gl61b4338fa"

sys.path.insert(0, BASE)
import trim_manifest as tm  # noqa: E402


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def xor_stream(b):
    return bytes(v ^ KEY[i % 32] for i, v in enumerate(b))


def raw_mono_name(o):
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
    for o in env.objects:
        if o.type.name != "MonoBehaviour":
            continue
        name = None
        try:
            name = o.read().m_Name
        except Exception:
            name = None
        if name is None:
            name = raw_mono_name(o)
        if name == "ResData":
            return o
    raise SystemExit("ResConfigLocal 里没有 ResData MonoBehaviour")


def patch_script(env, name, plain, dry):
    hits = []
    for o in env.objects:
        if o.type.name != "TextAsset":
            continue
        d = o.read()
        if d.m_Name == name:
            hits.append((o, d))
    if not hits:
        raise SystemExit("包里没有 TextAsset %r" % name)
    if len(hits) > 1:
        log("注意：%r 有 %d 份，全部替换" % (name, len(hits)))
    for o, d in hits:
        cur = d.m_Script
        if isinstance(cur, str):
            cur = cur.encode("utf-8", "ignore")
        old = xor_stream(bytes(cur))
        old_pr = sum(0x20 <= c < 0x7F or c in (9, 10, 13) for c in old) / max(1, len(old))
        log("  %r 旧内容 %d 字节 (可打印 %.2f) -> 新内容 %d 字节"
            % (name, len(old), old_pr, len(plain)))
        if dry:
            continue
        # TextAsset.m_Script 在 typetree 里按 aligned string 写：用
        # surrogateescape 往返，任意字节都能原样落盘。
        new = xor_stream(plain).decode("utf-8", "surrogateescape")
        try:
            d.m_Script = new
            d.save()
        except Exception:
            tt = o.read_typetree()
            tt["m_Script"] = new
            o.save_typetree(tt)
    return len(hits)


def update_manifest(dry):
    env = UnityPy.load(str(SHELL))
    target = find_resdata(env)
    raw = target.get_raw_data()
    head, sc, lists, enc, tail_off = tm.parse(raw)
    name = "asset_textlpatch"
    hit = None
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            if str(it.get("assetBundleName") or "") == name:
                hit = it
                break
    if hit is None:
        raise SystemExit("清单里没有 %s 条目" % name)
    fh = tm.sha1_dashed(str(LUA_BUNDLE))
    size = LUA_BUNDLE.stat().st_size
    log("清单条目 %s：fileHash %s -> %s, size %s -> %d, resVison %s -> %s"
        % (name, hit.get("fileHash"), fh, hit.get("sizeOriginal"), size,
           sc["resVison"], int(sc["resVison"]) + 1))
    if dry:
        return
    bak = CDN / "ResConfigLocal.pre_luapatch.bak"
    if not bak.exists():
        shutil.copyfile(SHELL, bak)
        log("  备份 %s" % bak)
    hit["fileHash"] = fh
    hit["fileHashs"] = [fh]
    hit["crc"] = 0
    hit["sizeOriginal"] = size
    hit["sizeCompress"] = size
    sc["resVison"] = str(int(sc["resVison"]) + 1)
    # 【第 45 轮】防第 34 轮 tail=0 事故复发：serialize 出的建模区长度必须与
    # 基底 tail_off 完全相等，才能安全拼接 raw[tail_off:] 那段尾部。
    # 历史事故：update_manifest 只做 `serialize(...) + raw[tail_off:]`，
    # 一旦 serialize 输出长度与基底不等（改条目顺序/字段增删/编码变化），
    # 拼接点就会偏移 → tail 变成 0、对象变长、obj#3 读不出 →
    # 客户端 CAB corrupted / Position out of bounds / SIGTRAP（9/9 必崩）。
    model = tm.serialize(head, sc, lists, enc)
    delta = len(model) - tail_off
    log("  serialize model len=%d base tail_off=%d delta=%d"
        % (len(model), tail_off, delta))
    if delta != 0:
        raise SystemExit(
            "serialize 长度与基底 tail_off 不等（delta=%d），拒绝拼接——"
            "这会导致清单包结构损坏（第 34 轮 tail=0 事故）" % delta)
    if tail_off <= 0 or len(raw) - tail_off <= 0:
        raise SystemExit(
            "基底 tail 区异常（tail_off=%d, raw=%d），拒绝写盘——"
            "基底本身可能已被写坏，请换结构完好的备份" % (tail_off, len(raw)))
    new_raw = model + raw[tail_off:]
    log("  new object len=%d (expect %d)"
        % (len(new_raw), len(model) + len(raw) - tail_off))
    target.set_raw_data(new_raw)
    (CDN / SHELL.name).write_bytes(env.file.save(packer="lz4"))
    log("  清单已写：resVison=%s" % sc["resVison"])


def add_patch_entry(env, entry, lists, dry):
    """在 PatchList.lua 的指定 patchXXXX 表里插入一条 "<版本>/<类名>" 条目。

    PatchList 是明文 Lua（XOR 后存包），结构固定为 `patch3060=\n{\n"3060/Xxx",\n...}`，
    这里按行插入（已存在则跳过），不做 Lua 解析。
    """
    hit = None
    for o in env.objects:
        if o.type.name != "TextAsset":
            continue
        d = o.read()
        if d.m_Name == "PatchList.lua":
            hit = (o, d)
            break
    if hit is None:
        raise SystemExit("包里没有 PatchList.lua")
    o, d = hit
    cur = d.m_Script
    if isinstance(cur, str):
        cur = cur.encode("utf-8", "ignore")
    text = xor_stream(bytes(cur)).decode("utf-8", "ignore")
    lines = text.split("\n")
    added = []
    for tag in lists:
        head = "patch%s=" % tag
        idx = None
        for i, ln in enumerate(lines):
            if ln.strip() == head:
                idx = i
                break
        if idx is None:
            log("  patch%s 表不存在，跳过" % tag)
            continue
        body_start = None
        for i in range(idx + 1, min(idx + 4, len(lines))):
            if lines[i].strip() == "{":
                body_start = i
                break
        if body_start is None:
            log("  patch%s 表结构异常，跳过" % tag)
            continue
        if any(('"%s"' % entry) in ln for ln in lines[body_start:body_start + 400]):
            log("  patch%s 已有 %s，跳过" % (tag, entry))
            continue
        lines.insert(body_start + 1, '"%s",' % entry)
        added.append(tag)
    if not added:
        log("  没有需要插入的表")
        return 0
    log("  已插入 %s -> patch%s" % (entry, ",".join(added)))
    if dry:
        return len(added)
    new = xor_stream("\n".join(lines).encode("utf-8")).decode("utf-8", "surrogateescape")
    try:
        d.m_Script = new
        d.save()
    except Exception:
        tt = o.read_typetree()
        tt["m_Script"] = new
        o.save_typetree(tt)
    return len(added)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--script", help="TextAsset 名（如 PassBuyPassBoxController.lua）")
    ap.add_argument("--file", help="新明文 Lua 文件")
    ap.add_argument("--add-patch-entry", dest="entry",
                    help='往 PatchList.lua 插条目，如 "3010/PassBuyPassBoxController"')
    ap.add_argument("--lists", default="3060,3070,3080,3081",
                    help="插到哪些 patchXXXX 表（逗号分隔）")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()
    if not a.entry and not (a.script and a.file):
        raise SystemExit("要么 --script/--file，要么 --add-patch-entry")

    log("目标包 %s (%d B)" % (LUA_BUNDLE.name[:40], LUA_BUNDLE.stat().st_size))
    bak = ANDROID.parent / "_bak_android" / (LUA_BUNDLE.name + ".pre_luapatch.bak")
    if not bak.exists() and not a.dry:
        bak.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(LUA_BUNDLE, bak)
        log("  备份 %s" % bak)
    env = UnityPy.load(str(LUA_BUNDLE))
    n = 0
    if a.script and a.file:
        plain = pathlib.Path(a.file).read_bytes()
        n += patch_script(env, a.script, plain, a.dry)
    if a.entry:
        n += add_patch_entry(env, a.entry,
                             [x.strip() for x in a.lists.split(",") if x.strip()],
                             a.dry)
    if not a.dry:
        data = env.file.save(packer="lz4")
        LUA_BUNDLE.write_bytes(data)
        log("  包已写：%d 字节" % len(data))
    update_manifest(a.dry)
    if a.dry:
        log("[dry] 不落盘")
    else:
        log("完成。重启 gfserver + 重启客户端（会重下该包）。")


if __name__ == "__main__":
    main()
