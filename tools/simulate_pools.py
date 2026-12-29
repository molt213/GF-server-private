# -*- coding: utf-8 -*-
"""离线蒙特卡洛：GFTool 骨架 + 用户拍板星级表的门槛检查（2026-11-16）。

一条命令跑全量断言（实机验证前的确定性检查）：

    python -B -X utf8 -I tools/simulate_pools.py  # 从测试副本运行

断言（每池 5000 次，全部 PASS 才输出 ALL_PASS）：
  · roll_gun(30,30,30,30)      5★ ∈ [0.3%,2%]、2★ ∈ [65%,75%]、枪种 ⊆ {1,2}
  · roll_gun(400,400,400,400)  5★ ∈ [2%,7%]、枪种 ⊆ {2,3,4}
  · roll_gun(700,700,700,700)  5★ ∈ [4%,9%]、枪种 ⊆ {2,3,4,5} 且 5 出现率 > 0
  · roll_equip_id(150×4)       5★ ∈ [5%,12%]
  · roll_fairy_id(500×4)       全在 obtain=39 池，type 全 ∈ {1,2,3,4}
  · roll_fairy_id(1500,500,1500,800)  type5 出现率 ∈ [15%,40%]
  · 全部取样：人形无 is_additional(col47)=1

枪种一律按 GFTool 口径输出（HG=1 SMG=2 AR=3 RF=4 MG=5 SG=6）。5005 的 col9
是 HG=1 SMG=2 RF=3 AR=4 MG=5 SG=6（AR/RF 互换），换算走
handlers.GUN_COL9_TO_TYPE，不能直接拿 col9 比对。
"""
import collections
import contextlib
import io
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_isolation import require_isolated_root
from test_copy_runtime import enter_copy

enter_copy(require_isolated_root())

import handlers  # noqa: E402 （import 副作用：state 打印一行 [battle]，无害）

N = 5000
TYPE_NAME = {1: "HG", 2: "SMG", 3: "AR", 4: "RF", 5: "MG", 6: "SG"}

fails = []


def check(cond, msg):
    if not cond:
        fails.append(msg)
        print("  FAIL: " + msg)
        return False
    return True


def pct(counter, key, n):
    return 100.0 * counter.get(key, 0) / float(n)


def gun_meta():
    """5005 id → (GFTool 枪种, rank, is_additional)。"""
    meta = {}
    for r in handlers._stc_rows("5005"):
        try:
            gid = int(r[0])
        except (IndexError, TypeError, ValueError):
            continue
        meta[gid] = (handlers._gun_row_type(r), int(r[10]),
                     handlers._is_additional_row(r))
    return meta


def run_gun(costs, label, want_types, p5_lo, p5_hi, need_type=None,
            p2_lo=None, p2_hi=None):
    meta = gun_meta()
    rdist = collections.Counter()
    tdist = collections.Counter()
    bad = []
    with contextlib.redirect_stdout(io.StringIO()):
        for _ in range(N):
            gid = handlers.roll_gun(*costs)
            if gid <= 0 or gid not in meta:
                bad.append("unknown gun_id=%r" % (gid,))
                continue
            gtype, rank, add = meta[gid]
            if add:
                bad.append("is_additional=1 gun_id=%d" % gid)
            rdist[rank] += 1
            tdist[gtype] += 1
    print("== %s roll_gun%s ==" % (label, costs))
    print("  rank dist: %s" % {k: "%.2f%%" % pct(rdist, k, N)
                               for k in sorted(rdist)})
    print("  type dist: %s" % {TYPE_NAME.get(k, k): "%.2f%%" % pct(tdist, k, N)
                               for k in sorted(tdist)})
    if bad:
        print("  sample violations: %d (first: %s)" % (len(bad), bad[0]))
        check(False, "%s 取样违规 %d 条" % (label, len(bad)))
    check(not (set(tdist) - set(want_types)),
          "%s 枪种越界 %s 不在 %s" % (label, sorted(set(tdist) - set(want_types)),
                                    sorted(want_types)))
    p5 = pct(rdist, 5, N)
    check(p5_lo <= p5 <= p5_hi,
          "%s 5★=%.2f%% 不在 [%.1f%%,%.1f%%]" % (label, p5, p5_lo, p5_hi))
    if p2_lo is not None:
        p2 = pct(rdist, 2, N)
        check(p2_lo <= p2 <= p2_hi,
              "%s 2★=%.2f%% 不在 [%.1f%%,%.1f%%]" % (label, p2, p2_lo, p2_hi))
    if need_type:
        got = pct(tdist, need_type, N)
        check(got > 0, "%s %s 出现率 = 0" % (label, TYPE_NAME[need_type]))
    return rdist, tdist


