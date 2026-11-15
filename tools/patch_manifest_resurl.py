"""把在服 ResConfigLocal 的 resUrl/resHttpsUrl 改写为回环地址（真机专用变体）。

背景：客户端按清单 sc 里的 resUrl 拼 .ab 下载地址。PC/MuMu 靠 hosts 把官方
域名指到服务器；真机没 root 改不了 hosts，必须把 URL 直接写成
http://127.0.0.1:8080/moltxxxxxx/android3060/（/moltxxxxxx/ 前缀服务端会剥）。
官方串恰为 45/46 字符，回环串同长，序列化后对象尺寸不变。

同时 resVison +1：客户端会静默忽略 resVison 与本地已存副本相同的清单，
不 bump 的话改了 URL 也不会被采纳。

用法：
  python tools/patch_manifest_resurl.py <in> <out> [resVison]
  python tools/patch_manifest_resurl.py --deploy <out>   # 就地改在服文件（先备份）
"""
import pathlib
import sys

TOOLS = r"D:\claude\gf\gfserver\tools"
sys.path.insert(0, TOOLS)
import trim_manifest as TM  # noqa: E402
from resconfig_reflow import parse_header, reflow  # noqa: E402

RES_URL = "http://127.0.0.1:8080/moltxxxxxx/android3060/"
RES_HTTPS_URL = "https://127.0.0.1:8443/moltxxxxxx/android3060/"
CDN = r"D:\claude\gf\gfserver\server\data\cdn\ResConfigLocal"
BAK = r"D:\claude\gf\gfserver\server\data\cdn\ResConfigLocal.pre_resurl.bak"


def load_resdata(path):
    import UnityPy
    env = UnityPy.load(path)
    picked = None
    for obj in env.objects:
        if obj.type.name == "MonoBehaviour" and obj.byte_size > 1_000_000:
            if picked is not None:
                sys.exit("多个大 MonoBehaviour: %s" % path)
            picked = obj
    if picked is None:
        sys.exit("找不到 ResData: %s" % path)
    return env, picked, picked.get_raw_data()


def main():
    args = [a for a in sys.argv[1:] if a != "--deploy"]
    deploy = "--deploy" in sys.argv
    if deploy:
        src = CDN
        dst = args[0] if args else CDN
    else:
        if len(args) < 2:
            print(__doc__)
            return 2
        src, dst = args[0], args[1]
    new_vison = args[-1] if args and args[-1].isdigit() else None

    env, obj, raw = load_resdata(src)
    head, sc, lists, enc, tail_off = TM.parse(raw)
    tail = raw[tail_off:]
    old = (sc["resUrl"], sc["resHttpsUrl"], sc["resVison"])
    print("in : %s -> resUrl=%d chars resHttpsUrl=%d chars resVison=%r"
          % (pathlib.Path(src).name, len(old[0]), len(old[1]), old[2]))

    sc["resUrl"] = RES_URL
    if new_vison:
        sc["resVison"] = new_vison
    if len(RES_URL) != len(old[0]):
        sys.exit("resUrl 长度与原值不一致（%d vs %d），会破坏对象尺寸"
                 % (len(RES_URL), len(old[0])))

    new_raw = TM.serialize(head, sc, lists, enc) + tail
    head2, sc2, lists2, enc2, tail2_off = TM.parse(new_raw)
    assert sc2 == sc and tail2_off == tail_off and len(new_raw) == len(raw), \
        "重建自检失败"
    assert (len(lists2["Base"]), len(lists2["Add"]), len(lists2["bytes"]),
            len(enc2)) == (len(lists["Base"]), len(lists["Add"]),
                           len(lists["bytes"]), len(enc)), "条目数变了"
    print("out: resUrl=%d chars resHttpsUrl=%r resVison=%r 对象 %d B（不变）"
          % (len(sc["resUrl"]), sc["resHttpsUrl"], sc["resVison"], len(new_raw)))

    obj.set_raw_data(new_raw)
    out = env.file.save(packer="lz4")
    if parse_header(out[:4096])["flags"] & 0x80:
        raw_path = dst + ".raw"
        pathlib.Path(raw_path).write_bytes(out)
        reflow(raw_path, dst)
        pathlib.Path(raw_path).unlink()
    else:
        pathlib.Path(dst).write_bytes(out)
    print("写出: %s（%d B flags=%#x）"
          % (dst, pathlib.Path(dst).stat().st_size,
             parse_header(pathlib.Path(dst).read_bytes()[:4096])["flags"]))

    env3, obj3, raw3 = load_resdata(dst)
    head3, sc3, lists3, enc3, tail3_off = TM.parse(raw3)
    ok = raw3 == new_raw and sc3["resUrl"] == RES_URL
    print("回读: %s resVison=%r tail=%d" % (ok, sc3["resVison"], len(raw3) - tail3_off))
    if not ok:
        sys.exit("回读自检失败")

    if deploy:
        bak = pathlib.Path(BAK)
        if not bak.exists():
            bak.write_bytes(pathlib.Path(src).read_bytes())
            print("已备份 -> %s" % BAK)


if __name__ == "__main__":
    sys.exit(main())
