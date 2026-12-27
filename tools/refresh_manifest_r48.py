#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""r48: 刷新 ResConfigLocal 里 resource_avglanguage 的 fileHash/size 并把 resVison+1。

本轮只改了 1 个包（resourceavglanguage.ab，恢复两个 QF 粒子材质的 PPtr），
所以清单只 bump 一次。B 阶段（主界面白块）经实测前提不成立、未改包，
因此这里只更新 1 条清单条目。

范式沿用 tools/patch_bundle_shader.py:246-268 与
tools/patch_avglanguage_nullmats.py:refresh_manifest()：
  fileHash = sha1_dashed(bundle), fileHashs=[同], crc=0,
  sizeOriginal = sizeCompress = 实际字节数, resVison += 1。

用法：
  python tools/refresh_manifest_r48.py --dry
  python tools/refresh_manifest_r48.py
"""
import argparse
import hashlib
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
TMP = pathlib.Path(ROOT, ".tmp", "r48")

BUNDLE = ANDROID / ("vgbqBEDeRefsdsP5lS85QcobUPQLJ4Qt8qtrMEKHT4xJoK93fuAUFLKuNtSyTP4"
                    "resourceavglanguage.ab")
# 清单里该包的名字是 resource_avglanguage（norm 后与 resourceavglanguage 相同）
CONTENT_KEY = "resourceavglanguage"
EXPECT_SHA256 = "03734afddc81ec1d16f893e5d7281037c9a60990c63cae262573fb724ed675cf"
EXPECT_SIZE = 904705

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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    cur = sha256_file(BUNDLE)
    size = BUNDLE.stat().st_size
    log("bundle: %s" % BUNDLE.name)
    log("sha256: %s  size: %d" % (cur, size))
    if cur != EXPECT_SHA256 or size != EXPECT_SIZE:
        raise SystemExit("bundle 不是 r48 产物（期望 %s / %d 字节），拒绝刷清单"
                         % (EXPECT_SHA256, EXPECT_SIZE))

    raw = SHELL.read_bytes()
    env = UnityPy.load(str(SHELL))
    target = find_resdata(env)
    if target is None:
        raise SystemExit("ResConfigLocal 里没有 ResData")
    head, sc, lists, enc, tail_off = tm.parse(target.get_raw_data())
    old_ver = sc["resVison"]
    log("resVison before: %s" % old_ver)

    hit = 0
    fh = tm.sha1_dashed(str(BUNDLE))
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            if norm(it.get("assetBundleName") or "") != norm(CONTENT_KEY):
                continue
            old = (it.get("fileHash"), it.get("sizeCompress"))
            it["fileHash"] = fh
            it["fileHashs"] = [fh]
            it["crc"] = 0
            it["sizeOriginal"] = size
            it["sizeCompress"] = size
            log("entry %r [%s]: fileHash %s -> %s, size %s -> %d"
                % (it["assetBundleName"], lst, old[0], fh, old[1], size))
            hit += 1
    if hit != 1:
        raise SystemExit("清单里 %s 命中 %d 条（要 1 条）" % (CONTENT_KEY, hit))

    sc["resVison"] = str(int(sc["resVison"]) + 1)
    log("resVison after: %s" % sc["resVison"])

    if a.dry:
        log("[dry] 不写盘")
        return

    TMP.mkdir(parents=True, exist_ok=True)
    bak = TMP / "ResConfigLocal.pre_r48.bak"
    if not bak.exists():
        shutil.copyfile(SHELL, bak)
        log("backup: %s (%d bytes, sha256 %s)"
            % (bak.name, bak.stat().st_size, sha256_file(bak)))

    new_raw = tm.serialize(head, sc, lists, enc) + raw[tail_off:]
    target.set_raw_data(new_raw)
    SHELL.write_bytes(env.file.save(packer="lz4"))
    log("manifest written: %d bytes, sha256 %s"
        % (SHELL.stat().st_size, sha256_file(SHELL)))

    # 重载自检
    chk = UnityPy.load(str(SHELL))
    t2 = find_resdata(chk)
    if t2 is None:
        raise SystemExit("manifest reload: ResData 读不出来")
    h2, s2, l2, e2, o2 = tm.parse(t2.get_raw_data())
    log("reload OK: resVison=%s" % s2["resVison"])
    for lst in ("Base", "Add"):
        for it in l2[lst]:
            if norm(it.get("assetBundleName") or "") == norm(CONTENT_KEY):
                log("reload entry [%s]: fileHash=%s size=%s"
                    % (lst, it.get("fileHash"), it.get("sizeCompress")))
    if s2["resVison"] != sc["resVison"]:
        raise SystemExit("resVison 回读不一致：%s vs %s" % (s2["resVison"], sc["resVison"]))


if __name__ == "__main__":
    main()