def run_equip():
    by_id = {}
    for r in handlers._stc_rows("5038"):
        try:
            by_id[int(r[0])] = int(r[3])
        except (IndexError, TypeError, ValueError):
            continue
    rdist = collections.Counter()
    bad = 0
    with contextlib.redirect_stdout(io.StringIO()):
        for _ in range(N):
            eid = handlers.roll_equip_id(
                costs={"mp": 150, "ammo": 150, "mre": 150, "part": 150})
            if eid not in by_id:
                bad += 1
                continue
            rdist[by_id[eid]] += 1
    print("== equip roll_equip_id(mp=ammo=mre=part=150) ==")
    print("  rank dist: %s" % {k: "%.2f%%" % pct(rdist, k, N)
                               for k in sorted(rdist)})
    if bad:
        check(False, "equip 未知 equip_id %d 次" % bad)
    p5 = pct(rdist, 5, N)
    check(5.0 <= p5 <= 12.0, "equip 5★=%.2f%% 不在 [5%%,12%%]" % p5)


def fairy_meta():
    """5115 id → (type, obtain_ids 集合)。"""
    meta = {}
    for r in handlers._stc_rows("5115"):
        try:
            fid = int(r[0])
            ftype = int(r[5])
        except (IndexError, TypeError, ValueError):
            continue
        meta[fid] = (ftype, handlers._obtain_flags(r, 34))
    return meta


def run_fairy(costs, label, allow_types, want_type=None,
              lo=None, hi=None):
    meta = fairy_meta()
    tdist = collections.Counter()
    off_pool = []
    bad_type = []
    with contextlib.redirect_stdout(io.StringIO()):
        for _ in range(N):
            fid = handlers.roll_fairy_id({}, costs=costs)
            rec = meta.get(fid)
            if rec is None:
                off_pool.append(fid)
                continue
            ftype, flags = rec
            if "39" not in flags:
                off_pool.append(fid)
            if ftype not in allow_types:
                bad_type.append((fid, ftype))
            tdist[ftype] += 1
    print("== %s roll_fairy_id%s ==" % (label, costs))
    print("  type dist: %s" % {k: "%.2f%%" % pct(tdist, k, N)
                               for k in sorted(tdist)})
    check(not off_pool,
          "%s 出了 obtain=39 池外的 id %d 次（首个 %r）"
          % (label, len(off_pool), off_pool[:3]))
    check(not bad_type,
          "%s 出了 type 越界的妖精 %d 次（首个 %r）"
          % (label, len(bad_type), bad_type[:3]))
    if want_type is not None:
        got = pct(tdist, want_type, N)
        check(lo <= got <= hi,
              "%s type%d=%.2f%% 不在 [%d%%,%d%%]"
              % (label, want_type, got, lo, hi))
    return tdist


def main():
    random.seed()
    print("== iop 个体权重 ==")
    with contextlib.redirect_stdout(io.StringIO()) as buf:
        n_w = len(handlers._iop_weights())
    print("  loaded ids: %d（0 = 走中位数兜底）" % n_w)
    for line in buf.getvalue().strip().split("\n"):
        if "iop_weights" in line:
            print("  " + line)

    print("== 妖精池 ==")
    pool = handlers._fairy_pool({})
    print("  obtain=39 池: %d 只" % len(pool))
    check(len(pool) == 20, "妖精 obtain=39 池 = %d 只（应为 20）" % len(pool))

    run_gun((30, 30, 30, 30), "普通低资源", {1, 2}, 0.3, 2.0,
            p2_lo=65.0, p2_hi=75.0)
    run_gun((400, 400, 400, 400), "普通中资源", {2, 3, 4}, 2.0, 7.0)
    run_gun((700, 700, 700, 700), "普通高资源", {2, 3, 4, 5}, 4.0, 9.0,
            need_type=5)
    run_equip()
    run_fairy({"mp": 500, "ammo": 500, "mre": 500, "part": 500},
              "妖精低资源", {1, 2, 3, 4})
    run_fairy({"mp": 1500, "ammo": 500, "mre": 1500, "part": 800},
              "妖精 type5 门槛", {1, 2, 3, 4, 5, 6}, want_type=5,
              lo=15, hi=40)

    print("== summary ==")
    if fails:
        print("FAIL:" + " | ".join(fails))
        sys.exit(1)
    print("ALL_PASS")


if __name__ == "__main__":
    main()
