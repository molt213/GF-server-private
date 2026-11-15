"""给在服 ResConfigLocal 的 ResData 对象补回官方尾部（tips/prefabVision 等字段）。

真机 (Android 12) SIGTRAP/CAB 损坏崩溃的根因：服务清单的 ResData 对象在
encryptABNames 之后就没有任何字段（tail=0），「different serialization
layout」的真相不是多 4 字节，而是缺 17624 字节：客户端 AssetBundleDataObject
类在 encryptABNames 之后还有 tips / prefabVision 等序列化字段，typetree 走完
建模区后继续读，越过对象边界吞掉 payload 末尾 4 个死字节才停
（Read 15910616）≠ 对象表声明的 15910612（expected）→ Android 15 只警告，
Android 12 直接 SIGTRAP。

官方清单的对象里这段尾部有 17624 字节（118 条 tips + prefabVision），
官方对象走完正好等于声明尺寸，所以官方清单在真机上没事。

修法：现对象字节 + 官方尾部原样拼接，UnityPy 重存容器（顺带消掉 payload
末尾 4 个死字节；输出为 info-in-head 的 UnityFS，真机内存流加载也要这个）。

用法：
  python tools/fix_manifest_tail.py             # 产物写 .tmp/exp4byte/ResConfigLocal.fixed
  python tools/fix_manifest_tail.py --deploy    # 覆盖 server/data/cdn/ResConfigLocal
"""
import pathlib
import sys

TOOLS = r"D:\claude\gf\gfserver\tools"
sys.path.insert(0, TOOLS)
import trim_manifest as TM  # noqa: E402
from resconfig_reflow import parse_header  # noqa: E402

CDN = r"D:\claude\gf\gfserver\server\data\cdn\ResConfigLocal"
BAK = r"D:\claude\gf\gfserver\server\data\cdn\ResConfigLocal.pre_tailfix.bak"
MONO = r"D:\claude\gf\gfserver\tools\resdata_mono.bin"
OUT_PATH = r"D:\claude\gf\.tmp\exp4byte\ResConfigLocal.fixed"


def find_resdata(path):
    import UnityPy
    env = UnityPy.load(path)
    picked = None
    for obj in env.objects:
        if obj.type.name == "MonoBehaviour" and obj.byte_size > 1_000_000:
            if picked is not None:
                sys.exit("文件里有多个大 MonoBehaviour: %s" % path)
            picked = obj
    if picked is None:
        sys.exit("找不到 ResData 大对象: %s" % path)
    return env, picked


def flags_of(path):
    with open(path, "rb") as f:
        h = parse_header(f.read(4096))
    return h["flags"]


def main():
    deploy = "--deploy" in sys.argv
    env, obj = find_resdata(CDN)
    raw = obj.get_raw_data()
    print("在服对象: byte_start=%d byte_size=%d" % (obj.byte_start, len(raw)))
    head, sc, lists, enc, tail_off = TM.parse(raw)
    print("  tail_off=%d tail=%d Base=%d Add=%d bytes=%d enc=%d resVison=%r"
          % (tail_off, len(raw) - tail_off, len(lists["Base"]),
             len(lists["Add"]), len(lists["bytes"]), len(enc), sc["resVison"]))
    if tail_off != len(raw):
        sys.exit("在服对象已有尾部（tail=%d），不需要修" % (len(raw) - tail_off))

    with open(MONO, "rb") as f:
        mono = f.read()
    _h, _sc, _l, _e, mono_tail_off = TM.parse(mono)
    tail = mono[mono_tail_off:]
    print("官方尾部: tail_off=%d tail=%d B" % (mono_tail_off, len(tail)))

    new_raw = raw + tail
    _h2, sc2, lists2, enc2, tail2_off = TM.parse(new_raw)
    assert tail2_off == len(raw), "拼接后建模区边界不对"
    assert len(new_raw) - tail2_off == len(tail), "拼接后尾部长度不对"
    assert (len(lists2["Base"]), len(lists2["Add"]), len(lists2["bytes"]),
            len(enc2)) == (len(lists["Base"]), len(lists["Add"]),
                           len(lists["bytes"]), len(enc)), "拼接后条目数变了"
    assert sc2 == sc, "拼接后标量变了"
    print("拼接后对象: %d B（建模区 %d + 尾部 %d）"
          % (len(new_raw), tail2_off, len(new_raw) - tail2_off))

    obj.set_raw_data(new_raw)
    out = env.file.save(packer="lz4")
    pathlib.Path(OUT_PATH).write_bytes(out)
    print("重存容器: %d B flags=%#x" % (len(out), flags_of(OUT_PATH)))

    # 回读自检
    env3, obj3 = find_resdata(OUT_PATH)
    raw3 = obj3.get_raw_data()
    head3, sc3, lists3, enc3, tail3_off = TM.parse(raw3)
    ok = (len(raw3) == len(new_raw) and raw3 == new_raw
          and sc3 == sc and tail3_off == tail2_off)
    print("回读: byte_size=%d 逐字节一致=%s resVison=%r tail=%d"
          % (obj3.byte_size, raw3 == new_raw, sc3["resVison"], len(raw3) - tail3_off))
    if not ok:
        sys.exit("回读自检失败")
    print("自检通过")

    if deploy:
        import os
        if not os.path.exists(BAK):
            pathlib.Path(BAK).write_bytes(pathlib.Path(CDN).read_bytes())
            print("已备份 -> %s" % BAK)
        pathlib.Path(CDN).write_bytes(out)
        print("已部署 -> %s（%d B flags=%#x）" % (CDN, len(out), flags_of(CDN)))


if __name__ == "__main__":
    main()
