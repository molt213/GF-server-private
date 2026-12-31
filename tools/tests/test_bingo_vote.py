"""离线回归。python -B tools/tests/test_bingo_vote.py <含 stc 和 stc_package.zip 的资源目录>"""
import ast
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
import zipfile

INFO, TASKS = "Bingo/user_bingo_info", "Bingo/tasklists"
DRAW, PICK = "Bingo/random_num", "Bingo/choose_num"
RESULT, VOTE = "Event/bikiniVoteResult", "Event/bikiniVote"
ROUTES = {INFO, TASKS, PICK, DRAW, RESULT, VOTE}
NOW = 1798329600
DAY = 86400
GOOD = {"type": 1, "target": 17, "num": 2}


def account(cards=0, points=0):
    d = {"user_info": {"id": "101"}, "user_record": {}, "progress_sentinel": [17]}
    for item, amount in ((11, cards), (12, points), (9039, 7), (9040, 5)):
        state.add_item(d, item, amount)
    return d


def call(route, **body):
    return handlers.dispatch(route, 101, body)


def opened(bingo="on", vote="permanent", now=NOW):
    ec.save_state({"bingo": bingo, "campaigns": {"c_-52": vote}}, now=now)


def balance(i):
    return common._item_num(state.load(), i)


def player_board():
    book = state.load()["_gf_bingo"]
    return book["periods"][book["active"]]


def snapshot():
    return {p.name: (p.stat().st_mtime_ns, p.read_bytes())
            for p in state.L1_FILE.parent.glob("*") if p.is_file()}


