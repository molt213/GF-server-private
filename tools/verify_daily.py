"""灰域数据层验收（纯函数单测 + 数据/包集成断言）。

覆盖 IMPL 条目 8.1（数据部分）：
  1. 12 张 daily_*.json（5195/5200/5201/5203/5206/5207/5208/5210/5211/
     5212/5230/5231）+ 5209 daily_pass.json 存在、行数/列名与契约一致；
  2. 地图生成：难度分池、确定性、spot 结构、任务/事件/装甲突击字段；
  3. 任务选择：5203 组合覆盖、昼夜池归属、5016.mission_item 点数；
  4. 路线校验：150 条官方路线合法；route2 合法且不同于官方；非法路线拒绝；
     plan 串解析与校验；
  5. 积分轮次：MaxPoint/round/绝对阈值/首轮 gift vs 普通轮 gift2；
  6. 三周重置：5209 窗口连续性、21 天追加、边界换行、cycle 过期/换行；
  7. 掉落：5207 候选、首通优先未拥有、重复转资源、难度 4 组件；
  8. 5209 PC 10 列 → Android 9 列映射 + zip 内实际条目独立解析；
  9. L1 状态键 schema + "所有写入走 state.mutate" 的结构断言。

只读：纯函数/表/zip 断言不写盘；mutator 测试把 state.L1_FILE 临时指到
tempdir，真实 l1.json 全程不动（结束时哈希变了只告警，防并发误报）。
运行：python tools/verify_daily.py
"""
import contextlib
import hashlib
import inspect
import io
import json
import os
import re
import shutil
import struct
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).absolute().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from test_isolation import require_isolated_root
from test_copy_runtime import enter_copy

enter_copy(require_isolated_root(ROOT))

import daily_data as dd                              # noqa: E402
import state                                        # noqa: E402

L1_FILE = ROOT / "server" / "content" / "player" / "l1.json"
ZIP_FILE = ROOT / "server" / "data" / "cdn" / "stc_package.zip"
VERSION_FILE = ROOT / "server" / "data" / "cdn" / "stc_version.json"

_L1_BEFORE = None


def setUpModule():
    global _L1_BEFORE
    _L1_BEFORE = hashlib.sha256(L1_FILE.read_bytes()).hexdigest()


def tearDownModule():
    after = hashlib.sha256(L1_FILE.read_bytes()).hexdigest()
    if after != _L1_BEFORE:
        # 只告警不失败：动态工作流里可能有别的代理并发写 L1。
        print("WARN: l1.json 在验收期间发生变化（并发写入？）；"
              "本脚本的 mutator 测试全部跑在临时 L1 上。")


def _parse_pass_stc(blob):
    """独立解析 5209.stc（9 列 iissssssi）→ rows，用于校验打包结果。"""
    tid, _payload, nrows, ncols = struct.unpack_from("<HIIB", blob, 0)
    assert tid == 5209 and ncols == 9, (tid, ncols)
    types = list(blob[11:11 + ncols])
    p = 11 + ncols
    _first, first_off = struct.unpack_from("<II", blob, p)
    ndir = (first_off - p) // 8

    def read_val(t, off):
        if t == 0x0B:
            ln = struct.unpack_from("<H", blob, off + 1)[0]
            return blob[off + 3:off + 3 + ln].decode("utf-8"), off + 3 + ln
        if t == 0x01:
            return bool(blob[off]), off + 1
        if t in (0x05, 0x08):
            return struct.unpack_from("<i", blob, off)[0], off + 4
        raise ValueError(t)

    rows = []
    for blk in range(ndir):
        _rid, off = struct.unpack_from("<II", blob, p + blk * 8)
        end = (struct.unpack_from("<I", blob, p + (blk + 1) * 8 + 4)[0]
               if blk + 1 < ndir else len(blob))
        while off < end:
            vals = []
            for t in types:
                v, off = read_val(t, off)
                vals.append(v)
            rows.append(vals)
    assert len(rows) == nrows, (len(rows), nrows)
    return types, rows


