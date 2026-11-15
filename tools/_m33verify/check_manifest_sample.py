"""S10 复核：对给定磁盘包名，打印清单条目字段 vs 磁盘真值（只读，不写任何东西）。

用法: python tools/_m33verify/check_manifest_sample.py
"""
import os
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent          # tools/
ROOT = BASE.parent                                     # gfserver/
sys.path.insert(0, str(BASE))
sys.path.insert(0, str(ROOT / "server"))
import UnityPy                                          # noqa: E402
import trim_manifest as tm                              # noqa: E402

CDN = ROOT / "server" / "data" / "cdn"
BUNDLES = CDN / "android3060"
SHELL = CDN / "ResConfigLocal"

SAMPLE = [
    # 抽样的 12 个曾含 PC blob 的包（含各种 shader 桶）
    "003b7b2cf8351a326f84b9e840d12edacharactermidautumn2020lanternspine.ab",
    "3b5bc96c54467b4ac2915e165504b19echaracterntw201101spine.ab",
    "78e4b0cf22b6b9f48d62aa6e8ac67e8fcharactermg52501spine.ab",
    "ae6750c0a25b3040e37181692a195fcacharacterm5903706spine.ab",
    "e82bf2e50abdbad870b3d9b7efac3930charactervskxmasenemyspine.ab",
    "06e1fa47e86abd0d342bb511b707bec1battlebackgroundairportslg11.ab",
    "b72766cb4c26df34a3ba8177f43db256resourceeffecteffect.ab",
    "84976e4edbb4d192eefcd810d0b633d2atlasclipsskill.ab",
    "29d536a4acae0febf687dc9b27174f87atlasclipsdormdraw.ab",
    "c36ffe3f016fb5619f2a4ca457116bedassetmaterials.ab",
    "cce5d730aec93e2df8dea411eba28441assetotherres.ab",
    "1706fd058286962c6dc0afb7e928f66dresourceeffectdeployment.ab",
    # 载具/重装 候选 A：M33 二.6 的 6 包（10-11 19:11 备份组，crashlog VehicleSpineBuilder）
    "0f35bd45566c0ac74b2818790440adcdcharactertankm110001spine.ab",
    "974ef5c2690b76afbd115bdd5af36996characterwarjack10049part1spine.ab",
    "ae4cac52f49076a3c30b8ef71520fd29characterwarjack10049part2spine.ab",
    "0f5405d91ffe52e4f066a793b0957159characterwarjack10049part3spine.ab",
    "fe164f2bbb05551a333a3585a0072d16charactersupersassspine.ab",
    "a718d77c00f14de6553e786ae9e70894character88typespine.ab",
    # 载具候选 B：charactervehicledorm*spine（名字直译「载具」）
    "40ccc13b7409a9e7a865244d6cbe57b5charactervehicledormstagebspine.ab",
    "71989af041e4b1d4cf9b023215141e2acharactervehicledormtoolsspine.ab",
    "783e5a45720610ba6495015fddab8d9fcharactervehicledormbatteryspine.ab",
    "7bb4f56142a1ebcd967e716082e2a166charactervehicledormstageaspine.ab",
    "ea231ca82e2de3ae0985140dcc2aa189charactervehicledormmachinearmspine.ab",
    # 残留 3 包
    "7464f7774294fa59330e9c9f4c552fa9assetmotherbase.ab",
    "DAprl1hjnOZg5GkP4B0VZNleIjc5Ur3fhTqSe8NFYWpx25Yfc3MeC3ozKKQDnassetshader.ab",
    "xG7RvJaXDJwoSNSPxTRlI1niSup30SJTsCCnVXKJxmo0AzkbVUxPAAVopjJ1Swassetparticlesother.ab",
]


def load_manifest():
    env = UnityPy.load(str(SHELL))
    try:
        for o in env.objects:
            if o.type.name != "MonoBehaviour":
                continue
            return tm.parse(o.get_raw_data())
    finally:
        del env
    raise SystemExit("no ResData")


def main():
    _head, sc, lists, _enc, _tail = load_manifest()
    print("resVison=%s" % sc.get("resVison"))
    ent = {}
    for lst in ("Base", "Add"):
        for it in lists[lst]:
            ent.setdefault(tm.norm(it.get("assetBundleName") or ""), []).append((lst, it))

    bad = 0
    for fn in SAMPLE:
        key = tm.norm(fn[:-3])
        cands = [(k, v) for k, v in ent.items() if key.endswith(k)]
        fp = BUNDLES / fn
        disk_size = os.path.getsize(fp)
        disk_hash = tm.sha1_dashed(str(fp))
        if len(cands) != 1:
            print("!! %s 清单匹配 %d 条" % (fn[:60], len(cands)))
            bad += 1
            continue
        k, items = cands[0]
        for lst, it in items:
            fh = it.get("fileHash")
            so, scp, crc = it.get("sizeOriginal"), it.get("sizeCompress"), it.get("crc")
            okh = (fh == disk_hash)
            oks = (str(so) == str(disk_size) and str(scp) == str(disk_size))
            okc = (str(crc) == "0")
            if not (okh and oks and okc):
                bad += 1
            print("%-4s %-58s [%s] hash=%s size=%s crc0=%s\n     清单=%s\n     磁盘=%s (%d B)"
                  % ("OK" if (okh and oks and okc) else "BAD", fn[:58], lst,
                     "Y" if okh else "N", "Y" if oks else "N", "Y" if okc else "N",
                     fh, disk_hash, disk_size))
    print("== 共 %d 个包，问题 %d 个" % (len(SAMPLE), bad))


if __name__ == "__main__":
    main()