class BingoVote(unittest.TestCase):
    def setUp(self):
        state.save(account())
        clock = patch.object(state, "now", return_value=NOW)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        opened()

    def reject(self, route, **body):
        before = snapshot()
        with patch.object(state, "save", wraps=state.save) as save:
            out = call(route, **body)
            self.assertTrue(out["__raw_text__"].startswith("error:202|"), out)
            save.assert_not_called()
        self.assertEqual(snapshot(), before)

    def test_routes(self):
        names = []
        for file in (root / "handlers_impl").glob("*.py"):
            tree = ast.parse(file.read_text("utf8"))
            for fn in (x for x in ast.walk(tree) if isinstance(x, ast.FunctionDef)):
                for deco in fn.decorator_list:
                    if isinstance(deco, ast.Call) and getattr(deco.func, "id", "") == "handler":
                        names.append(ast.literal_eval(deco.args[0]))
        self.assertEqual(set(names), set(handlers.HANDLERS))
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual({k for k, v in handlers.HANDLERS.items() if v.__module__ == bv.__name__}, ROUTES)
        print("registered=%d unique=%d bingo_vote=%d" % (len(names), len(set(names)), len(ROUTES)))

    def test_actual_switch_window_expiry_and_reopen(self):
        state.save(account(2, 100))
        info = call(INFO)
        self.assertEqual(set(info), {"grid", "user_grid", "pay_task_refresh_count", "lines_index"})
        self.assertEqual(set(info["grid"]), set(map(str, range(1, 37))))
        self.assertEqual(info["user_grid"], [False] * 36)
        self.assertEqual((info["lines_index"], info["pay_task_refresh_count"]), ([], 0))
        call(PICK, number=info["grid"][5])
        current = call(INFO)
        self.assertEqual([i for i, x in enumerate(current["user_grid"]) if x], [5])
        self.assertTrue(all(type(x) is bool for x in current["user_grid"]))
        record = state.load()
        for mode in ("off", "default", "on"):
            opened(mode, "closed")
            self.clock.return_value = NOW + (30 * DAY + 1 if mode == "on" else 0)
            for route, request in ((INFO, {}), (DRAW, {}), (TASKS, {}), (PICK, {"number": "1"}),
                                   (VOTE, GOOD), (RESULT, {})):
                self.reject(route, **request)
            sample = state.load()
            common._quest_tick(sample, "eat", n=50)
            self.assertEqual(sample["_gf_bingo"], record["_gf_bingo"])
            self.assertEqual(bv.bingo_pending(sample), 0)
        self.clock.return_value = NOW + 30 * DAY
        self.assertEqual(call(INFO), current)
        self.clock.return_value = NOW - DAY - 1
        self.reject(DRAW)
        self.clock.return_value = NOW - DAY
        self.assertEqual(call(INFO), current)
        self.assertEqual(state.load(), record)
        opened("default", "default")
        self.assertEqual(bv._windows()[1], (1689822000, 1690426800))
        self.clock.return_value = bv._cn_epoch("2025-11-29 00:00:00")
        self.assertEqual(call(INFO), current)
        self.clock.return_value = bv._cn_epoch("2025-12-19 23:59:59") + 1
        self.reject(DRAW)

    def test_separate_periods_and_balances(self):
        state.save(account(5, 200))
        call(PICK, number="2")
        original = state.load()
        stage = common.stc("bingo_info")[0]
        updated = dict(stage, event_stage="2", starttime="2026-12-01 00:00:00",
                       endtime="2027-01-01 00:00:00")
        opened("default")
        with patch.object(bv, "stc", return_value=[updated]):
            self.assertFalse(any(call(INFO)["user_grid"]))
            self.assertEqual((balance(11), balance(12)), (0, 0))
            self.reject(DRAW)
            state.mutate(lambda d: state.add_item(d, 11, 1))
        opened()
        self.assertEqual(sum(call(INFO)["user_grid"]), 1)
        self.assertEqual((balance(11), balance(12)), (5, 100))
        self.assertEqual(player_board(), next(iter(original["_gf_bingo"]["periods"].values())))
        self.assertEqual(len(state.load()["_gf_bingo"]["periods"]), 2)

    def test_47_task_fields_and_daily_claim(self):
        rows = common.stc("bingo_task_info")
        self.assertEqual([int(r["task_id"]) for r in rows], list(range(1, 48)))
        for row in rows:
            view = bv._task_view(row, {"count": 0, "paid": False})
            self.assertEqual(set(view), set(row) - {"is_mutex"} | {"user_size", "status"})
            for key in view:
                if key in ("type", "task_name", "title", "content"):
                    self.assertEqual(view[key], row[key])
                else:
                    self.assertIs(type(view[key]), int)
                    self.assertEqual(view[key], int(row.get(key, 0)))
        tasks = call(TASKS)
        self.assertEqual(Counter(t["type"] for t in tasks), dict(general=3, difficulty=3, recharge=3))
        self.assertEqual(call(TASKS), tasks)
        reverse = {v: k for k, v in bv._ACTIONS.items()}
        task = next(t for t in tasks if t["task_name"] in reverse)
        key = reverse[task["task_name"]]
        self.reject(TASKS, task_id=task["task_id"], user_size=99)
        state.mutate(lambda d: common._quest_tick(d, key, n=task["size"]))
        self.assertEqual(bv.bingo_pending(state.load()), 1)
        self.assertEqual(balance(11), 0)
        before = state.load()
        opened("off")
        self.reject(TASKS)
        self.assertEqual(state.load(), before)
        opened()
        with ThreadPoolExecutor(6) as pool:
            results = list(pool.map(lambda _: call(TASKS), range(12)))
        self.assertTrue(all(x == results[0] for x in results))
        claimed = next(t for t in results[0] if t["task_id"] == task["task_id"])
        self.assertEqual((claimed["status"], claimed["user_size"]), (1, task["size"]))
        self.assertEqual((balance(11), bv.bingo_pending(state.load())), (1, 0))
        self.clock.return_value += DAY
        self.assertFalse(any(t["user_size"] or t["status"] for t in call(TASKS)))
        self.clock.return_value -= DAY
        self.assertEqual(call(TASKS), results[0])
        self.assertEqual(balance(11), 1)
        print("task schema=47 live=%d daily=3+3+3 concurrent claims=12 credits=1" % len(bv._LIVE_TASKS))

    def test_supported_task_progress(self):
        keys = {v: k for k, v in bv._ACTIONS.items()}
        missions = {"mission_common_win": 1, "mission_emergent_win": 11, "mission_night_win": 151}
        eligible = [r for r in common.stc("bingo_task_info") if r["task_name"] in bv._LIVE_TASKS]
        self.assertEqual(len(eligible), 22)
        for row in eligible:
            state.save(account())
            task_id, name, size = int(row["task_id"]), row["task_name"], int(row["size"])

            def prioritize(rows):
                rows.sort(key=lambda r: int(r["task_id"]) != task_id)

            with self.subTest(task=name), patch.object(bv.random, "shuffle", side_effect=prioritize):
                if name in missions:
                    with patch.dict(handlers._BATTLE, mission_id=500001):
                        state.mutate(lambda d: common._quest_tick(d, "mission"))
                    self.assertFalse(any(t["user_size"] for t in call(TASKS)))
                    with patch.dict(handlers._BATTLE, mission_id=missions[name]):
                        state.mutate(lambda d: common._quest_tick(d, "mission", n=size))
                else:
                    state.mutate(lambda d: common._quest_tick(d, keys[name], n=size + 1))
                rows = call(TASKS)
                rec = next(t for t in rows if t["task_id"] == task_id)
                self.assertEqual((rec["user_size"], rec["status"], balance(11)), (size, 1, 1))
                self.assertEqual(sum(t["status"] for t in rows), 1)
                self.assertEqual(rows, call(TASKS))
                self.assertEqual(balance(11), 1)
        print("22 task paths via quest tick; STC 5016 normal/emergency/night and unrelated campaign")

    def test_dorm_first_action_and_todo(self):
        d = account()
        d["gun_with_user_info"] = [{"id": "1", "can_click": "6"}, {"id": "2", "can_click": "4"}]
        state.save(d)
        route = "Dorm/receive_favor"
        with patch.object(bv.random, "shuffle", side_effect=lambda rows: rows.sort(key=lambda r: r["task_id"] != "15")):
            self.assertEqual(call(route, gun_with_user_id=1), {"status": 1})
        self.assertEqual(call(route, gun_with_user_id=1), {"status": 0})
        rec = next(x for x in call(TASKS) if x["task_id"] == 15)
        self.assertEqual((rec["user_size"], balance(11)), (6, 0))
        self.assertEqual(call(route, gun_with_user_id=2), {"status": 1})
        self.assertEqual(call("Index/listTodo")["bingo"], {"task_num": 1})
        rec = next(x for x in call(TASKS) if x["task_id"] == 15)
        self.assertEqual((rec["user_size"], rec["status"], balance(11)), (10, 1, 1))
        self.assertEqual(call("Index/listTodo")["bingo"], {"task_num": 0})
        print("Dorm/receive_favor 6+0+4 -> Index/listTodo 1 -> tasklists 1 card -> pending 0")

    def test_draw_duplicate_and_choose(self):
        state.save(account(2, 90))
        self.reject(PICK, number="4")
        before = call(INFO)
        with patch.object(bv.random, "choice", return_value="4"):
            self.assertEqual(call(DRAW), {"new_number": "4", "lines_index": []})
            self.assertEqual((balance(11), balance(12)), (1, 90))
            self.assertEqual(call(DRAW), {"new_number": "4", "lines_index": []})
        self.assertEqual((balance(11), balance(12)), (0, 100))
        self.reject(DRAW)
        self.reject(DRAW, number="2")
        for bad in ("0", "37", "01", "-1", 1, None, True, [], "4"):
            self.reject(PICK, number=bad)
        self.reject(PICK, num="6")
        self.assertEqual(call(PICK, number="6"), {"new_number": "6", "lines_index": []})
        self.assertEqual(balance(12), 0)
        info = call(INFO)
        self.assertEqual(info["grid"], before["grid"])
        self.assertEqual({n for n, lit in zip(info["grid"], info["user_grid"]) if lit}, {"4", "6"})

    def test_random_line_repeat_preserves_receipts(self):
        state.save(account(2, 500))
        grid = call(INFO)["grid"]
        for pos in (0, 7, 14, 21, 28):
            self.assertEqual(call(PICK, number=grid[pos])["lines_index"], [])
        with patch.object(bv.random, "choice", return_value=grid[35]):
            self.assertEqual(call(DRAW), {"new_number": grid[35], "lines_index": [7]})
            self.assertCountEqual(player_board()["paid"], [30108, 30201])
            expected = state.load()
            state.add_item(expected, 11, -1)
            state.add_item(expected, 12, 10)
            self.assertEqual(call(DRAW), {"new_number": grid[35], "lines_index": [7]})
            self.assertEqual(state.load(), expected)
        self.assertEqual((balance(11), balance(12)), (0, 10))

    def test_lines_tiers_and_atomic_rollback(self):
        state.save(account(1, 3700))
        grid = call(INFO)["grid"]
        for i, number in enumerate(grid):
            if i == 5:
                grant = bv._prize_for_grant
                with patch.object(bv, "_prize_for_grant", side_effect=lambda p: None if p == 30201 else grant(p)):
                    self.reject(PICK, number=number)
                self.assertEqual(player_board()["paid"], [])
                self.assertEqual(balance(12), 3200)
            result = call(PICK, number=number)
            self.assertEqual(result["new_number"], number)
            lines = result["lines_index"]
            if i == 5:
                self.assertEqual(lines, [13])
            if i == 29:
                self.assertEqual(lines, [9, 10, 11, 12, 13])
            if i == 30:
                self.assertEqual(lines, [0, 1, 9, 10, 11, 12, 13])
            expected = {30101 + x for x in lines}
            expected.update(30201 + j for j, k in enumerate([1, 4, 8, 14]) if len(lines) >= k)
            self.assertCountEqual(player_board()["paid"], expected)
        self.assertEqual(lines, list(range(14)))
        self.assertEqual((balance(12), balance(11)), (100, 1))
        d = state.load()
        self.assertEqual({k: int(v) for k, v in d["user_info"].items() if k != "id"},
                         dict(mp=5000, ammo=5000, mre=5000, part=4000, coin1=800,
                              coin2=500, coin3=300, gem=100, core=10))
        self.assertEqual(d["gift_with_user_info"], [{"item_id": "214", "number": "1"}])
        self.assertEqual({i: balance(i) for i in (1, 2, 3, 4, 8, 9, 41, 45, 103, 506, 6009)},
                         {1: 15, 2: 10, 3: 10, 4: 10, 8: 2, 9: 20, 41: 70,
                          45: 300, 103: 1, 506: 100, 6009: 1})
        self.reject(DRAW)
        self.reject(PICK, number=grid[-1])
        self.assertEqual(call(INFO)["lines_index"], lines)
        self.assertEqual(state.load(), d)
        print("full board lines=%s rewards=%s" % (lines, sorted(player_board()["paid"])))

    def test_vote_maps_rejections_and_limits(self):
        empty = {"target_%d" % i: 0 for i in range(1, 18)}
        zero = {"bikini_vote_type1_total": empty, "bikini_vote_type2_total": empty,
                "bikini_vote_with_user": {"type1": empty, "type2": empty}}
        self.assertEqual(bv._windows()[1], (0, 2147483646))
        before = snapshot()
        self.assertEqual(call(RESULT), zero)
        self.assertEqual(snapshot(), before)
        self.assertEqual(call(VOTE, **GOOD), {})
        self.assertEqual(call(VOTE, **GOOD), {})
        self.assertEqual(call(VOTE, type=2, target=1, num=5), {})
        self.assertEqual((balance(9039), balance(9040)), (3, 0))
        want1, want2 = dict(empty, target_17=4), dict(empty, target_1=5)
        expected = {"bikini_vote_type1_total": want1, "bikini_vote_type2_total": want2,
                    "bikini_vote_with_user": {"type1": want1, "type2": want2}}
        self.assertEqual(call(RESULT), expected)
        for key, bad in (("type", [0, 3, True, 1.0, "1"]), ("target", [0, -1, 18, 336, "1", 1.5, False]),
                         ("num", [0, -1, True, 1.5, "1", 4, 2**31])):
            for value in bad:
                self.reject(VOTE, **dict(GOOD, **{key: value}))
        self.reject(VOTE, type=2, target=1, num=1)
        self.reject(VOTE, **GOOD, extra=1)
        self.reject(VOTE, type=1, target=1)
        opened("on", "closed")
        self.assertEqual(bv._windows()[1], (ec.EXPIRED_TS_START, ec.EXPIRED_TS_END))
        self.reject(VOTE, **GOOD)
        self.reject(RESULT)
        opened("off", "limited")
        self.assertEqual(call(RESULT), expected)
        self.reject(INFO)
        self.assertEqual(bv._windows()[1], (NOW - DAY, NOW + 30 * DAY))
        self.clock.return_value = NOW + 30 * DAY
        self.reject(VOTE, **GOOD)
        self.clock.return_value -= 1
        self.assertEqual(call(VOTE, **GOOD), {})
        self.assertEqual(balance(9039), 1)
        state.mutate(lambda d: d["_gf_bikini_vote"]["type1"].update({"17": 2147483647}))
        self.reject(VOTE, type=1, target=17, num=1)
        print("vote maps=4 targets=17 type1[17]=4 type2[1]=5, limited end exclusive")

    def test_inflight_and_overdraw(self):
        state.save(account(2, 100))
        call(INFO)
        for route, body in ((DRAW, {}), (VOTE, GOOD), (PICK, {"number": "36"})):
            entered, release = threading.Event(), threading.Event()
            mutate = state.mutate

            def paused(fn, note):
                entered.set()
                self.assertTrue(release.wait(10))
                return mutate(fn, note)

            with ThreadPoolExecutor(9) as pool, patch.object(state, "mutate", side_effect=paused):
                with patch.object(bv.random, "choice", return_value="17"):
                    first = pool.submit(call, route, **body)
                    self.assertTrue(entered.wait(10))
                    try:
                        others = [pool.submit(call, route, **body) for _ in range(8)]
                        if route != PICK:
                            self.assertTrue(all("__raw_text__" in f.result(5) for f in others))
                    finally:
                        release.set()
                    self.assertNotIn("__raw_text__", first.result(10))
                    self.assertTrue(all("__raw_text__" in f.result(10) for f in others))
        self.assertEqual((balance(11), balance(12), balance(9039)), (1, 0, 5))
        with ThreadPoolExecutor(12) as pool:
            votes = list(pool.map(lambda i: call(VOTE, type=2, target=i, num=1), range(1, 13)))
            draws = list(pool.map(lambda _: call(DRAW), range(12)))
        self.assertEqual(sum(x == {} for x in votes), 5)
        self.assertEqual(sum("new_number" in x for x in draws), 1)
        self.assertEqual((balance(11), balance(9040)), (0, 0))
        self.assertEqual(sum(call(RESULT)["bikini_vote_type2_total"].values()), 5)
        print("overlap random/pick/vote: 1 commit out of 9 each; competing votes=5/12 remaining=0")

    def test_process_restart(self):
        state.save(account(3, 1000))
        grid = call(INFO)["grid"]
        for n in grid[:6]:
            call(PICK, number=n)
        call(VOTE, **GOOD)
        tasks = call(TASKS)
        key = next(k for k, v in bv._ACTIONS.items() if any(t["task_name"] == v for t in tasks))
        state.mutate(lambda d: common._quest_tick(d, key, n=100))
        expected = [call(TASKS), call(INFO), call(RESULT)]
        before = state.load()
        code = """import json, state, handlers
state.now = lambda: %d
print(json.dumps([handlers.dispatch(k,101,{}) for k in %r]))
""" % (NOW, [TASKS, INFO, RESULT])
        result = subprocess.check_output([sys.executable, "-B", "-X", "utf8", "-c", code], cwd=root)
        self.assertEqual(json.loads(result.decode().splitlines()[-1]), expected)
        self.assertEqual(state.load(), before)