class StateMutationTest(unittest.TestCase):
    """用临时 L1 跑 mutator：验证 7 个状态键真的由 state.mutate 落盘、
    重放幂等、积分跨档、三周换期。真实 l1.json 全程不动。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="gf_daily_verify_"))
        self.l1 = self.tmp / "l1.json"
        self.l1.write_text(json.dumps({
            "user_info": {"id": "1001"},
            "item_with_user_info": [],
            "gun_with_user_info": [],
        }), encoding="utf-8")
        self.saved_paths = (state.L1_FILE, state.L1_TMP, state.L1_LOG)
        state.L1_FILE = self.l1
        state.L1_TMP = self.tmp / "l1.json.tmp"
        state.L1_LOG = self.tmp / "l1.changes.log"
        self.saved_gate = os.environ.get("GF_DAILY")
        os.environ["GF_DAILY"] = "1"

    def tearDown(self):
        state.L1_FILE, state.L1_TMP, state.L1_LOG = self.saved_paths
        if self.saved_gate is None:
            os.environ.pop("GF_DAILY", None)
        else:
            os.environ["GF_DAILY"] = self.saved_gate
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _rows(self):
        return json.loads(self.l1.read_text(encoding="utf-8"))

    def test_ensure_creates_all_keys(self):
        rows = dd.pass_rows()
        now = dd.parse_dt(rows[40]["start_time"])
        payload = dd.ensure_state(now=now)
        d = self._rows()
        for key in dd.STATE_KEYS:
            self.assertIn(key, d, "ensure_state 没有落盘 %s" % key)
        status = d["daily_status_with_user_info"]
        self.assertEqual(status["map_id"], d["daily_cycle"]["map_id"])
        self.assertEqual(status["cycle"], d["daily_cycle"]["cycle_id"])
        self.assertGreater(status["total_spot_num"], 0)
        self.assertTrue(d["daily_map_with_user_info"])
        self.assertEqual(payload["daily_pt_item"],
                         {"10736": 0})
        log = (self.tmp / "l1.changes.log").read_text(encoding="utf-8")
        self.assertIn("daily: ensure state", log)

    def test_battle_points_prizes_idempotent(self):
        rows = dd.pass_rows()
        now = dd.parse_dt(rows[40]["start_time"])
        # 预置 190 点，跨过首档 200
        d0 = self._rows()
        d0["item_with_user_info"] = [
            {"id": "1", "item_id": "10736", "number": "190",
             "last_recover_time": "0"}]
        self.l1.write_text(json.dumps(d0), encoding="utf-8")
        dd.ensure_state(now=now)
        d = self._rows()
        spot = None
        for s in d["daily_map_with_user_info"]:
            if int(s["spot_type"]) in (1, 2, 3, 6) \
                    and int(s["day_mission_id"]) > 0:
                spot = s
                break
        self.assertIsNotNone(spot)
        res = dd.apply_battle_result(True, spot["spot_id"],
                                     spot["day_mission_id"], now)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["pt_before"], 190)
        self.assertEqual(res["pt_total"], 190 + res["pt_added"])
        self.assertGreater(res["pt_added"], 0)
        self.assertTrue(any(p["prize_id"] == 150001
                            for p in res["point_prizes"]),
                        res["point_prizes"])
        self.assertEqual(dd.item_count(self._rows(), 10736),
                         res["pt_total"])
        droptest_shape(res["drop"])
        # 重放：不重复加分/发奖
        res2 = dd.apply_battle_result(True, spot["spot_id"],
                                      spot["day_mission_id"], now)
        self.assertTrue(res2["replay"])
        self.assertEqual(dd.item_count(self._rows(), 10736),
                         res["pt_total"])
        claimed = self._rows()["daily_point_claimed"]
        cyc = str(res["point_prizes"][0]["round"])
        self.assertIn(cyc, claimed)

    def test_save_plan_and_event_option(self):
        rows = dd.pass_rows()
        now = dd.parse_dt(rows[40]["start_time"])
        dd.ensure_state(now=now)
        d = self._rows()
        map_id = d["daily_cycle"]["map_id"]
        off = dd.official_route(map_id)
        alt = dd.build_alt_route(map_id, off)
        # 起点（sub_type=1）生成即 spot_num=1，不能当目标点
        by_id = {int(s["spot_id"]): s
                 for s in d["daily_map_with_user_info"]}
        targets = [x for x in alt
                   if int(by_id[x]["sub_type"] or 0) != 1][:3]
        plan = "50,1|" + ",".join(str(x) for x in targets)
        res = dd.save_plan(plan, now)
        self.assertTrue(res["ok"], res)
        d = self._rows()
        self.assertEqual(d["daily_status_with_user_info"]["plan"], plan)
        self.assertEqual(d["daily_cycle"]["plan_ids"], targets)
        # 事件选项：写 fight_environment_skill + 标记事件点完成
        spot = None
        for s in d["daily_map_with_user_info"]:
            if int(s["spot_type"]) == 4 and s["event_options"]:
                spot = s
                break
        self.assertIsNotNone(spot)
        opt = dd._split_ints(spot["event_options"])[0]
        res = dd.apply_event_option(spot["spot_id"], opt, now)
        self.assertTrue(res["ok"], res)
        d = self._rows()
        status = d["daily_status_with_user_info"]
        self.assertTrue(status["fight_environment_skill"].startswith(
            "%d," % opt))
        self.assertIn(int(spot["spot_id"]), status["completed_spots"])
        self.assertEqual(d["daily_event_state"]["option_id"], opt)
        self.assertEqual(d["daily_event_state"]["spot_id"],
                         int(spot["spot_id"]))

    def test_route_check_and_list(self):
        rows = dd.pass_rows()
        now = dd.parse_dt(rows[40]["start_time"])
        dd.ensure_state(now=now)
        res = dd.set_route_check(1, 1, now)
        self.assertTrue(res["ok"], res)
        view = dd.read_state()
        ent = view["daily_map_route_with_user_info"]["1"]
        self.assertEqual(ent["is_check"], 1)
        self.assertTrue(ent["route"])
        self.assertTrue(ent["route2"])
        payload = dd.route_list_payload(view)
        self.assertEqual(len(payload["map_route_list"]), 150)
        self.assertEqual(payload["map_route_list"]["1"]["is_check"], 1)

    def test_exmission_and_simu(self):
        rows = dd.pass_rows()
        now = dd.parse_dt(rows[40]["start_time"])
        dd.ensure_state(now=now)
        dd.reset_map(4, now)
        d = self._rows()
        self.assertEqual(int(d["daily_cycle"]["difficulty"]), 4)
        spot = None
        for s in d["daily_map_with_user_info"]:
            if int(s["spot_type"]) == 7:
                spot = s
                break
        self.assertIsNotNone(spot)
        mission = int(spot["ex_mission_id"])
        res = dd.apply_battle_result(True, spot["spot_id"], mission, now)
        self.assertTrue(res["ok"], res)
        d = self._rows()
        self.assertEqual(int(d["daily_status_with_user_info"]
                             ["total_ex_num"]), 1)
        self.assertTrue(any(int(r["mission_id"]) == mission
                            for r in d["daily_exmission_log"]))
        # 扫荡：3 次/周期（间隔 >2s，避免被当作网络重放）
        for i, expect in enumerate((2, 1, 0)):
            r = dd.simu(mission, now + (i + 1) * 5)
            self.assertTrue(r["ok"], r)
            self.assertEqual(r["ex_ticket"], expect)
        self.assertFalse(dd.simu(mission, now + 20)["ok"])
        # 2 秒内的重复请求按重放处理：不扣票
        def bump(d):
            d["daily_status_with_user_info"]["ex_ticket"] = 1
        state.mutate(bump, "test: simu ticket=1")
        first = dd.simu(mission, now + 30)
        again = dd.simu(mission, now + 30)
        self.assertTrue(first["ok"])
        self.assertTrue(again.get("replay"))
        self.assertEqual(again["ex_ticket"], first["ex_ticket"])
        self.assertEqual(dd.get_exmission_log(mission)["log"][0]
                         ["mission_id"], mission)

    def test_finish_and_perfect_bonus(self):
        """打完全部必打点：boss 全清发 finish 点数，全点完成发 perfect 点数。"""
        rows = dd.pass_rows()
        now = dd.parse_dt(rows[40]["start_time"])
        dd.ensure_state(now=now)
        d = self._rows()
        spots = d["daily_map_with_user_info"]
        # 事件点先做（perfect 只在战斗结算里判，事件必须先完成）
        for s in spots:
            if int(s["spot_type"]) == 4:
                opt = dd._split_ints(s["event_options"])[0]
                self.assertTrue(dd.apply_event_option(
                    s["spot_id"], opt, now)["ok"])
        for s in dd.required_spots(spots):
            mission = dd.spot_mission(s, 1)
            if not mission:
                continue
            self.assertTrue(dd.apply_battle_result(
                True, s["spot_id"], mission, now)["ok"])
        d = self._rows()
        status = d["daily_status_with_user_info"]
        self.assertEqual(int(status.get("finish_prize") or 0),
                         dd.config_map("daily_finish_prize").get(1, 0))
        self.assertEqual(int(status.get("perfect_prize") or 0),
                         dd.config_map("daily_perfect_prize").get(1, 0))
        claimed = d["daily_point_claimed"][str(d["daily_cycle"]["cycle_id"])]
        self.assertIn("finish", claimed)
        self.assertIn("perfect", claimed)
        self.assertEqual(len(status["completed_spots"]),
                         len(dd.required_spots(spots)))

    def test_three_week_rotation(self):
        rows = dd.pass_rows()
        row = rows[40]
        start = dd.parse_dt(row["start_time"])
        end = dd.parse_dt(row["end_time"])
        dd.ensure_state(now=start)
        cyc1 = self._rows()["daily_cycle"]
        self.assertEqual(cyc1["rotate_end_time"], end)
        # 周期最后一天仍不换
        dd.ensure_state(now=end - 1)
        self.assertEqual(self._rows()["daily_cycle"]["cycle_id"],
                         cyc1["cycle_id"])
        # 到 end 换期：新 cycle、换 map、进度清零、item 跟随 5209 行
        dd.ensure_state(now=end)
        d = self._rows()
        cyc2 = d["daily_cycle"]
        self.assertEqual(cyc2["cycle_id"], cyc1["cycle_id"] + 1)
        self.assertEqual(cyc2["rotate_start_time"], end)
        self.assertEqual(cyc2["rotate_end_time"],
                         dd.parse_dt(rows[41]["end_time"]))
        self.assertEqual(cyc2["item_id"], int(rows[41]["item"]))
        self.assertEqual(int(d["daily_status_with_user_info"]
                             ["total_complete_num"]), 0)
        self.assertEqual(d["daily_status_with_user_info"]["completed_spots"],
                         [])
        self.assertEqual(d["daily_event_state"], {})


def droptest_shape(drop):
    """mission_drop 必须是 4 个对象键（契约 §4.3）。"""
    assert set(drop) == {"gun", "equip", "component", "v_component"}, drop
    for v in drop.values():
        assert isinstance(v, dict), drop
    return drop


class TablesTest(unittest.TestCase):
    """12 张 daily 表 + 5209 派生表。"""

    def test_all_tables_present(self):
        for tid in (5195, 5200, 5201, 5203, 5206, 5207, 5208, 5210, 5211,
                    5212, 5230, 5231):
            rows = dd.table(tid)
            self.assertTrue(rows, "表 %d 没有行" % tid)
            raw = dd._raw(dd.TABLES[tid][0])
            self.assertEqual(len(rows), raw["nrows"], "表 %d 行数不符" % tid)
            self.assertEqual(len(raw["columns"]), raw["ncols"],
                             "表 %d 列名数不符" % tid)
        self.assertEqual(len(dd.table(5208)), 10300)
        self.assertEqual(len(dd.table(5195)), 141)
        self.assertEqual(len(dd.table(5203)), 138)

    def test_pass_table_present(self):
        rows = dd.pass_rows()
        self.assertGreaterEqual(len(rows), 35)
        self.assertEqual(dd.TABLES[5209][1],
                         ["id", "type", "pt", "gift", "gift2", "start_time",
                          "end_time", "gift_background", "item"])

    def test_event_options_reference_5211(self):
        ids = {int(r["id"]) for r in dd.table(5211)}
        for ev in dd.table(5210):
            for opt in dd._split_ints(ev.get("options")):
                self.assertIn(opt, ids, "5210 %s 引用了不存在的 5211 %s"
                              % (ev["id"], opt))


class MapGenTest(unittest.TestCase):
    def test_map_selection_deterministic_and_pooled(self):
        for diff in (1, 2, 3, 4):
            a = dd.select_map_id(diff, 7)
            b = dd.select_map_id(diff, 7)
            self.assertEqual(a, b, "同一 cycle/difficulty 选图不稳定")
            self.assertEqual(dd.layout_label(a), dd.difficulty_label(diff))
            self.assertIn(a, dd.map_pool(dd.difficulty_label(diff)))

    def test_spot_generation_shape(self):
        ex_ids = {int(r["mission_id"]) for r in dd.table(5231)}
        event_ids = {int(r["id"]) for r in dd.table(5210)}
        option_ids = {int(r["id"]) for r in dd.table(5211)}
        mission_ids = set(dd._mission_meta())
        for diff in (1, 4):
            map_id = dd.select_map_id(diff, 3)
            spots = dd.generate_spots(map_id, diff, 3)
            self.assertEqual(len(spots), len(dd.map_spots(map_id)))
            ids = [s["spot_id"] for s in spots]
            self.assertEqual(len(ids), len(set(ids)), "spot_id 重复")
            self.assertTrue(any(int(s["sub_type"]) == 1 for s in spots))
            self.assertTrue(any(int(s["sub_type"]) == 2 for s in spots))
            for s in spots:
                ty = int(s["spot_type"])
                if ty in (1, 2, 3, 6):
                    self.assertRegex(s["mission"], r"^1:\d+,2:\d+$")
                    day = int(s["day_mission_id"])
                    night = int(s["night_mission_id"])
                    self.assertIn(day, mission_ids)
                    self.assertIn(night, mission_ids)
                    day_row = dd.find_mission_group(ty, diff,
                                                    int(s["difficulty_group"]),
                                                    1)
                    night_row = dd.find_mission_group(
                        ty, diff, int(s["difficulty_group"]), 2)
                    self.assertEqual(
                        dd.mission_pt(day, int((day_row or {}).get("daily_pt")
                                               or 0))[0],
                        s["mission_pt_day"])
                    self.assertEqual(
                        dd.mission_pt(night,
                                      int((night_row or {}).get("daily_pt")
                                          or 0))[0],
                        s["mission_pt_night"])
                elif ty == 4:
                    self.assertIn(int(s["event"]), event_ids)
                    opts = dd._split_ints(s["event_options"])
                    self.assertGreaterEqual(len(opts), 1)
                    self.assertTrue(set(opts) <= option_ids)
                elif ty == 5:
                    self.assertEqual(s["mission"], "")
                    self.assertEqual(int(s["event"]), 0)
                elif ty == 7:
                    self.assertIn(int(s["ex_mission_id"]), ex_ids)
                    self.assertGreater(int(s["vehicle_id"]), 0)
            status = dd.build_status(map_id, diff, 3, spots)
            self.assertEqual(status["map_id"], map_id)
            self.assertEqual(status["difficulty"], diff)
            self.assertEqual(status["spot_id"], dd.start_spot(spots))
            self.assertEqual(
                status["total_spot_num"],
                len([s for s in spots if int(s["spot_type"]) not in (5, 7)]))
            for key in ("id", "user_id", "map_id", "difficulty", "spot_id",
                        "prev_spot_id", "skill_incr_id",
                        "fight_environment_skill", "ex_ticket",
                        "rotate_start_time", "total_spot_num",
                        "total_boss_num", "total_complete_num", "plan",
                        "mission_drop", "total_ex_num"):
                self.assertIn(key, status, "status 缺官方键 %s" % key)

    def test_spot_generation_stable(self):
        map_id = dd.select_map_id(2, 5)
        a = dd.generate_spots(map_id, 2, 5)
        b = dd.generate_spots(map_id, 2, 5)
        self.assertEqual(json.dumps(a, sort_keys=True),
                         json.dumps(b, sort_keys=True))

    def test_difficulty4_has_exmission_points(self):
        map_id = dd.select_map_id(4, 1)
        spots = dd.generate_spots(map_id, 4, 1)
        self.assertTrue(any(int(s["spot_type"]) == 7 for s in spots),
                        "难度 4 的 label2 地图应有 spot_type=7 装甲突击点")


class MissionTest(unittest.TestCase):
    def test_group_coverage(self):
        for ty in (1, 2, 3):
            for diff in (1, 2, 3, 4):
                for dg in (1, 2, 3, 4, 5):
                    for st in (1, 2):
                        self.assertIsNotNone(
                            dd.find_mission_group(ty, diff, dg, st),
                            "缺 5203 行 type=%d diff=%d dg=%d st=%d"
                            % (ty, diff, dg, st))
        for diff in (1, 2, 3, 4):
            for st in (1, 2):
                self.assertIsNotNone(dd.find_mission_group(6, diff, 1, st))

    def test_day_night_membership(self):
        for diff in (1, 4):
            map_id = dd.select_map_id(diff, 2)
            for s in dd.generate_spots(map_id, diff, 2):
                if int(s["spot_type"]) != 1 or int(s["sub_type"]):
                    continue
                dg = int(s["difficulty_group"])
                day_row = dd.find_mission_group(1, diff, dg, 1)
                night_row = dd.find_mission_group(1, diff, dg, 2)
                if day_row:
                    self.assertIn(int(s["day_mission_id"]),
                                  dd._split_ints(day_row["mission_group"]))
                if night_row:
                    self.assertIn(int(s["night_mission_id"]),
                                  dd._split_ints(night_row["mission_group"]))

    def test_mission_item_points(self):
        self.assertEqual(dd.mission_pt(500001, 0), (30, 10736))
        self.assertEqual(dd.mission_pt(500002, 0), (45, 10736))
        # 560xxx 没有 mission_item，回退 5203.daily_pt / 调用方给的 fallback
        self.assertEqual(dd.mission_pt(560001, 99), (99, 0))

    def test_pick_mission_deterministic(self):
        a = dd.pick_mission(1, 3, 2, 1, ("x", 1, 2, 3))
        b = dd.pick_mission(1, 3, 2, 1, ("x", 1, 2, 3))
        self.assertEqual(a, b)
        self.assertGreater(a[0], 0)

    def test_simulate_win_threshold(self):
        low = {"gun_with_user_info": [{"gun_level": "10"}]}
        high = {"gun_with_user_info": [{"gun_level": "200"}]}
        self.assertFalse(dd.simulate_win(low, 4, 560001))
        self.assertTrue(dd.simulate_win(high, 4, 560001))
        self.assertTrue(dd.simulate_win(high, 1, 500001))


class RouteTest(unittest.TestCase):
    def test_official_routes_valid(self):
        rows = dd.table(5230)
        self.assertEqual(len(rows), 150)
        for row in rows:
            mid = int(row["map_id"])
            ids = dd._split_ints(row["route"])
            ok, why = dd.route_is_valid(mid, ids)
            self.assertTrue(ok, "官方路线非法 map=%s: %s" % (mid, why))
            ok, why = dd.route_is_valid(mid, ids, require_start=True)
            self.assertTrue(ok, "官方路线首点不是起点 map=%s: %s"
                            % (mid, why))

    def test_alt_route_valid(self):
        max_range = dd.config_int("daily_spot_range", 10)
        self.assertEqual(max_range, 10)
        for mid in dd.map_ids():
            off = dd.official_route(mid)
            alt = dd.build_alt_route(mid, off)
            ok, why = dd.route_is_valid(mid, alt, max_len=max_range,
                                        require_start=True)
            self.assertTrue(ok, "route2 非法 map=%s: %s %r"
                            % (mid, why, alt))
            self.assertNotEqual(alt, off, "route2 与官方路线相同 map=%s" % mid)
            self.assertEqual(alt, dd.build_alt_route(mid, off),
                             "route2 缓存后不一致 map=%s" % mid)

    def test_reject_invalid_routes(self):
        mid = 1
        off = dd.official_route(mid)
        start = off[0]
        self.assertFalse(dd.route_is_valid(mid, [start, start])[0])
        self.assertFalse(dd.route_is_valid(mid, [9999])[0])
        nbrs = set(dd.neighbors(1, start))
        other = None
        for s in dd.map_spots(mid):
            sid = int(s["spot_id"])
            if sid != start and sid not in nbrs \
                    and int(s["spot_type"]) != 5:
                other = sid
                break
        self.assertIsNotNone(other, "找不到非邻接点")
        self.assertFalse(dd.route_is_valid(mid, [start, other])[0])
        obs = [int(s["spot_id"]) for s in dd.map_spots(mid)
               if int(s["spot_type"]) == 5][0]
        self.assertFalse(dd.route_is_valid(mid, [start, obs])[0])

    def test_plan_parse(self):
        p = dd.parse_plan("120,1|63,56,57,58")
        self.assertEqual(p["score"], 120)
        self.assertTrue(p["onlyuseticket"])
        self.assertEqual(p["ids"], [63, 56, 57, 58])
        self.assertFalse(dd.parse_plan("120,0|63")["onlyuseticket"])
        for bad in ("", "120|1,2", "a,1|1", "120,2|1,2", "120,1|1,,2",
                    "120,1|1,x"):
            self.assertIsNone(dd.parse_plan(bad), "应拒绝 %r" % bad)

    def test_validate_plan(self):
        mid = 1
        spots = dd.generate_spots(mid, 1, 1)
        start = dd.start_spot(spots)
        off = dd.official_route(mid)
        # 起点（sub_type=1）生成时就是 spot_num=1（haveFinish），不能作为目标点
        route = [x for x in off if x != start][:5]
        plan = "100,0|" + ",".join(str(x) for x in route)
        res = dd.validate_plan(mid, plan, spots=spots, current_spot=start)
        self.assertTrue(res["ok"], res)
        # 已完成点
        done_spots = json.loads(json.dumps(spots))
        for s in done_spots:
            if int(s["spot_id"]) == route[0]:
                s["spot_num"] = 1
        res = dd.validate_plan(mid, plan, spots=done_spots,
                               current_spot=start)
        self.assertFalse(res["ok"])
        self.assertIn("已完成", res["reason"])
        # 客户端「全选」：目标点之间由 AI 寻路，不要求 5195 直接相邻
        # （实机 34 点计划里 99→85 实际经 92），但必须连通。
        lab = dd.layout_label(mid)
        by_id = {int(s["spot_id"]): s for s in spots}
        non_adj = None
        for sid in by_id:
            if sid == start or int(by_id[sid]["spot_type"]) == 5:
                continue
            if not dd.is_adjacent(lab, start, sid) and dd.reachable(
                    lab, start, sid,
                    lambda x: x not in by_id
                    or int(by_id[x]["spot_type"]) != 5):
                non_adj = sid
                break
        self.assertIsNotNone(non_adj)
        res = dd.validate_plan(mid, "100,0|%d" % non_adj,
                               spots=spots, current_spot=start)
        self.assertTrue(res["ok"],
                        "[%r] 客户端可达但不直接相邻的点应接受：%r"
                        % (non_adj, res))
        # 超过 daily_spot_range(10) 的合法路径不再整单拒绝（实机 34 点全选）
        from collections import deque as _deque
        q = _deque([(start, [start])])
        seen = {start}
        longest = [start]
        while q:
            cur, path = q.popleft()
            if len(path) > len(longest):
                longest = path
            for nxt in dd.neighbors(lab, cur):
                if nxt in seen or nxt not in by_id \
                        or int(by_id[nxt]["spot_type"]) == 5:
                    continue
                seen.add(nxt)
                q.append((nxt, path + [nxt]))
        # 去掉起点（起点已完成），余下都是未完成目标点
        targets = longest[1:]
        self.assertGreater(len(targets), 10)
        res = dd.validate_plan(
            mid, "100,0|" + ",".join(str(x) for x in targets),
            spots=spots, current_spot=start)
        self.assertTrue(res["ok"], "[%r] %r" % (targets, res))
        # 障碍点仍然拒绝
        obstacle = next((int(s["spot_id"]) for s in spots
                         if int(s["spot_type"]) == 5), None)
        if obstacle is not None:
            res = dd.validate_plan(mid, "100,0|%d" % obstacle,
                                    spots=spots)
            self.assertFalse(res["ok"])
            self.assertIn("障碍", res["reason"])


class PointTest(unittest.TestCase):
    def _lists(self):
        return dd.pass_prize_lists(dd.pass_rows()[0])

    def test_round_math(self):
        self.assertEqual(dd.point_round(0, 6000), 1)
        self.assertEqual(dd.point_round(5999, 6000), 1)
        self.assertEqual(dd.point_round(6000, 6000), 1)
        self.assertEqual(dd.point_round(6001, 6000), 2)
        self.assertEqual(dd.point_round(12000, 6000), 2)
        self.assertEqual(dd.point_round(12001, 6000), 3)
        self.assertEqual(dd.abs_threshold(2, 200, 6000), 6200)

    def test_prize_crossing(self):
        pt, gift, gift2 = self._lists()
        self.assertEqual(len(pt), 30)
        self.assertEqual(pt[-1], 6000)
        self.assertEqual(gift[0], 150001)
        self.assertEqual(gift2[0], 150031)
        one = dd.point_prizes(0, 200, pt, gift, gift2)
        self.assertEqual(len(one), 1)
        self.assertEqual(one[0]["prize_id"], 150001)
        all_first = dd.point_prizes(0, 6000, pt, gift, gift2)
        self.assertEqual(len(all_first), 30)
        self.assertTrue(all(p["round"] == 1 for p in all_first))
        first_normal = dd.point_prizes(0, 6200, pt, gift, gift2)
        self.assertEqual(len(first_normal), 31)
        self.assertEqual(first_normal[-1]["round"], 2)
        self.assertEqual(first_normal[-1]["prize_id"], 150031)
        only_normal = dd.point_prizes(6000, 6200, pt, gift, gift2)
        self.assertEqual(len(only_normal), 1)
        self.assertEqual(only_normal[0]["prize_id"], 150031)
        self.assertEqual(dd.point_prizes(200, 200, pt, gift, gift2), [])
        self.assertEqual(dd.point_prizes(300, 200, pt, gift, gift2), [])


class ResetTest(unittest.TestCase):
    def test_pass_windows(self):
        rows = dd.pass_rows()
        self.assertGreaterEqual(len(rows), 35)
        # PC 原始 34 行原样保留：id 1..34，item 10703..10736
        self.assertEqual([int(r["id"]) for r in rows[:34]],
                         list(range(1, 35)))
        self.assertEqual([int(r["item"]) for r in rows[:34]],
                         list(range(10703, 10737)))
        self.assertEqual(int(rows[33]["id"]), 34)
        self.assertEqual(rows[33]["end_time"], rows[34]["start_time"],
                         "追加窗口没有接在 PC 最后一行之后")
        for i, r in enumerate(rows):
            self.assertLess(dd.parse_dt(r["start_time"]),
                            dd.parse_dt(r["end_time"]))
        for i in range(34, len(rows)):
            self.assertEqual(
                dd.parse_dt(rows[i]["end_time"])
                - dd.parse_dt(rows[i]["start_time"]), 21 * 86400,
                "追加行 %s 不是三周窗口" % rows[i]["id"])
            if i + 1 < len(rows):
                self.assertEqual(rows[i]["end_time"],
                                 rows[i + 1]["start_time"])
        # 当前时间与 2026-2027 均在窗口内
        for t in (time.time(),
                  dd.parse_dt("2026-06-01 00:00:00"),
                  dd.parse_dt("2027-06-01 00:00:00"),
                  dd.parse_dt("2027-12-31 00:00:00")):
            w = dd.pass_window(int(t))
            self.assertIsNotNone(w)
            self.assertTrue(dd.parse_dt(w["start_time"]) <= int(t)
                            < dd.parse_dt(w["end_time"]),
                            "时间 %s 未被 5209 窗口覆盖" % t)
        # 边界：end 时刻归下一行
        boundary = dd.parse_dt(rows[34]["end_time"])
        self.assertEqual(int(dd.pass_window(boundary)["id"]),
                         int(rows[35]["id"]))

    def test_cycle_rotation(self):
        rows = dd.pass_rows()
        row = rows[34]
        start = dd.parse_dt(row["start_time"])
        end = dd.parse_dt(row["end_time"])
        cyc = dd.build_cycle(4, 1, row, start)
        self.assertEqual(cyc["cycle_id"], 1)
        self.assertEqual(cyc["rotate_end_time"], end)
        self.assertEqual(cyc["item_id"], 10736)
        self.assertEqual(cyc["map_id"], dd.select_map_id(4, 1))
        self.assertFalse(dd.cycle_expired(cyc, end - 1))
        self.assertTrue(dd.cycle_expired(cyc, end))
        self.assertFalse(dd.cycle_stale(cyc, row))
        self.assertTrue(dd.cycle_stale(cyc, rows[35]))
        nxt = dd.build_cycle(4, 2, rows[35], end)
        self.assertEqual(nxt["cycle_id"], 2)
        self.assertEqual(nxt["rotate_start_time"], end)
        self.assertEqual(nxt["rotate_end_time"],
                         dd.parse_dt(rows[35]["end_time"]))
        # 首通/积分领取按 cycle 归属：换期后同一 key 重新可领
        first_clear = {"%d:%d" % (cyc["map_id"], 63): 1}
        self.assertNotEqual(first_clear.get("%d:63" % cyc["map_id"]),
                            nxt["cycle_id"])
        claimed = {str(cyc["cycle_id"]): {"1": [200, 400]}}
        self.assertNotIn(str(nxt["cycle_id"]), claimed)

    def test_pass_window_fallbacks(self):
        rows = dd.pass_rows()
        first = dd.parse_dt(rows[0]["start_time"])
        # 早于首行 → 首行；晚于末行 → 末行（是否 isOpen 由客户端判）
        self.assertEqual(int(dd.pass_window(first - 86400)["id"]),
                         int(rows[0]["id"]))
        after = dd.parse_dt(rows[-1]["end_time"]) + 86400
        self.assertEqual(int(dd.pass_window(after)["id"]),
                         int(rows[-1]["id"]))
        # 5209 行已过期时 cycle 不能建成立即过期（否则每次请求都换期）
        cyc = dd.build_cycle(1, 9, rows[-1], after)
        self.assertGreater(cyc["rotate_end_time"], after)
        self.assertFalse(dd.cycle_expired(cyc, after))


class DropTest(unittest.TestCase):
    def test_candidates(self):
        guns1, comps1 = dd.drop_candidates(1)
        guns4, comps4 = dd.drop_candidates(4)
        self.assertEqual(len(guns1), 23)     # 24 行 type1，去掉重复 id 3
        self.assertEqual(comps1, [])
        self.assertEqual(guns1, guns4)
        self.assertEqual(len(comps4), 141)
        raw = dd.table(5207)
        for g in guns1:
            self.assertTrue(any(int(r["type"]) == 1
                                and int(r["equip_or_gun_id"]) == g
                                and 1 in dd._split_ints(r["drop_difficulty"])
                                for r in raw))

    def test_pick_drops(self):
        guns, comps = dd.drop_candidates(4)
        drop, detail = dd.pick_drops(1, ("s", 1, 1), owned_guns=())
        self.assertEqual(set(drop), {"gun", "equip", "component",
                                     "v_component"})
        self.assertEqual(len(drop["gun"]), 1)
        self.assertIn(int(next(iter(drop["gun"]))), guns)
        self.assertTrue(detail["first_clear"])
        same, _ = dd.pick_drops(1, ("s", 1, 1), owned_guns=())
        self.assertEqual(drop, same)
        owned, _ = dd.pick_drops(1, ("s", 1, 1), owned_guns=guns)
        self.assertEqual(owned["gun"], {})
        self.assertTrue(_["converted"])
        comp_drop, comp_detail = dd.pick_drops(
            4, ("s", 1, 1), owned_guns=guns)
        self.assertEqual(comp_drop["gun"], {})
        self.assertEqual(len(comp_drop["v_component"]), 1)
        self.assertIn(int(next(iter(comp_drop["v_component"]))), comps)
        # 组件也能重复拿（转组件经验），不会空手
        again, _ = dd.pick_drops(4, ("s", 1, 1), owned_guns=guns,
                                 owned_components=comps)
        self.assertEqual(len(again["v_component"]), 1)
        # 非首通 + 低难度 → 转资源
        repeat, rep_detail = dd.pick_drops(1, ("s", 1, 1), owned_guns=(),
                                           first_clear=False)
        self.assertEqual(repeat["gun"], {})
        self.assertTrue(rep_detail["converted"])


class Pass5209Test(unittest.TestCase):
    def test_pc_row_mapping(self):
        pc = [9, 1, 10736, "200,400", "150001,150002", "150031,150032",
              "2026-01-01 00:00:00", "2026-01-22 00:00:00", "pointsbg1",
              "1,28"]
        out = dd.pc_pass9_row(pc)
        self.assertEqual(len(out), 9)
        self.assertEqual(out, [9, 1, "200,400", "150001,150002",
                               "150031,150032", "2026-01-01 00:00:00",
                               "2026-01-22 00:00:00", "pointsbg1", 10736])
        with self.assertRaises(ValueError):
            dd.pc_pass9_row(pc[:9])

    def test_zip_entry_matches_json(self):
        with zipfile.ZipFile(ZIP_FILE) as z:
            entries = [n for n in z.namelist()
                       if n.rsplit("/", 1)[-1] == "5209.stc"]
            self.assertEqual(len(entries), 1)
            blob = z.read(entries[0])
        types, rows = _parse_pass_stc(blob)
        self.assertEqual(types, [0x05, 0x05, 0x0B, 0x0B, 0x0B, 0x0B,
                                 0x0B, 0x0B, 0x05])
        data = json.loads((ROOT / "server" / "data" / "stc" /
                           "daily_pass.json").read_text(encoding="utf-8"))
        self.assertEqual(data["nrows"], len(rows))
        self.assertEqual(data["col_types"], "iissssssi")
        self.assertEqual(data["rows"], rows)
        self.assertEqual([r[0] for r in rows[:34]], list(range(1, 35)))
        self.assertEqual(rows[-1][8], 10736)

    def test_version_synced(self):
        self.assertTrue(VERSION_FILE.is_file(), "缺 stc_version.json")
        ver = json.loads(VERSION_FILE.read_text(encoding="utf-8"))
        self.assertRegex(ver["data_version"], r"^[0-9a-f]{32}$")
        self.assertEqual(ver["source"], "tools/build_stc_5209.py")


class StateSchemaTest(unittest.TestCase):
    REQUIRED = {
        "daily_map_with_user_info", "daily_map_route_with_user_info",
        "daily_point_claimed", "daily_first_clear", "daily_cycle",
        "daily_exmission_log", "daily_event_state",
        "daily_status_with_user_info",
    }

    def test_state_keys(self):
        self.assertEqual(set(dd.STATE_KEYS), self.REQUIRED)
        d = dd.default_state()
        self.assertEqual(set(d), self.REQUIRED)
        self.assertIsInstance(d["daily_map_with_user_info"], list)
        self.assertIsInstance(d["daily_exmission_log"], list)
        for k in self.REQUIRED - {"daily_map_with_user_info",
                                  "daily_exmission_log"}:
            self.assertIsInstance(d[k], dict, k)

    def test_read_state_types(self):
        st = dd.read_state()
        self.assertEqual(set(st), self.REQUIRED)
        self.assertIsInstance(st["daily_status_with_user_info"], dict)
        self.assertIsInstance(st["daily_map_with_user_info"], list)
        # L1 里已有的官方 16 键仍在
        status = st["daily_status_with_user_info"]
        for key in ("id", "user_id", "map_id", "difficulty", "spot_id",
                    "prev_spot_id", "skill_incr_id", "fight_environment_skill",
                    "ex_ticket", "rotate_start_time", "total_spot_num",
                    "total_boss_num", "total_complete_num", "plan",
                    "mission_drop", "total_ex_num"):
            self.assertIn(key, status)

    def test_mutators_go_through_state_mutate(self):
        for fn in (dd.ensure_state, dd.reset_map, dd.set_route_check,
                   dd.save_plan, dd.apply_event_option,
                   dd.apply_battle_result, dd.simu):
            src = inspect.getsource(fn)
            self.assertIn("state.mutate(", src,
                          "%s 没有走 state.mutate" % fn.__name__)

    def test_gf_daily_gate(self):
        saved = os.environ.get("GF_DAILY")
        os.environ.pop("GF_DAILY", None)
        try:
            self.assertFalse(dd.enabled())
            shell = dd.index_shell()
            self.assertEqual(set(shell), {
                "daily_status_with_user_info", "daily_map_with_user_info",
                "daily_pt_item", "daily_perfect_prize", "daily_mail_list"})
            self.assertEqual(shell["daily_map_with_user_info"], [])
            self.assertEqual(shell["daily_pt_item"], {})
            self.assertEqual(dd.ensure_state(), shell)
            self.assertFalse(dd.apply_battle_result(True, 1, 1)["ok"])
            self.assertFalse(dd.save_plan("0,0|1")["ok"])
        finally:
            if saved is None:
                os.environ.pop("GF_DAILY", None)
            else:
                os.environ["GF_DAILY"] = saved

    def test_skill_string(self):
        entry = dd.skill_entry_for_option(101)
        self.assertEqual(entry, (101, 12020101, -1, -1, 0))
        s = dd.join_fight_environment_skill([entry, (203, 12020301, -1, -1, 0)])
        self.assertEqual(s, "101,12020101,-1,-1,0;203,12020301,-1,-1,0")
        self.assertEqual(dd.parse_fight_environment_skill(s),
                         [entry, (203, 12020301, -1, -1, 0)])
        self.assertEqual(dd.parse_fight_environment_skill("bad;"), [])


def _restore_env(key, value):
    if value is None:
        os.environ.pop(key, None)
    else:
        os.environ[key] = value


class HandlerApiTest(unittest.TestCase):
    """ITEMS 8.1/8.2/8.3 接口层：Daily/Mission 灰域端到端（临时 L1）。

    真实 l1.json / battle_state.json 全程不动：state.* 路径与
    handlers._BATTLE_STATE_PATH 都重定向到 tempdir。
    """

    def setUp(self):
        import handlers
        self.handlers = handlers
        self.tmp = Path(tempfile.mkdtemp(prefix="gf_daily_api_verify_"))
        self.l1 = self.tmp / "l1.json"
        self.l1.write_text(json.dumps(self._seed_l1()), encoding="utf-8")
        self.saved = (state.L1_FILE, state.L1_TMP, state.L1_LOG,
                      handlers._BATTLE_STATE_PATH)
        state.L1_FILE = self.l1
        state.L1_TMP = self.tmp / "l1.tmp"
        state.L1_LOG = self.tmp / "l1.log"
        handlers._BATTLE_STATE_PATH = self.tmp / "battle_state.json"
        self.saved_gate = os.environ.get("GF_DAILY")
        self.saved_now = os.environ.get("GF_CLIENT_NOW")
        os.environ["GF_DAILY"] = "1"
        os.environ.pop("GF_CLIENT_NOW", None)

    def tearDown(self):
        (state.L1_FILE, state.L1_TMP, state.L1_LOG,
         self.handlers._BATTLE_STATE_PATH) = self.saved
        _restore_env("GF_DAILY", self.saved_gate)
        _restore_env("GF_CLIENT_NOW", self.saved_now)
        shutil.rmtree(self.tmp, ignore_errors=True)

    @staticmethod
    def _seed_l1(permits=1000, points=190):
        return {
            "user_info": {"id": "1001"},
            "explore_info": {"mp": "10000", "ammo": "10000",
                             "mre": "10000", "part": "10000"},
            "item_with_user_info": [
                {"id": "1", "item_id": "10702", "number": str(permits),
                 "last_recover_time": "0"},
                {"id": "2", "item_id": "10736", "number": str(points),
                 "last_recover_time": "0"}],
            "gun_with_user_info": [
                {"id": "9000001", "gun_id": "20002", "gun_level": "104",
                 "gun_exp": "0", "team_id": "0", "location": "0",
                 "position": "0", "life": "365", "ammo": "10", "mre": "10"}],
        }

    def _reset_l1(self, **kw):
        self.l1.write_text(json.dumps(self._seed_l1(**kw)),
                           encoding="utf-8")

    def _l1(self):
        return json.loads(self.l1.read_text(encoding="utf-8"))

    def _dispatch(self, key, req):
        # handlers/gfserver 的 print 很多；测试只关心返回值
        with contextlib.redirect_stdout(io.StringIO()):
            return self.handlers.dispatch(key, "1001", req)

    @staticmethod
    def _battle_spot(spots, need_dg=None, uncompleted=False):
        for s in spots:
            if int(s["spot_type"]) not in (1, 2, 3, 6):
                continue
            if int(s["day_mission_id"]) <= 0:
                continue
            if need_dg is not None \
                    and int(s["difficulty_group"]) != int(need_dg):
                continue
            if uncompleted and int(s["spot_num"]) > 0:
                continue
            return s
        return None

    def test_disabled_shells(self):
        os.environ.pop("GF_DAILY", None)
        self.assertFalse(dd.enabled())
        r = self._dispatch("Daily/index", {})
        self.assertEqual(set(r), {
            "daily_status_with_user_info", "daily_map_with_user_info",
            "daily_pt_item", "daily_perfect_prize", "daily_mail_list"})
        self.assertEqual(r["daily_map_with_user_info"], [])
        self.assertEqual(r["daily_pt_item"], {})
        r = self._dispatch("Daily/resetMap", {"difficulty": 3})
        self.assertEqual(r["daily_status_with_user_info"], {})
        self.assertEqual(self._dispatch("test/dailyMapRouteList", {}),
                         {"map_route_list": {}})
        self.assertEqual(
            self._dispatch("test/mapRouteSetCheck",
                           {"map_id": 1, "is_check": 1}),
            {"ok": 0, "disabled": 1})
        r = self._dispatch("Daily/eventOption",
                           {"spot_id": 1, "option_id": 101})
        self.assertEqual(set(r), {
            "daily_pt_item", "daily_status_with_user_info",
            "daily_mail_list", "daily_perfect_prize"})
        self.assertEqual(r["daily_pt_item"], {})
        self.assertEqual(r["daily_mail_list"], [])
        # Mission 新入口同样降级（保持键完整、类型正确）
        r = self._dispatch("Mission/simu", {"mission_id": 1})
        self.assertEqual(set(r), {
            "mission_drop", "reward_gun", "reward_component", "reward_equip",
            "reward_prize", "reward_item"})
        self.assertEqual(r["mission_drop"], dd.empty_drop())
        self.assertEqual(r["reward_gun"], [])
        self.assertEqual(self._dispatch("Daily/startPlan", {"plan": "0,0|1"}),
                         {"ok": False, "disabled": 1})
        self.assertEqual(
            json.loads(self._dispatch("Daily/finishPlan", {})["mission_drop"]),
            {"gun": {}, "equip": {}, "component": {}, "v_component": {}})
        self.assertEqual(
            self._dispatch("Daily/getExmissionLog", {"mission_id": 1}),
            {"mission_id": 1, "log": []})

    def test_enabled_endpoints(self):
        self._reset_l1(points=0)
        r = self._dispatch("Daily/index", {})
        self.assertEqual(set(r), {
            "daily_status_with_user_info", "daily_map_with_user_info",
            "daily_pt_item", "daily_perfect_prize", "daily_mail_list"})
        status = r["daily_status_with_user_info"]
        for key in ("id", "user_id", "map_id", "difficulty", "spot_id",
                    "prev_spot_id", "skill_incr_id",
                    "fight_environment_skill", "ex_ticket",
                    "rotate_start_time", "total_spot_num",
                    "total_boss_num", "total_complete_num", "plan",
                    "mission_drop", "total_ex_num"):
            self.assertIn(key, status)
        self.assertGreaterEqual(status["map_id"], 1)
        self.assertIn(status["difficulty"], (1, 2, 3, 4))
        self.assertEqual(status["ex_ticket"], 3)
        # daily_pt_item 恰好一个键（客户端只取第一个 key）
        self.assertEqual(list(r["daily_pt_item"]), ["10736"])
        self.assertEqual(r["daily_pt_item"]["10736"], 0)
        self.assertTrue(r["daily_map_with_user_info"])
        for row in r["daily_map_with_user_info"]:
            for key in ("spot_id", "spot_num", "spot_type", "mission",
                        "event", "event_options"):
                self.assertIn(key, row)
            if int(row["spot_type"]) in (1, 2, 3, 6):
                a, b = row["mission"].split(",")
                self.assertTrue(a.startswith("1:") and b.startswith("2:"))
        self.assertEqual(r["daily_perfect_prize"], 0)
        self.assertEqual(r["daily_mail_list"], [])
        # 重登不换图（确定性）
        r2 = self._dispatch("Daily/index", {})
        self.assertEqual(json.dumps(r2, sort_keys=True),
                         json.dumps(r, sort_keys=True))
        # resetMap 换难度：label2 + 装甲突击点
        r4 = self._dispatch("Daily/resetMap", {"difficulty": 4})
        st4 = r4["daily_status_with_user_info"]
        self.assertEqual(st4["difficulty"], 4)
        self.assertEqual(dd.layout_label(st4["map_id"]), 2)
        self.assertTrue(any(int(x["spot_type"]) == 7
                            for x in r4["daily_map_with_user_info"]))
        self.assertEqual(st4["plan"], "")
        self.assertEqual(st4["completed_spots"], [])
        json.dumps(r4, ensure_ascii=False)     # gfserver 会 json.dumps
        # 路线列表：150 图，route/route2 都非空
        rl = self._dispatch("test/dailyMapRouteList", {})
        json.dumps(rl, ensure_ascii=False)
        self.assertEqual(set(rl), {"map_route_list"})
        self.assertEqual(len(rl["map_route_list"]), 150)
        ent = rl["map_route_list"]["1"]
        self.assertEqual(set(ent), {"map_id", "is_check", "route",
                                    "route2"})
        self.assertTrue(ent["route"] and ent["route2"])
        # 保存检查状态
        ack = self._dispatch("test/mapRouteSetCheck",
                             {"map_id": 1, "is_check": 1})
        json.dumps(ack, ensure_ascii=False)
        self.assertTrue(ack["ok"])
        self.assertEqual(ack["is_check"], 1)
        self.assertEqual(self._dispatch(
            "test/dailyMapRouteList", {})["map_route_list"]["1"]
            ["is_check"], 1)
        # 事件选项：4 键响应 + 技能串 + 标记事件点
        ev = next(x for x in r4["daily_map_with_user_info"]
                  if int(x["spot_type"]) == 4 and x["event_options"])
        opt = dd._split_ints(ev["event_options"])[0]
        re_ = self._dispatch("Daily/eventOption",
                             {"spot_id": ev["spot_id"],
                              "option_id": opt})
        json.dumps(re_, ensure_ascii=False)
        self.assertEqual(set(re_), {
            "daily_pt_item", "daily_status_with_user_info",
            "daily_mail_list", "daily_perfect_prize"})
        stE = re_["daily_status_with_user_info"]
        self.assertTrue(stE["fight_environment_skill"].startswith(
            "%d," % opt))
        self.assertIn(int(ev["spot_id"]), stE["completed_spots"])
        # 临时 L1 落盘了全部状态键，且 changes.log 有写入口标记
        saved_l1 = self._l1()
        for key in dd.STATE_KEYS:
            self.assertIn(key, saved_l1)
        log = (self.tmp / "l1.log").read_text(encoding="utf-8")
        self.assertIn("daily: ensure state", log)
        self.assertIn("daily: route check map=1", log)
        self.assertIn("daily: eventOption", log)

    def test_start_mission_and_battle_finish(self):
        r = self._dispatch("Daily/index", {})
        spot = self._battle_spot(r["daily_map_with_user_info"], need_dg=1)
        self.assertIsNotNone(spot)
        cost = dd.ticket_cost(spot)
        req = {"mission_id": spot["day_mission_id"], "spots": [],
               "daily_param": {"spot_id": spot["spot_id"],
                               "ticket_type": 1}}
        sr = self._dispatch("Mission/startMission", req)
        json.dumps(sr, ensure_ascii=False)      # gfserver 会 json.dumps
        info = sr["daily_info"]
        self.assertEqual(info["ticket_info"]["item_list"],
                         {"10702": str(-cost)})
        self.assertEqual(info["ticket_info"]["rs"],
                         {"mp": 0, "ammo": 0, "mre": 0, "part": 0})
        self.assertEqual(info["fight_environment_skill_info"], [])
        self.assertEqual(sr["daily_pt_item"], {"10736": 190})
        self.assertEqual(dd.item_count(self._l1(), 10702), 1000 - cost)
        # 同一场重放：不重复扣，且响应 ticket_info 必须是**零增量**。
        # round1 实机 group6b（requests.log:201787）实证：重放仍回显
        # {"10702": "-9"} → 客户端 SetDailyExploreRes 是「加上增量」
        # （DAILY_CONTRACT §3.2 verified），首次响应已本地扣过一次，
        # 重放再回显会让客户端二次扣减（L1 只扣一次，两边漂移）。
        sr2 = self._dispatch("Mission/startMission", req)
        self.assertEqual(sr2["daily_info"]["ticket_info"],
                         {"item_list": {},
                          "rs": {"mp": 0, "ammo": 0, "mre": 0, "part": 0}})
        self.assertEqual(dd.item_count(self._l1(), 10702), 1000 - cost)
        # 胜利：点数 + 首通人形 + 首轮 200 档奖励
        br = self._dispatch("Mission/battleFinish",
                            {"spot_id": 0, "if_enemy_die": True,
                             "guns": []})
        json.dumps(br, ensure_ascii=False)
        d = self._l1()
        self.assertTrue(br["mission_drop"]["gun"], br)
        self.assertEqual(dd.item_count(d, 10736),
                         190 + int(spot["daily_pt"]))
        gifts = {str(g.get("item_id")): g.get("number")
                 for g in d.get("gift_with_user_info") or []}
        self.assertEqual(int(gifts.get("200001") or 0), 300)
        fresh = {int(s["spot_id"]): s
                 for s in d["daily_map_with_user_info"]}[spot["spot_id"]]
        self.assertGreater(int(fresh["spot_num"]), 0)
        self.assertIn(int(spot["spot_id"]),
                      d["daily_status_with_user_info"]["completed_spots"])
        guns_n = len(d["gun_with_user_info"])
        self._dispatch("Mission/battleFinish",
                       {"spot_id": 0, "if_enemy_die": True, "guns": []})
        d2 = self._l1()
        self.assertEqual(dd.item_count(d2, 10736),
                         190 + int(spot["daily_pt"]))
        self.assertEqual(len(d2["gun_with_user_info"]), guns_n)
        # 四资源付费
        unit = dd.resource_cost(1)
        spot2 = self._battle_spot(d2["daily_map_with_user_info"],
                                  uncompleted=True)
        before = dd.wallet(self._l1())
        sr3 = self._dispatch("Mission/startMission",
                             {"mission_id": spot2["day_mission_id"],
                              "spots": [],
                              "daily_param": {"spot_id": spot2["spot_id"],
                                              "ticket_type": 2}})
        self.assertEqual(sr3["daily_info"]["ticket_info"]["item_list"], {})
        self.assertEqual(sr3["daily_info"]["ticket_info"]["rs"],
                         {k: -unit[k] for k in unit})
        after = dd.wallet(self._l1())
        for k in unit:
            self.assertEqual(after[k], before[k] - unit[k])
        # 失败：不加点、不推进
        spot3 = self._battle_spot(
            self._l1()["daily_map_with_user_info"], uncompleted=True)
        self._dispatch("Mission/startMission",
                       {"mission_id": spot3["day_mission_id"],
                        "spots": [],
                        "daily_param": {"spot_id": spot3["spot_id"],
                                        "ticket_type": 1}})
        pts = dd.item_count(self._l1(), 10736)
        fail = self._dispatch("Mission/battleFinish",
                              {"spot_id": 0, "if_enemy_die": False,
                               "guns": []})
        self.assertNotIn("mission_drop", fail)
        self.assertEqual(dd.item_count(self._l1(), 10736), pts)
        fresh3 = {int(s["spot_id"]): s for s in
                  self._l1()["daily_map_with_user_info"]}[spot3["spot_id"]]
        self.assertEqual(int(fresh3["spot_num"]), 0)
        # mission 不属于该 spot/state：拒绝且不扣费
        permits = dd.item_count(self._l1(), 10702)
        bad = self._dispatch("Mission/startMission",
                             {"mission_id": 999999,
                              "spots": [],
                              "daily_param": {"spot_id": spot3["spot_id"],
                                              "ticket_type": 1}})
        self.assertIs(bad.get("result"), False)
        self.assertEqual(dd.item_count(self._l1(), 10702), permits)

    def test_plan_mode(self):
        self._dispatch("Daily/index", {})

        # 计划模拟按 5212/5016 推荐等级判胜负；测试账号拉到 200 级，
        # 保证"服务端模拟跳过逐场"分支可确定地走完。
        def boost(l1):
            for g in l1.get("gun_with_user_info") or []:
                g["gun_level"] = "200"
        state.mutate(boost, "test: gun level 200")

        st = dd.read_state()
        cyc = st["daily_cycle"]
        alt = dd.build_alt_route(cyc["map_id"],
                                 dd.official_route(cyc["map_id"]))
        by_id = {int(s["spot_id"]): s
                 for s in st["daily_map_with_user_info"]}
        # 起点（sub_type=1）生成即 spot_num=1，不能当目标点
        targets = [x for x in alt
                   if int(by_id[x]["sub_type"] or 0) != 1]
        ids1 = targets[:2]
        want = sum(dd.ticket_cost(by_id[sid]) for sid in ids1)
        before = dd.item_count(self._l1(), 10702)
        pr = self._dispatch("Daily/startPlan",
                            {"plan": "0,1|" + ",".join(map(str, ids1))})
        self.assertTrue(pr["ok"], pr)
        self.assertFalse(pr["replay"])
        self.assertEqual(pr["ticket_info"]["item_list"],
                         {"10702": str(-want)})
        self.assertEqual(dd.item_count(self._l1(), 10702), before - want)
        # 重放不重复扣
        pr2 = self._dispatch("Daily/startPlan",
                             {"plan": "0,1|" + ",".join(map(str, ids1))})
        self.assertTrue(pr2["replay"])
        self.assertEqual(dd.item_count(self._l1(), 10702), before - want)
        # 服务端模拟（客户端跳过逐场）
        fr = self._dispatch("Daily/finishPlan", {})
        json.dumps(fr, ensure_ascii=False)
        self.assertEqual(sorted(fr["settled_spots"]), sorted(ids1))
        # finishPlan 的 mission_drop 必须是 JSON 字符串（0x27EE31C 的
        # ToString→ToObject 链），这里解析后断言内容
        self.assertTrue(json.loads(fr["mission_drop"])["gun"], fr)
        self.assertGreater(fr["pt_added"], 0)
        pts = dd.item_count(self._l1(), 10736)
        fr2 = self._dispatch("Daily/finishPlan", {})
        self.assertEqual(fr2["mission_drop"], fr["mission_drop"])
        self.assertEqual(dd.item_count(self._l1(), 10736), pts)
        # 逐场已结算的 spot 不再模拟，只汇总
        ids2 = targets[2:5]
        pr3 = self._dispatch("Daily/startPlan",
                             {"plan": "0,1|" + ",".join(map(str, ids2))})
        self.assertTrue(pr3["ok"], pr3)
        spot = by_id[ids2[0]]
        self._dispatch("Mission/startMission",
                       {"mission_id": spot["day_mission_id"], "spots": [],
                        "daily_param": {"spot_id": spot["spot_id"],
                                        "ticket_type": 1}})
        self._dispatch("Mission/battleFinish",
                       {"spot_id": 0, "if_enemy_die": True, "guns": []})
        fr3 = self._dispatch("Daily/finishPlan", {})
        self.assertNotIn(ids2[0], fr3["settled_spots"])
        self.assertEqual(sorted(fr3["settled_spots"]), sorted(ids2[1:]))
        self.assertTrue(json.loads(fr3["mission_drop"])["gun"])
        # 资源不足：整单拒绝、不部分扣
        def zero(l1):
            for it in l1["item_with_user_info"]:
                if str(it.get("item_id")) == "10702":
                    it["number"] = "0"
        state.mutate(zero, "test: permits=0")
        ids3 = targets[5:8]
        pr4 = self._dispatch("Daily/startPlan",
                             {"plan": "0,1|" + ",".join(map(str, ids3))})
        self.assertFalse(pr4.get("ok"), pr4)
        self.assertIn("许可证", pr4.get("reason") or "")
        self.assertEqual(dd.item_count(self._l1(), 10702), 0)
        # 同一 plan 改四资源付费：不混扣、整单扣
        pr5 = self._dispatch("Daily/startPlan",
                             {"plan": "0,0|" + ",".join(map(str, ids3))})
        self.assertTrue(pr5["ok"], pr5)
        self.assertEqual(pr5["ticket_info"]["item_list"], {})
        self.assertTrue(all(v < 0 for v in
                            pr5["ticket_info"]["rs"].values()))
        self.assertEqual(dd.item_count(self._l1(), 10702), 0)

    def test_armored_assault_and_simu(self):
        self._dispatch("Daily/index", {})
        r4 = self._dispatch("Daily/resetMap", {"difficulty": 4})
        sp = next(s for s in r4["daily_map_with_user_info"]
                  if int(s["spot_type"]) == 7)
        sr = self._dispatch("Mission/startMission",
                            {"mission_id": sp["ex_mission_id"], "spots": [],
                             "vehicle_spots": [],
                             "daily_param": {"spot_id": sp["spot_id"],
                                             "ticket_type": 2}})
        # 装甲突击不扣许可证/四资源（只消耗 ex_ticket）
        self.assertEqual(sr["daily_info"]["ticket_info"]["item_list"], {})
        self.assertEqual(sr["daily_info"]["ticket_info"]["rs"],
                         {"mp": 0, "ammo": 0, "mre": 0, "part": 0})
        self.assertEqual(dd.wallet(self._l1())["mp"], 10000)
        br = self._dispatch("Mission/battleFinish",
                            {"spot_id": 0, "if_enemy_die": True,
                             "guns": []})
        self.assertTrue(br["mission_drop"]["v_component"], br)
        d = self._l1()
        self.assertTrue(d.get("vehicle_component_with_user_info"))
        self.assertEqual(int(d["daily_status_with_user_info"]
                             ["total_ex_num"]), 1)
        log = self._dispatch("Daily/getExmissionLog",
                             {"mission_id": sp["ex_mission_id"]})
        self.assertEqual(log["log"][0]["mission_id"], sp["ex_mission_id"])
        ex = int(d["daily_status_with_user_info"]["ex_ticket"])
        sm = self._dispatch("Mission/simu",
                            {"mission_id": sp["ex_mission_id"]})
        json.dumps(sm, ensure_ascii=False)
        self.assertTrue(sm["reward_component"], sm)
        self.assertEqual(int(self._l1()["daily_status_with_user_info"]
                             ["ex_ticket"]), ex - 1)
        # 2 秒内重放：不扣票、不发奖
        sm2 = self._dispatch("Mission/simu",
                             {"mission_id": sp["ex_mission_id"]})
        self.assertTrue(sm2.get("replay"))
        self.assertEqual(sm2["reward_component"], [])
        self.assertEqual(int(self._l1()["daily_status_with_user_info"]
                             ["ex_ticket"]), ex - 1)
        # 装甲突击限 1 辆载具：2 辆直接拒绝
        bad = self._dispatch("Mission/startMission",
                             {"mission_id": sp["ex_mission_id"], "spots": [],
                              "vehicle_spots": [
                                  {"spot_id": 1, "vehicle_with_user_id": 1},
                                  {"spot_id": 2, "vehicle_with_user_id": 2}],
                              "daily_param": {"spot_id": sp["spot_id"],
                                              "ticket_type": 1}})
        self.assertIs(bad.get("result"), False)

    def test_progress_reward_after_six_bosses(self):
        """daily_progress="6:8317"：本周期累计 6 个 boss 后发 5079 奖包。"""
        r = self._dispatch("Daily/index", {})
        boss = next(s for s in r["daily_map_with_user_info"]
                    if int(s["sub_type"]) == 2)
        self.assertGreater(int(boss["difficulty_group"]), 0)
        for i in range(6):
            if i:
                self._dispatch("Daily/resetMap", {"difficulty": 1})
            sr = self._dispatch("Mission/startMission",
                                {"mission_id": boss["day_mission_id"],
                                 "spots": [],
                                 "daily_param": {
                                     "spot_id": boss["spot_id"],
                                     "ticket_type": 1}})
            self.assertTrue(sr.get("daily_info"), sr)
            self._dispatch("Mission/battleFinish",
                           {"spot_id": 0, "if_enemy_die": True,
                            "guns": []})
        d = self._l1()
        cyc_key = str(d["daily_cycle"]["cycle_id"])
        self.assertIn("progress", d["daily_point_claimed"][cyc_key])
        self.assertEqual(
            int(d["daily_status_with_user_info"].get("progress_prize") or 0),
            8317)
        # 8317 = mp/ammo/mre/part 各 3200
        self.assertGreaterEqual(int(d["explore_info"]["mp"]), 10000 + 3200)

    def test_three_week_reset_client_now(self):
        rows = dd.pass_rows()
        row = rows[40]
        os.environ["GF_CLIENT_NOW"] = row["start_time"]
        r = self._dispatch("Daily/index", {})
        cyc = dd.read_state()["daily_cycle"]
        self.assertEqual(int(cyc["cycle_id"]), 1)
        self.assertEqual(int(cyc["rotate_end_time"]),
                         dd.parse_dt(row["end_time"]))
        # 标记一个事件点，确认换期会清零进度
        ev = next(x for x in r["daily_map_with_user_info"]
                  if int(x["spot_type"]) == 4 and x["event_options"])
        opt = dd._split_ints(ev["event_options"])[0]
        self._dispatch("Daily/eventOption",
                       {"spot_id": ev["spot_id"], "option_id": opt})
        self.assertIn(ev["spot_id"],
                      self._l1()["daily_status_with_user_info"]
                      ["completed_spots"])
        # 到 end_time → 换期：cycle+1、进度清零、ex_ticket 复位、积分归零
        os.environ["GF_CLIENT_NOW"] = row["end_time"]
        r2 = self._dispatch("Daily/index", {})
        cyc2 = dd.read_state()["daily_cycle"]
        st2 = r2["daily_status_with_user_info"]
        self.assertEqual(int(cyc2["cycle_id"]), 2)
        self.assertNotEqual(int(cyc2["map_id"]), int(cyc["map_id"]))
        self.assertEqual(int(cyc2["rotate_start_time"]),
                         dd.parse_dt(row["end_time"]))
        self.assertEqual(int(cyc2["rotate_end_time"]),
                         dd.parse_dt(rows[41]["end_time"]))
        self.assertEqual(st2["completed_spots"], [])
        self.assertEqual(int(st2["total_complete_num"]), 0)
        self.assertEqual(int(st2["ex_ticket"]), 3)
        self.assertEqual(dd.item_count(self._l1(), 10736), 0)
        self.assertEqual(r2["daily_pt_item"], {"10736": 0})


if __name__ == "__main__":
    unittest.main(verbosity=2)
