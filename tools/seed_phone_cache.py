"""把服务端资源包按客户端缓存命名铺进真机缓存（免下载播种）。

命名规则（2026-11-08 实测确定）：客户端把下载完成的包存成
<清单条目 hashString><小写 abName>（无扩展名；下载中带 .temp 后缀）。
hashString/fileHash/size 都来自我们服务的清单，所以 PC 上可以直接
为每条 Base/Add 条目算出目标缓存名：

  手机缓存名 = hashString + abName.lower()
  内容       = server/data/cdn/android3060 里对应的服务端包（SHA-1=fileHash）

客户端启动审计比对「记录大小 vs 文件大小」、加载时校验 SHA-1，铺进去的
就是清单描述的原字节，两项都过 → 差量为 0、不再下载。

产物：.tmp/seed_stage/ 平铺目录（硬链接，不占额外空间），用
  adb push <seed_stage>/. /sdcard/Android/data/com.sunborn.girlsfrontline.cn/files/Android/New/
一次推完。

用法：
  python tools/seed_phone_cache.py                 # 生成 .tmp/seed_stage/
  python tools/seed_phone_cache.py --check-only    # 只统计不落盘
"""
import os
import pathlib
import re
import sys

TOOLS = r"D:\claude\gf\gfserver\tools"
sys.path.insert(0, TOOLS)
import trim_manifest as TM  # noqa: E402

MANIFEST = r"D:\claude\gf\.tmp\exp4byte\ResConfigLocal.phone"
BUNDLES = r"D:\claude\gf\gfserver\server\data\cdn\android3060"
STAGE = r"D:\claude\gf\.tmp\seed_stage"


def norm(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def main():
    check_only = "--check-only" in sys.argv
    import UnityPy
    env = UnityPy.load(MANIFEST)
    raw = None
    for obj in env.objects:
        if obj.type.name == "MonoBehaviour" and obj.byte_size > 1_000_000:
            raw = obj.get_raw_data()
    if raw is None:
        sys.exit("清单里找不到 ResData")
    head, sc, lists, enc, tail_off = TM.parse(raw)
    print("清单 resVison=%r Base=%d Add=%d" % (sc["resVison"], len(lists["Base"]), len(lists["Add"])))

    files = []
    for fn in sorted(os.listdir(BUNDLES)):
        if fn.endswith(".ab"):
            files.append((norm(fn[:-3]), os.path.join(BUNDLES, fn)))

    total = staged = miss = dup = 0
    miss_names = []
    targets = {}
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            total += 1
            key = norm(it["assetBundleName"])
            hits = [p for k, p in files if k.endswith(key)]
            if not hits:
                miss += 1
                miss_names.append(it["assetBundleName"])
                continue
            pick = None
            if len(hits) == 1:
                pick = hits[0]
            else:
                want = it["fileHash"].replace("-", "").upper()
                for p in hits:
                    if TM.sha1_plain(p) == want:
                        pick = p
                        break
                if pick is None:
                    hexnamed = [p for p in hits if re.match(r"^[0-9a-f]{32}", os.path.basename(p))]
                    pick = (hexnamed or hits)[0]
                    dup += 1
            size = os.path.getsize(pick)
            if size != it["sizeCompress"]:
                miss += 1
                miss_names.append("%s (size %d!=%d)" % (it["assetBundleName"], size, it["sizeCompress"]))
                continue
            target = it["hashString"] + it["assetBundleName"].lower()
            if target in targets:
                dup += 1
                continue
            targets[target] = pick
            if not check_only:
                os.makedirs(STAGE, exist_ok=True)
                dst = os.path.join(STAGE, target)
                if not os.path.exists(dst):
                    os.link(pick, dst)
            staged += 1

    print("条目 %d：可播 %d，缺/尺寸不符 %d，hashString 重名 %d" % (total, staged, miss, dup))
    for nm in miss_names[:10]:
        print("  miss: %s" % nm)
    if not check_only:
        n = len(os.listdir(STAGE))
        print("stage 目录: %s（%d 个文件）" % (STAGE, n))
        print("推送: adb push %s\\. /sdcard/Android/data/com.sunborn.girlsfrontline.cn/files/Android/New/" % STAGE)


if __name__ == "__main__":
    main()