def http(path, data=None, method="GET", headers="", *, with_headers=False):
    """真实 HTTP 首行、管理校验、版本闸门、下载和响应体；不建监听端口。"""
    body = b""
    if data is not None:
        method, body = "POST", json.dumps(data).encode()
        headers += "X-GF-Admin: 1\r\nContent-Type: application/json\r\n"
    msg = ("%s %s HTTP/1.1\r\nHost: localhost\r\n%sContent-Length: %d\r\n\r\n"
           % (method, path, headers, len(body)))
    h = gfserver.Handler.__new__(gfserver.Handler)
    h.rfile, h.wfile, h.wbufsize = io.BytesIO(msg.encode() + body), io.BytesIO(), 1
    h.connection = Mock()
    h.client_address = h.connection.getsockname.return_value = ("127.0.0.1", 8080)
    h.handle_one_request()
    head, payload = h.wfile.getvalue().split(b"\r\n\r\n", 1)
    fields = dict(line.split(": ", 1) for line in head.decode().split("\r\n")[1:])
    if method != "HEAD" and len(payload) != int(fields["Content-Length"]):
        raise AssertionError("short HTTP body")
    if fields["Content-Type"].startswith("application/json"):
        payload = json.loads(payload)
    result = int(head.split()[1]), payload
    return (*result, fields) if with_headers else result


