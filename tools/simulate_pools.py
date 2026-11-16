# -*- coding: utf-8 -*-
"""离线蒙特卡洛：工厂出池契约门槛（用户口径 2026-11-16）。

一条命令跑全量断言（下一阶段实机验证前的确定性检查）：

    python -X utf8 D:/claude/gf/gfserver/tools/simulate_pools.py

断言（5000 次/池）：
  · 普通公式 roll_gun(30,30,30,30)：无 type6（SG 不在普通池，官方设定）；
    无 is_additional（col47）=1 的联动人形。
  · heavy roll_gun(30,30,30,30, build_heavy=1)：出现 type6（重型池含
    SG 32 支；5000 次期望数百次量级，为 0 判失败）。
  · roll_fairy_id：无 rank 6（6★ 妖精不得出池）。
另打印三池剔除联动前后的池大小与各分布。

表来源：server/data/stc/5005.json / 5115.json（col47 为字符串 "0"/"1"，
port 导出版是布尔 true/false，判定兼容两种形态）。
"""
import collections
import contextlib
import io
import os
import random
import sys

ROOT = r"D:/claude/gf/gfserver"
SERVER = os.path.join(ROOT, "server")
sys.path.insert(0, SERVER)
os.chdir(ROOT)

import handlers  # noqa: E402 （import 副作用：state 打印一行 [battle]，无害）

N = 5000

violations = []


def fail(msg):
    print("VIOLATION:" + msg)
    violations.append(msg)


def row_flags(row, col):
    try:
        return set(x for x in str(row[col] or "").split(",") if x)
    except (IndexError, TypeError):
        return set()


def row_additional(row):
    """col47 is_additional 真值：兼容布尔 true/false 与字符串 "0"/"1"。"""
    try:
        v = row[47]
    except (IndexError, TypeError):
        return False
    if v is None:
        return False
    if isinstance(v, bool):
        return v
    return str(v).strip() == "1"


def main():
    random.seed()
    rows = [r for r in handlers._stc_rows("5005") if r]
    fairy_rows = handlers._stc_rows("5115")

    # ---- 池大小（剔除联动前后），obtain in {1,2,3}，id<9000 ----
    print("== pool sizes (5005 id<9000, obtain_ids in {1,2,3}) ==")
    meta = {}
    for r in rows:
        try:
            gid = int(r[0])
            t = int(r[9])
            rk = int(r[10])
        except (IndexError, TypeError, ValueError):
            continue
        meta[gid] = (t, row_additional(r), rk)

    for ob in (1, 2, 3):
        pl = [r for r in rows
              if int(r[0]) < 9000 and str(ob) in row_flags(r, 49)]
        add = [r for r in pl if row_additional(r)]
        keep = [r for r in pl if not row_additional(r)]
        print("  obtain=%d: before=%d add=%d after=%d" %
              (ob, len(pl), len(add), len(keep)))
        if len(keep) < 30:
            fail("obtain=%d pool after removal %d < 30" % (ob, len(keep)))

    # ---- normal pool ----
    print("== normal roll_gun(30,30,30,30) x%d ==" % N)
    tdist = collections.Counter()
    rdist = collections.Counter()
    n_bad = 0
    with contextlib.redirect_stdout(io.StringIO()):
        for _ in range(N):
            gid = handlers.roll_gun(30, 30, 30, 30)
            if gid <= 0 or gid not in meta:
                fail("normal pool unknown gun_id=%r" % gid)
                n_bad += 1
                continue
            t, add, rk = meta[gid]
            if t == 6:
                fail("normal pool got SG/type6 gun_id=%d" % gid)
                n_bad += 1
            if add:
                fail("normal pool got linked gun_id=%d (col47 truthy)" % gid)
                n_bad += 1
            tdist[t] += 1
            rdist[rk] += 1
    print("  type dist: %s" % dict(sorted(tdist.items())))
    print("  rank dist: %s" % dict(sorted(rdist.items())))
    print("  violations: %d" % n_bad)

    # ---- heavy pool ----
    print("== heavy roll_gun(30,30,30,30, build_heavy=1) x%d ==" % N)
    tdist_h = collections.Counter()
    rdist_h = collections.Counter()
    sg_hits = 0
    with contextlib.redirect_stdout(io.StringIO()):
        for _ in range(N):
            gid = handlers.roll_gun(30, 30, 30, 30, build_heavy=1)
            if gid <= 0 or gid not in meta:
                fail("heavy pool unknown gun_id=%r" % gid)
                continue
            t, add, rk = meta[gid]
            if t == 6:
                sg_hits += 1
            tdist_h[t] += 1
            rdist_h[rk] += 1
    print("  type dist: %s" % dict(sorted(tdist_h.items())))
    print("  rank dist: %s" % dict(sorted(rdist_h.items())))
    print("  SG(type6) hits: %d (expected hundreds)" % sg_hits)
    if sg_hits == 0:
        fail("heavy pool 5000 rolls no SG(type6)")

    # ---- fairy ----
    print("== roll_fairy_id x%d ==" % N)
    frank = {}
    for r in fairy_rows:
        try:
            frank[int(r[0])] = int(r[5])
        except (IndexError, TypeError, ValueError):
            continue
    fdist = collections.Counter()
    with contextlib.redirect_stdout(io.StringIO()):
        for _ in range(N):
            fid = handlers.roll_fairy_id({}, costs=None)
            rk = frank.get(fid)
            if rk is None:
                rk = handlers._FAIRY_TABLE_FALLBACK.get(fid, (0,))[0]
            if rk == 6:
                fail("fairy got rank6 fairy_id=%d" % fid)
            fdist[rk] += 1
    print("  rank dist: %s" % dict(sorted(fdist.items())))

    print("== summary ==")
    if violations:
        print("%d violations" % len(violations))
        sys.exit(1)
    print("ALL_PASS")


if __name__ == "__main__":
    main()