def stc_url(version):
    return "/data/stc_" + version + hashlib.md5(version.encode()).hexdigest() + ".zip"


def event_files():
    return {p: (os.stat(p).st_mtime_ns, hashlib.sha256(Path(p).read_bytes()).digest())
            for p in (ec.STATE_FILE, ec.STC_ZIP, ec.STC_VERSION_FILE, ec.STC_ORIG_ZIP,
                      ec.STC_ORIG_VERSION_FILE, ec.previous_stc_file()) if Path(p).is_file()}


class EventSwitch(unittest.TestCase):
    admin = "/admin/api/events"
    gate = "/index.php/1000Index/version"

    def setUp(self):
        self.enterContext(patch.object(gfserver, "logline"))
        ec.save_state({"bingo": "off"}, now=NOW)

    def verify(self, mode):
        version = hashlib.md5(Path(ec.STC_ZIP).read_bytes()).hexdigest()
        self.assertEqual(json.loads(Path(ec.STC_VERSION_FILE).read_bytes())["data_version"], version)
        self.assertEqual(ec.load_state()["bingo"], mode)
        ec._state_cache = (None, None)
        self.assertEqual(ec.load_state()["bingo"], mode)
        self.assertEqual(http(self.gate)[1]["data_version"], version)
        self.assertEqual(http("/index.php/1000/Index/versionreq")[1]["data_version"], version)
        code, res = http(self.admin)
        self.assertEqual((code, res["state"]["bingo"], res["overrides"], res["data_version"]),
                         (200, mode, 1, version))
        self.assertEqual(http(stc_url(version)), (200, Path(ec.STC_ZIP).read_bytes()))
        return version

    def test_switch_download_and_noop(self):
        old, old_bytes = self.verify("off"), Path(ec.STC_ZIP).read_bytes()
        before = event_files()
        with patch.object(os, "replace", side_effect=AssertionError("unexpected write")):
            same = ec.save_state({"bingo": "off"})
            self.assertFalse(same["stc_rebuilt"])
            self.assertIsNone(same["data_version"])
            self.assertEqual(http(self.admin, {"state": {"bingo": "bad"}})[0], 400)
        self.assertEqual(event_files(), before)
        runtime = ec.save_state({"bingo": "off", "returnback": "on"})
        self.assertFalse(runtime["stc_rebuilt"])
        self.assertEqual((ec.returnback_override(), gfserver.data_version()), ("on", old))
        only = ec.save_state({"bingo": "on"}, rebuild=False, force=True, now=NOW)
        self.assertFalse(only["stc_rebuilt"])
        self.assertEqual((ec.load_state()["bingo"], gfserver.data_version()), ("on", old))
        self.assertEqual(Path(ec.STC_ZIP).read_bytes(), old_bytes)
        with patch("time.time", return_value=NOW):
            changed = ec.save_state({"bingo": "on"}, force=True, now=NOW)
            self.assertTrue(changed["stc_rebuilt"])
            changed["state"]["bingo"] = "off"
            version = self.verify("on")
            self.assertNotEqual(old, version)
            self.assertEqual(changed["data_version"], version)
            self.assertEqual(ec.save_state({"bingo": "on"}, force=True, now=NOW)["data_version"], version)
        current = Path(ec.STC_ZIP).read_bytes()
        for v, package in ((old, old_bytes), (version, current)):
            self.assertEqual(http(stc_url(v)), (200, package))
            self.assertEqual(http(stc_url(v), headers=f"Range: bytes={len(package)}-\r\n"), (200, package))
            self.assertEqual(http(stc_url(v), method="HEAD"), (501, b""))
        # 上一版直接发送完整快照，当前版从文件按单段 Range 读取。
        partial = "Range: bytes=1-4\r\n"
        self.assertEqual(http(stc_url(old), headers=partial), (200, old_bytes))
        code, payload, fields = http(stc_url(version), headers=partial, with_headers=True)
        self.assertEqual((code, payload), (206, current[1:5]))
        self.assertEqual(fields["Content-Range"], f"bytes 1-4/{len(current)}")
        self.assertEqual(http(stc_url("0"*32))[0], 404)
        self.assertEqual(http("/image/" + Path(ec.previous_stc_file()).name)[0], 404)
        self.assertEqual(http("/data/stc_package.zip"), (200, Path(ec.STC_ZIP).read_bytes()))
        self.assertEqual(Path(ec.STC_ORIG_ZIP).read_bytes(), (resources / "stc_package.zip").read_bytes())
        with zipfile.ZipFile(resources / "stc_package.zip") as base, zipfile.ZipFile(ec.STC_ZIP) as actual:
            self.assertEqual((len(actual.namelist()), actual.testzip()), (251, None))
            self.assertEqual(actual.namelist(), base.namelist())
            self.assertEqual({n for n in base.namelist() if base.read(n) != actual.read(n)},
                             {"5180.stc", "catchdata.dat"})
            data = gzip.decompress(ec._xor_bytes(actual.read("catchdata.dat")))
            rows = [r for line in data.splitlines() if line.strip().startswith(b"{")
                    for r in json.loads(line).get("bingo_info", [])]
            self.assertEqual([(r["starttime"], r["endtime"]) for r in rows],
                             [("2026-12-26 08:00:00", "2027-01-26 08:00:00")])
        ec.save_state({"bingo": "on", "battlepass": 45, "campaigns": {"c_-52": "permanent"}}, now=NOW)
        self.assertEqual((ec.battlepass_override(), bv._windows()[1]), (45, (0, 2147483646)))
        self.assertEqual(http(stc_url(old))[0], 404)
        self.assertTrue(http(self.admin, {"reset": True})[1]["stc_rebuilt"])
        self.assertEqual(ec.load_state(), ec.default_state())

    def test_switch_rollback(self):
        before = event_files()
        replace, publish = os.replace, ec._publish_state

        def fail_publish(st):
            publish(st)
            raise OSError("cache")

        def damaged_version(ver):
            Path(ec._staged(ec.STC_VERSION_FILE)).write_text('{"data_version":"invalid"}')

        def failed_post():
            self.assertEqual(http(self.admin, {"state": {"bingo": "on"}})[0], 500)
            self.assertEqual(event_files(), before)
            self.assertFalse(Path(ec._journal()).exists())
            self.verify("off")

        for name, error in (("rebuild_stc", OSError("build")), ("_write_stc_version", OSError("version")),
                            ("_write_stc_version", damaged_version), ("_publish_state", fail_publish)):
            with self.subTest(name=name), patch.object(ec, name, side_effect=error):
                failed_post()

        for target in (ec.STC_ZIP, ec.STC_VERSION_FILE, ec.STATE_FILE, ec.previous_stc_file()):
            def fail_replace(src, dst):
                if dst == target:
                    raise OSError("replace")
                return replace(src, dst)

            with self.subTest(target=Path(target).name), patch.object(os, "replace", side_effect=fail_replace):
                failed_post()
        ec.save_state({"bingo": "on"}, now=NOW)
        self.verify("on")

    def test_cold_package_and_first_backup(self):
        data = root / "cold"
        cdn = data / "cdn"
        cdn.mkdir(parents=True)
        names = ("STC_ORIG_ZIP", "STC_ZIP", "STC_ORIG_VERSION_FILE", "STC_VERSION_FILE")
        files = {name: str(cdn / Path(getattr(ec, name)).name) for name in names}
        with patch.multiple(ec, DATA_DIR=str(data), STATE_FILE=str(data / "events_state.json"),
                            _state_cache=(None, None), **files), \
                patch.object(gfserver, "STC_VERSION_FILE", files["STC_VERSION_FILE"]):
            with self.assertRaises(FileNotFoundError):
                ec.save_state({"bingo": "on"}, now=NOW)
            self.assertEqual(event_files(), {})
            original = (resources / "stc_package.zip").read_bytes()
            Path(ec.STC_ZIP).write_bytes(original)
            v0 = http(self.gate)[1]["data_version"]
            self.assertEqual(v0, gfserver.DEFAULT_DATA_VERSION)
            self.assertEqual(http(stc_url(v0)), (200, original))
            before = event_files()
            with patch.object(ec, "_publish_state", side_effect=OSError("first publish")):
                with self.assertRaises(OSError):
                    ec.save_state({"bingo": "off"}, now=NOW)
            self.assertEqual(event_files(), before)
            self.assertEqual(ec.load_state(), ec.default_state())
            ec.save_state({"bingo": "on"}, now=NOW)
            self.verify("on")
            self.assertEqual(Path(ec.STC_ORIG_ZIP).read_bytes(), original)
            self.assertEqual(http(stc_url(v0)), (200, original))
            with patch.object(ec, "STC_ORIG_ZIP", str(cdn / "missing.zip")):
                before = event_files()
                with self.assertRaises(FileNotFoundError):
                    ec.reset_all()
                self.assertEqual(event_files(), before)
                self.verify("on")
            self.assertTrue(ec.reset_all()["stc_rebuilt"])
            self.assertEqual(ec.load_state(), ec.default_state())

    def test_cold_state_read_error_and_retry(self):
        ec.save_state({"bingo": "on"}, now=NOW)
        before = event_files()
        for request in ({"reset": True}, {"state": {"returnback": "on"}}):
            ec._state_cache = (None, None)
            with patch.object(ec, "open", side_effect=PermissionError("locked"), create=True):
                status, result = http(self.admin, request)
            self.assertEqual((status, result["ok"]), (500, False))
            self.assertEqual(event_files(), before)
            self.verify("on")
        ec._state_cache = (None, None)
        with patch.object(ec, "open", return_value=io.StringIO("{"), create=True):
            self.assertEqual(http(self.admin, {"reset": True})[0], 500)
        self.assertEqual(event_files(), before)
        self.assertTrue(http(self.admin, {"reset": True})[1]["stc_rebuilt"])
        self.assertEqual(ec.load_state(), ec.default_state())

    def test_reject_missing_event_targets(self):
        # 合成目录内的坏源包。其余读取沿用真实表和开关目录。
        with zipfile.ZipFile(resources / "stc_package.zip") as src:
            tables = {name: src.read(name) for name in (
                "5180.stc", "5079.stc", "5074.stc", "5233.stc", "5071.stc", "5187.stc")}
        prize = ec.encode_stc(5123, [5]*6 + [11]*4, [[1, 0, 0, 0, 0, 0] + [""]*4])
        cases = (({"bingo": "on"}, {}, {}),
                 ({"bingo": "on"}, {"bingo_info": []}, {}),
                 ({"bingo": "off"}, {"bingo_info": [{}]}, {}),
                 ({"prizes": {"1": "on", "2": "off"}}, {}, {"5123.stc": prize}),
                 ({"prizes": {"2": "on"}}, {}, {"5123.stc": prize}),
                 ({"carnival": 8}, {"carnival_info": [{"id": "9"}]}, {}),
                 ({"theater": 4}, {}, {"5043.stc": ec.encode_stc(5043, [5], [[5]])}),
                 ({"battlepass": 45}, {"game_config_info": []}, {}),
                 ({"battlepass": 45}, {}, {"5187.stc": ec.encode_stc(5187, [5], [[1]])}),
                 ({"campaigns": {"c_-52": "limited"}}, {"game_config_info": []}, {}))
        for i, (request, config, changes) in enumerate(cases):
            path = root / ("incomplete-%d.zip" % i)
            with zipfile.ZipFile(path, "w") as src:
                for name, blob in {**tables, **changes}.items():
                    src.writestr(name, blob)
                src.writestr("catchdata.dat", ec._xor_bytes(gzip.compress(json.dumps(config).encode())))
            with self.subTest(request=request), patch.object(ec, "STC_ORIG_ZIP", str(path)):
                before = event_files()
                with patch.object(os, "replace", side_effect=AssertionError("premature publication")) as replace:
                    status, result = http(self.admin, {"state": request, "force": True})
                self.assertEqual(replace.call_count, 0)
                self.assertEqual((status, result["ok"]), (500, False))
                self.assertEqual(event_files(), before)
                self.verify("off")

    def test_same_package_different_version_names(self):
        version_file = root / "version-seed/stc_version.json"
        version_file.parent.mkdir()
        with (patch("time.time", return_value=NOW),
              patch.object(ec, "STC_VERSION_FILE", str(version_file)),
              patch.object(gfserver, "STC_VERSION_FILE", str(version_file))):
            ec.save_state({"bingo": "off"}, force=True, now=NOW)
            data = Path(ec.STC_ZIP).read_bytes()
            digest = hashlib.md5(data).hexdigest()
            for name in (gfserver.DEFAULT_DATA_VERSION, "1"*32):
                if name == gfserver.DEFAULT_DATA_VERSION:
                    version_file.unlink()
                else:
                    version_file.write_text(json.dumps({"data_version": name}))
                self.assertNotEqual(digest, name)
                self.assertEqual(http(self.gate)[1]["data_version"], name)
                self.assertEqual(http(stc_url(name)), (200, data))
                result = ec.save_state({"bingo": "off"}, force=True, now=NOW)
                self.assertEqual(result["data_version"], digest)
                self.assertTrue(http(stc_url(name)) == (200, data), "旧版本名对应的包丢失或改变")
                self.assertTrue(http(stc_url(digest)) == (200, data), "新版本名对应的包丢失或改变")
            # 旧名必须指向旧字节。截断当前记录时不可把新包误标为随包默认版。
            version_file.write_text(json.dumps({"data_version": gfserver.DEFAULT_DATA_VERSION}))
            ec.save_state({"bingo": "on"}, now=NOW)
            for invalid in (b"{", b"{}", b'{"data_version":1}'):
                version_file.write_bytes(invalid)
                self.assertEqual(http(self.gate)[0], 500)
                self.assertEqual(http(stc_url(gfserver.DEFAULT_DATA_VERSION)), (200, data))
                self.assertEqual(http("/data/stc_package.zip"), (200, Path(ec.STC_ZIP).read_bytes()))
            ec.save_state({"bingo": "on"}, force=True, now=NOW)
            self.verify("on")
            self.assertEqual(http(stc_url(gfserver.DEFAULT_DATA_VERSION)), (200, data))

    def test_event_list_gateway_snapshot(self):
        from urllib.parse import urlencode
        from handlers_impl import quest

        old, new = {"prizes": {"1": "on", "2": "off"}}, {"prizes": {"1": "off", "2": "on"}}
        ec.save_state(old, now=NOW)
        state.save(account())
        pause, release = threading.Event(), threading.Event()
        session = os.urandom(16).hex()
        form = urlencode({"uid": "101", "outdatacode": gfserver.gfcrypto.encode_bytes("{}", session)})

        def rows():
            yield {"id": 1}
            pause.set()
            self.assertTrue(release.wait(15))
            yield {"id": 2}

        def listing():
            h = gfserver.Handler.__new__(gfserver.Handler)
            h._send = lambda code, body, *args: (code, body)
            status, body = h.serve_gateway("/index.php/1000Index/getEventInfo", {}, form.encode())
            self.assertEqual((status, body[:1]), (200, "#"))
            return json.loads(gfserver.gfcrypto.decode(body[1:], session))

        with (patch.object(gfserver, "sign_of", return_value=session),
              patch.object(quest, "l1", return_value={"event_prize_score": {"1": 7, "2": 9}}),
              patch.object(quest, "_ev_5123_rows", side_effect=rows),
              ThreadPoolExecutor(1) as pool):
            first = pool.submit(listing)
            try:
                self.assertTrue(pause.wait(10))
                self.assertEqual(http(self.admin, {"state": new})[0], 200)
            finally:
                release.set()
            self.assertEqual(first.result(10), [{"event_id": 1, "num": 7, "has_get_prize": ""}])
            self.assertEqual(pool.submit(listing).result(10), [{"event_id": 2, "num": 9, "has_get_prize": ""}])
            self.assertEqual(pool.submit(ec.prize_override, 1).result(10), "off")

    def test_readers_during_replacement(self):
        old, old_bytes = self.verify("off"), Path(ec.STC_ZIP).read_bytes()
        pause, release = threading.Event(), threading.Event()
        ready = threading.Barrier(7)
        replace = os.replace

        def paused(src, dst):
            replace(src, dst)
            if dst == ec.STC_ZIP:
                pause.set()
                self.assertTrue(release.wait(10))

        def concurrent(fn, *args):
            ready.wait(10)
            return fn(*args)

        with ThreadPoolExecutor(7) as pool, patch.object(os, "replace", side_effect=paused):
            writer = pool.submit(ec.save_state, {"bingo": "on"}, now=NOW)
            self.assertTrue(pause.wait(10))
            try:
                futures = [pool.submit(concurrent, *args) for args in (
                    (http, self.admin), (http, self.gate), (http, stc_url(old)),
                    (ec.save_state, {"bingo": "on"}), (common._stc_zip_rows, 5180),
                    (bv._active_bingo, NOW))]
                ready.wait(10)
                self.assertFalse(any(f.done() for f in futures))
            finally:
                release.set()
            result = writer.result(10)
            admin, gate, package, repeat, rows, active = (f.result(10) for f in futures)
        version = self.verify("on")
        self.assertEqual((result["data_version"], repeat["stc_rebuilt"]), (version, False))
        self.assertEqual((admin[1]["state"]["bingo"], admin[1]["data_version"], gate[1]["data_version"]),
                         ("on", version, version))
        self.assertEqual(package, (200, old_bytes))
        self.assertTrue(rows and active)

    def test_restart_at_switch_boundaries(self):
        old = self.verify("off")
        before = event_files()
        # 真正的新解释器，os._exit 不会运行 finally。再起一个进程将下载作为首读。
        code = """
import hashlib, json, os, runpy, sys
import event_control as e, gfserver as g
action, target, path, old = sys.argv[1:]
if action == "inspect":
    http = runpy.run_path(path, init_globals={"gfserver": g})["http"]
    raw = http("/data/stc_package.zip")
    prior = http(old)
    print(json.dumps([raw[0], hashlib.md5(raw[1]).hexdigest(), g.data_version(),
                      e.load_state()["bingo"], prior[0], hashlib.md5(prior[1]).hexdigest()]))
else:
    replace, publish = os.replace, e._publish_state
    def stop(src, dst):
        replace(src, dst)
        if dst == target:
            os._exit(87)
    def cached(st):
        publish(st)
        if target == "cache":
            os._exit(87)
    os.replace = stop
    e._publish_state = cached
    if action == "write":
        e.save_state({"bingo": "on"}, now=%d)
    else:
        g.data_version()
""" % NOW

        def child(action, target=""):
            return subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", code, action,
                                   target, str(Path(__file__).resolve()), stc_url(old)],
                                  cwd=root, timeout=30, stdout=subprocess.PIPE)

        for target in (ec._journal(), ec.STC_ZIP, ec.STC_VERSION_FILE,
                       ec.STATE_FILE, "cache", ec.previous_stc_file()):
            with self.subTest(target=Path(target).name):
                self.assertEqual(child("write", target).returncode, 87)
                if target == ec.STATE_FILE:
                    self.assertEqual(child("recover", ec.STC_ZIP).returncode, 87)
                observed = child("inspect")
                self.assertEqual(observed.returncode, 0)
                mode = "on" if target == ec.previous_stc_file() else "off"
                if mode == "off":
                    self.assertEqual(event_files(), before)
                version = self.verify(mode)
                self.assertEqual(json.loads(observed.stdout.splitlines()[-1]),
                                 [200, version, version, mode, 200, old])
                self.assertFalse(Path(ec._journal()).exists())


if __name__ == "__main__":
    resources = Path(sys.argv.pop(1)).resolve()
    src = Path(__file__).resolve().parents[2] / "server"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        for file in [*src.glob("*.py"), *src.glob("handlers_impl/*.py"), src / "data/events_catalog.json"]:
            dest = root / file.relative_to(src)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, dest)
        (root / "content/player").mkdir(parents=True)
        (root / "content/player/l1.json").write_text("{}")
        (root / "logs").mkdir()
        (root / "data/cdn").mkdir()
        shutil.copytree(resources / "stc", root / "data/stc")
        shutil.copyfile(resources / "stc_package.zip", root / "data/cdn/stc_package.zip")
        sys.path.insert(0, str(root))
        import state
        assert state.L1_FILE.resolve().is_relative_to(root)
        import event_control as ec
        import handlers
        import gfserver
        from handlers_impl import bingo_vote as bv, common

        unittest.main(verbosity=2)
