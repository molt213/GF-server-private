"""四方路由差集审计 —— 静态表 × 实抓路由 × 服务端 handler × l1 数据量。

回答一个问题：**安卓本地移植客户端会打、而服务端没实现的端口到底有哪些**。

四路输入各自解决一个盲区：

  静态表 tools/_simrecon_requrls_map.out
      客户端 RequestUrls::.cctor 的全量 511 条（运行时内存 dump 反汇编，
      见 tools/_simrecon_requrls.bin）。它代表「客户端可能发的全集」，
      但包含点不到的界面和该版本未启用的分支。
  抓包 .tmp/routes/routes-*.json
      PC 客户端实抓。代表「玩家真的点到的」，但 PC 与安卓的界面不完全相同。
  请求日志 .tmp/dev/requests.log
      安卓设备打本地移植的真实记录。代表「安卓客户端真的发过的」，
      但只覆盖玩家操作过的路径。
  server/handlers.py + PLAIN_ACK_ROUTES
      服务端注册面。差集里的「有」以 @handler 为准，
      PLAIN_ACK 只影响响应信封，不影响是否注册。

输出五级清单（docs/ROUTE_COVERAGE.md）：

  S0 别名     实抓/日志有，但服务端用另一个名字实现了（同义路由）
  S1 实证缺口 有实抓或日志证据、服务端没有 handler —— 点到就弹错误，必补
  S2 数据支撑 静态表有 + 无 handler + 该模块在 l1 里确实有玩家数据 —— 可补
  S3 无数据   静态表有 + 该模块在 l1 里没有任何数据 —— 盲补风险高
  S4 死路由   handler 有、静态表没有 —— 服务端多写的，或名字拼错

用法：
  python tools/route_audit.py
  python tools/route_audit.py --capture ".tmp/routes/*.json" --log .tmp/dev/requests.log
  python tools/route_audit.py --static-only      # 没有抓包/日志时的退化模式

只读：不写任何服务端数据，产物只有 docs/ROUTE_COVERAGE.md 与同名 .json。
"""
from __future__ import annotations

import ast
import glob
import json
import os
import re
import sys
import time
from collections import OrderedDict
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent

# 静态表每行：  static+0x10    slot=0x79fceb8  'Squad/fixFinish'
_STATIC_ROW = re.compile(r"slot=0x[0-9a-fA-F]+\s+'([^']*)'")
# 两种 URL 形态都要认：
#   /index.php/1000Ctl/Act   ← 安卓客户端（1000 后无斜杠）
#   /index.php/1000/Ctl/Act  ← PC 抓包（historically）
_URL_ROUTE = re.compile(r"/index\.php/\d+/?([A-Za-z_]\w*/[A-Za-z_]\w*)")

# 服务端用另一个名字实现了同一条业务（实抓/日志里有左，handler 里有右）。
ALIASES = OrderedDict([
    ("Index/getResourceInMail", "Index/getMailResource"),
    ("Gun/gunEquip", "Equip/gunEquip"),
    ("Dorm/spare_modify", "Dorm/spare_name_modify"),
])

# 上一轮（2026-11-18）设备请求日志里实证出现过、但当前 .tmp/dev/requests.log
# 已被新日志覆盖的端点。它们同样是「客户端真打过」的证据，不能因为日志轮转
# 就从缺口清单里消失。数字是该轮日志里的调用次数。
HISTORICAL_GAPS = OrderedDict([
    ("Manual/counter", 9),
    ("Manual/view", 7),
    ("Manual/Read", 7),
    ("Mission/quickFixGun", 4),
    ("Index/getResourceInMail", 4),
    ("Fetter/index", 2),
    ("Dorm/receive_favor", 2),
    ("Gun/gunEquip", 1),
    ("Explore/career", 1),
    ("Dorm/spare_modify", 1),
])

# 模块 → 该模块在 l1 里的数据键（用于判断「补了有没有东西可回」）。
# 键名全部来自设备 l1.json 实测（115 键，2026-11-18）。
MODULE_L1 = OrderedDict([
    ("Index", ["user_info", "user_record", "guide_info", "mission_guide_info",
               "game_config_info", "share_with_user_info", "user_game_setting"]),
    ("Gun", ["gun_with_user_info", "develop_act_info", "gun_preset_info",
             "gun_memoir_list", "fix_act_info", "upgrade_act_info"]),
    ("Equip", ["equip_with_user_info", "develop_equip_act_info",
               "equip_preset_info"]),
    ("Sangvis", ["sangvis_with_user_info", "sangvis_gasha_with_user",
                 "sangvis_exchange_with_user", "sangvis_capture_collect_info",
                 "sangvis_team_with_user_info", "sangvis_preset_info",
                 "sangvis_chip_with_user_info", "sangvis_duplicate_win"]),
    ("Fairy", ["fairy_with_user_info", "develop_fairy_act_info",
               "fairy_collect_info", "fairy_skin_with_user_info"]),
    ("Squad", ["squad_with_user_info", "squad_fix_act_info",
               "squad_skill_act_info", "squad_skill_slot",
               "squad_train_act_info", "squad_unlock_with_user_info",
               "squad_data_daily"]),
    ("Commander", ["commander_with_user_info", "commander_uniform_info"]),
    ("Vehicle", ["vehicle_with_user_info", "vehicle_component_with_user_info",
                 "vehicle_component_collect_info", "vehicle_preset_info"]),
    ("Dorm", ["dorm_score_info", "dorm_spare_info", "furniture_with_user_info",
              "furniture_collect_info", "dorm_build_coin",
              "dorm_rest_friend_build_coin_count"]),
    ("Fetter", ["fetter_with_user", "fetter_story_with_user",
                "fetter_bounty_with_user", "org_bounty_with_user",
                "org_department_info"]),
    ("Mission", ["mission_with_user_info", "mission_key_with_user_info",
                 "operation_act_info", "breakout_phase_with_user_info",
                 "automission_presets_info", "mission_act_info",
                 "spot_act_info", "auto_mission_act_info"]),
    ("Mall", ["mall_skin_gift_with_user_info", "item_limit_with_user_type9_info",
              "blackcard_granted"]),
    ("Friend", ["user_friend_info", "friend_with_user_info"]),
    ("Daily", ["daily_cycle", "daily_event_state", "daily_map_with_user_info",
               "daily_status_with_user_info", "daily_point_claimed",
               "daily_map_route_with_user_info"]),
    ("Explore", ["explore_info"]),
    ("Outhouse", ["outhouse_establish_info"]),
    ("Battlepass", ["battlepass_with_user", "battlepass_pt_base",
                    "battlepass_pt_item"]),
    ("Event", ["event_info", "event_prize_got", "event_rank_with_user",
               "event_score_prize_got"]),
    ("Returnback", ["returnback_event_info"]),
    ("Theater", ["theater_with_user_info", "theater_exercise_info",
                 "trial_with_user_info", "trial_exercise_info"]),
    ("Targettrain", ["targettrain_collect_user_info"]),
    ("Chess", ["chess_team", "chess_gasha_acquired", "chess_ticket_daily"]),
    ("Chip", ["chip_with_user_info"]),
    ("Giftbox", ["gift_with_user_info"]),
    ("Medal", ["medal_with_user_info"]),
    ("Skin", ["skin_with_user_info"]),
    ("Kalina", ["kalina_with_user_info"]),
    ("Wish", ["wish_gun_with_user_info"]),
    ("Surplus", ["surplus_datacell_info"]),
    # 以下模块在设备 l1 里完全没有对应键 —— 这些模块的静态表端口补了也没
    # 数据可回，属于「界面大概率打不开」的一类。
    ("Guild", []),
    ("Bingo", []),
    ("Factory", []),
])


# ---------------------------------------------------------------- 读入
def read_static(path: Path) -> list:
    """静态表 → route 列表（保持文件顺序，含重复去掉）。"""
    rows = []
    seen = set()
    text = path.read_text(encoding="utf-8", errors="replace")
    for line in text.splitlines():
        m = _STATIC_ROW.search(line)
        if not m:
            continue
        name = m.group(1)
        if "/" not in name or name in seen:
            continue
        seen.add(name)
        rows.append(name)
    return rows


def read_capture(patterns: list) -> tuple:
    """抓包 routes-*.json → {route: 次数}（跨文件累加），以及实际读到的文件名。"""
    counts = {}
    files = []
    for pat in patterns:
        for name in sorted(glob.glob(pat)):
            p = Path(name)
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                print("  !! 跳过抓包 %s（%s）" % (p.name, exc))
                continue
            files.append(p.name)
            for row in data.get("routes") or []:
                route = str(row.get("route") or "")
                if "/" not in route:
                    continue
                counts[route] = counts.get(route, 0) + int(row.get("count") or 0)
    return counts, files


def read_log(path: Path) -> dict:
    """设备请求日志 → {route: 次数}。"""
    counts = {}
    if not path.is_file():
        return counts
    with path.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            m = _URL_ROUTE.search(line)
            if m:
                counts[m.group(1)] = counts.get(m.group(1), 0) + 1
    return counts


def _literal_strings(node) -> set:
    """Constant / Tuple·List·Set of Constant → 字符串集合。"""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value}
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        out = set()
        for elt in node.elts:
            out |= _literal_strings(elt)
        return out
    return set()


def _inline_gateway_keys(tree: ast.AST) -> tuple:
    """serve_gateway / _serve_gateway / _serve_gateway_action 里内联处理的端点。

    版本闸门 / 票据队列 / 主数据这三类不走 @handler，直接在网关函数里
    判断，所以注册表看不见它们。不把它们算进来会把 `Index/version`
    这类已实现端点误报成缺口。网关拆成 serve_gateway（排空入口）+
    _serve_gateway（内联逻辑，旧名 _serve_gateway_action）后两处都要扫。
    """
    inline_keys, inline_acts = set(), set()
    for node in ast.walk(tree):
        if not (isinstance(node, ast.FunctionDef)
                and node.name in ("serve_gateway", "_serve_gateway",
                                  "_serve_gateway_action")):
            continue
        for sub in ast.walk(node):
            if not isinstance(sub, ast.Compare):
                continue
            left = sub.left
            if not isinstance(left, ast.Name):
                continue
            for comp in sub.comparators:
                vals = _literal_strings(comp)
                if not vals:
                    continue
                if left.id == "key":
                    inline_keys |= vals
                elif left.id == "act":
                    inline_acts |= vals
    return inline_keys, inline_acts


def _handler_source_files(handlers_py: Path) -> list:
    """入口文件 + 对应 handlers_impl 目录下全部 *.py。

    拆包后 server/handlers.py 只是 ``from handlers_impl import *`` 转发入口，
    真实 @handler 注册在 server/handlers_impl/*.py；--handlers 指向
    handlers_impl 内某个文件时，扫描其所在目录的全部 *.py。
    """
    candidates = [handlers_py]
    parent = handlers_py.parent
    impl_dir = parent if parent.name == "handlers_impl" else parent / "handlers_impl"
    if impl_dir.is_dir():
        candidates.extend(sorted(impl_dir.glob("*.py")))
    files = []
    seen = set()
    for path in candidates:
        try:
            key = str(path.resolve())
        except OSError:
            key = str(path)
        if key in seen:
            continue
        seen.add(key)
        if path.is_file():
            files.append(path)
    return files


def read_server(handlers_py: Path, server_py: Path) -> tuple:
    """AST 取 @handler 注册表、PLAIN_ACK_ROUTES 与网关内联端点。

    不 import 服务端模块：那会拉起全部依赖并要求 data/stc 就位；
    这里只做静态清点，AST 足够。入口 handlers.py 只是转发，必须连同
    同目录 handlers_impl/*.py 一起扫描；注册名为集合去重。
    """
    handlers = set()
    for path in _handler_source_files(Path(handlers_py)):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for dec in node.decorator_list:
                if (isinstance(dec, ast.Call)
                        and getattr(dec.func, "id", None) == "handler"
                        and dec.args
                        and isinstance(dec.args[0], ast.Constant)
                        and isinstance(dec.args[0].value, str)):
                    handlers.add(dec.args[0].value)

    plain_ack = set()
    inline_keys, inline_acts = set(), set()
    try:
        stree = ast.parse(server_py.read_text(encoding="utf-8"))
    except OSError:
        stree = None
    if stree is not None:
        for node in ast.walk(stree):
            if not isinstance(node, ast.Assign):
                continue
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
            if "PLAIN_ACK_ROUTES" not in names:
                continue
            try:
                plain_ack = set(ast.literal_eval(node.value))
            except (ValueError, TypeError):
                pass
        inline_keys, inline_acts = _inline_gateway_keys(stree)
    return handlers, plain_ack, inline_keys, inline_acts


def read_l1(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print("  !! l1 读不动（%s），S2/S3 只能按模块名判定" % exc)
        return {}


def _l1_size(value) -> int:
    if isinstance(value, (list, dict)):
        return len(value)
    return 0 if value is None else 1


def module_of(route: str) -> str:
    return route.split("/", 1)[0]


def module_support(mod: str, l1: dict) -> tuple:
    """返回 (是否有数据, 说明串)。"""
    keys = MODULE_L1.get(mod)
    if keys is None:
        return False, "未登记模块"
    if not l1:
        return False, "无 l1"
    parts = []
    total = 0
    for k in keys:
        n = _l1_size(l1.get(k))
        total += n
        parts.append("%s=%d" % (k, n))
    if not parts:
        return False, "l1 无对应键"
    return total > 0, " ".join(parts[:4]) + (" …" if len(parts) > 4 else "")


# ---------------------------------------------------------------- 审计
def audit(static: list, cap: dict, log: dict, handlers: set,
          plain_ack: set, inline_keys: set, inline_acts: set,
          l1: dict) -> dict:
    static_set = set(static)
    observed = {}
    for src, table in (("capture", cap), ("log", log),
                       ("history", HISTORICAL_GAPS)):
        for route, n in table.items():
            rec = observed.setdefault(
                route, {"capture": 0, "log": 0, "history": 0})
            rec[src] += n

    def implemented(route: str) -> bool:
        if route in handlers or route in inline_keys:
            return True
        return route.split("/", 1)[1] in inline_acts

    alias_rows = []
    alias_covered = set()
    for route, target in ALIASES.items():
        if route in observed and implemented(target):
            alias_rows.append({
                "route": route, "target": target,
                "capture": observed[route]["capture"],
                "log": observed[route]["log"],
                "history": observed[route]["history"],
            })
            alias_covered.add(route)

    missing = {r for r in observed if not implemented(r)} - alias_covered
    # 静态表（= 安卓客户端 RequestUrls）里没有、只有 PC 抓包有的端点：
    # 安卓客户端永远不会发，本地移植不用补。
    pc_only = {r for r in missing if r not in static_set
               and observed[r]["log"] == 0 and observed[r]["history"] == 0}
    missing = missing - pc_only
    # 兜底：handler 注册名是裸名（不含 /）时，`Ctl/Act` 形态永远打不到它，
    # 只有 PC 多斜杠形态 `/index.php/1000/Ctl/Act` 才会解析成裸 Act。
    bare_handlers = sorted(h for h in handlers if "/" not in h)

    s1 = []
    for route in sorted(missing, key=lambda r: (-(observed[r]["capture"] +
                                                   observed[r]["log"] +
                                                   observed[r]["history"]), r)):
        mod = module_of(route)
        supported, note = module_support(mod, l1)
        s1.append({
            "route": route, "module": mod,
            "capture": observed[route]["capture"],
            "log": observed[route]["log"],
            "history": observed[route]["history"],
            "in_static": route in static_set,
            "l1_supported": supported, "l1_note": note,
        })
    s1p = []
    for route in sorted(pc_only, key=lambda r: -observed[r]["capture"]):
        s1p.append({"route": route,
                    "capture": observed[route]["capture"],
                    "log": observed[route]["log"],
                    "history": observed[route]["history"]})

    # 静态表里有、服务端没有的，按模块能拿到多少数据分级。
    # 别名键要排掉：`Index/getResourceInMail` 由 `Index/getMailResource` 实现，
    # 只按字面量查会把已覆盖的路由算成缺口。
    unsupported = static_set - handlers - inline_keys - set(ALIASES)
    s2, s3 = [], []
    by_module = OrderedDict()
    for route in sorted(unsupported):
        by_module.setdefault(module_of(route), []).append(route)
    for mod, routes in sorted(
            by_module.items(),
            key=lambda kv: (-_l1_total(kv[0], l1), kv[0])):
        supported, note = module_support(mod, l1)
        total = _l1_total(mod, l1)
        row = {"module": mod, "routes": routes, "l1_total": total,
               "l1_note": note}
        (s2 if supported else s3).append(row)

    # 静态表缺口：客户端真发过、服务端也实现了，但静态表里没有。
    # 这说明 511 条静态表不是客户端全集（RequestUrls::.cctor 之外还有
    # 拼接出来或运行期注册的 URL），差集不能只按它算。
    static_gap = []
    for route in sorted(observed):
        if route in static_set or not implemented(route):
            continue
        static_gap.append({
            "route": route, "target": ALIASES.get(route, route),
            "capture": observed[route]["capture"],
            "log": observed[route]["log"],
            "history": observed[route]["history"],
        })

    dead = sorted(handlers - static_set - set(ALIASES.values())
                  - inline_keys - set(observed))
    return {
        "generated": time.strftime("%Y-%m-%d %H:%M:%S"),
        "counts": {
            "static": len(static_set),
            "capture_routes": len(cap),
            "log_routes": len(log),
            "handlers": len(handlers),
            "plain_ack": len(plain_ack),
            "inline": len(inline_keys) + len(inline_acts),
            "observed": len(observed),
            "matched": len([r for r in observed if implemented(r)]),
            "alias": len(alias_rows),
            "s1": len(s1),
            "s1_pc": len(s1p),
            "s2_routes": sum(len(m["routes"]) for m in s2),
            "s2_modules": len(s2),
            "s3_routes": sum(len(m["routes"]) for m in s3),
            "s3_modules": len(s3),
            "static_gap": len(static_gap),
            "dead": len(dead),
        },
        "aliases": alias_rows,
        "s1": s1,
        "s1_pc": s1p,
        "s2": s2,
        "s3": s3,
        "static_gap": static_gap,
        "dead": dead,
        "bare_handlers": bare_handlers,
        "inline_acts": sorted(inline_acts),
    }


def _l1_total(mod: str, l1: dict) -> int:
    keys = MODULE_L1.get(mod) or []
    return sum(_l1_size(l1.get(k)) for k in keys)


# ---------------------------------------------------------------- 渲染
def render_md(data: dict, inputs: dict) -> str:
    c = data["counts"]
    L = []
    L.append("# 路由覆盖审计（客户端 × 服务端）")
    L.append("")
    L.append("> 自动生成于 %s。重跑：`python tools/route_audit.py`" % data["generated"])
    if inputs.get("static_missing"):
        L.append("")
        L.append("> **客户端覆盖率未验证**：%s" % inputs["static_missing"])
    L.append("")
    L.append("## 输入")
    L.append("")
    L.append("| 来源 | 数量 | 路径 |")
    L.append("|---|---|---|")
    L.append("| 静态表（客户端 RequestUrls） | %d | `%s` |"
             % (c["static"], inputs["static"]))
    L.append("| 抓包路由（PC 实抓） | %d 条（%s） | `%s` |"
             % (c["capture_routes"], "、".join(inputs["captures"]) or "无",
                inputs["capture_glob"]))
    L.append("| 请求日志（安卓设备实打） | %d 条 | `%s` |"
             % (c["log_routes"], inputs["log"]))
    L.append("| 服务端 handler | %d 个 | `%s` |"
             % (c["handlers"], inputs["handlers"]))
    L.append("| 网关内联端点 | %d 个 | `%s` |"
             % (c["inline"], inputs["server"]))
    L.append("| 其中明文 ack | %d 个 | `%s` |"
             % (c["plain_ack"], inputs["server"]))
    L.append("")
    L.append("## 总览")
    L.append("")
    L.append("| 分级 | 条数 | 含义 |")
    L.append("|---|---|---|")
    L.append("| S0 别名 | %d | 服务端用另一个名字实现了 |" % c["alias"])
    L.append("| **S1 实证缺口** | **%d** | 安卓客户端真的打过、服务端没有 → 点到就弹错误 |"
             % c["s1"])
    L.append("| S1p 仅 PC | %d | 只有 PC 抓包有、安卓静态表没有 → 本地移植不用补 |"
             % c["s1_pc"])
    L.append("| S1s 静态表缺口 | %d | 客户端发过、服务端也有，静态表里没有（证明表不全） |"
             % c["static_gap"])
    L.append("| S2 数据支撑 | %d（%d 个模块） | 静态表有、模块在 l1 有数据 → 可补 |"
             % (c["s2_routes"], c["s2_modules"]))
    L.append("| S3 无数据 | %d（%d 个模块） | 静态表有、模块在 l1 无任何数据 |"
             % (c["s3_routes"], c["s3_modules"]))
    L.append("| S4 死路由 | %d | handler 有、静态表没有 |" % c["dead"])
    L.append("")

    L.append("## S0 别名（已覆盖，不用补）")
    L.append("")
    if data["aliases"]:
        L.append("| 客户端路由 | 服务端实现 | 抓包 | 日志 | 历史 |")
        L.append("|---|---|---:|---:|---:|")
        for r in data["aliases"]:
            L.append("| `%s` | `%s` | %d | %d | %d |"
                     % (r["route"], r["target"], r["capture"], r["log"],
                        r["history"]))
    else:
        L.append("（无）")
    L.append("")

    L.append("## S1 实证缺口（必补）")
    L.append("")
    L.append("「历史」= 2026-11-18 那轮设备日志里的调用次数（当前日志已轮转，"
             "见 `HISTORICAL_GAPS`）。")
    L.append("")
    if data["s1"]:
        L.append("| 路由 | 模块 | 抓包 | 日志 | 历史 | 静态表 | l1 数据 |")
        L.append("|---|---|---:|---:|---:|:--:|---|")
        for r in data["s1"]:
            L.append("| `%s` | %s | %d | %d | %d | %s | %s |"
                     % (r["route"], r["module"], r["capture"], r["log"],
                        r["history"],
                        "✓" if r["in_static"] else "—",
                        "✓" if r["l1_supported"] else "—"))
    else:
        L.append("（无 —— 客户端打过的全部有 handler）")
    L.append("")

    L.append("## S1p 仅 PC 客户端（安卓静态表里没有，本地移植不用补）")
    L.append("")
    if data["s1_pc"]:
        L.append("| 路由 | 抓包 | 日志 | 历史 |")
        L.append("|---|---:|---:|---:|")
        for r in data["s1_pc"]:
            L.append("| `%s` | %d | %d | %d |"
                     % (r["route"], r["capture"], r["log"], r["history"]))
    else:
        L.append("（无）")
    L.append("")

    L.append("## S1s 静态表缺口（客户端发过、服务端也有，静态表里没有）")
    L.append("")
    L.append("这组不是缺口，而是**静态表不全的证据**：下面这些端点客户端真的"
             "发过，但 511 条 `RequestUrls::.cctor` 表里没有。所以差集必须以"
             "实抓/日志为准，静态表只能当「候选全集」参考。")
    L.append("")
    if data["static_gap"]:
        L.append("| 路由 | 服务端实现 | 抓包 | 日志 | 历史 |")
        L.append("|---|---|---:|---:|---:|")
        for r in data["static_gap"]:
            L.append("| `%s` | `%s` | %d | %d | %d |"
                     % (r["route"], r["target"], r["capture"], r["log"],
                        r["history"]))
    else:
        L.append("（无）")
    L.append("")

    L.append("## S2 静态表有 + 模块有数据（按 l1 数据量排序）")
    L.append("")
    L.append("这些端口客户端**可能**会打（静态表里有），服务端还没实现，"
             "但模块在 l1 里确实有玩家数据 —— 补了口能回出东西。")
    L.append("")
    if data["s2"]:
        L.append("| 模块 | 缺口 | l1 数据量 | 数据键（节选） |")
        L.append("|---|---:|---:|---|")
        for m in data["s2"]:
            L.append("| %s | %d | %d | %s |"
                     % (m["module"], len(m["routes"]), m["l1_total"],
                        m["l1_note"]))
        L.append("")
        for m in data["s2"]:
            L.append("### %s（%d 条）" % (m["module"], len(m["routes"])))
            L.append("")
            L.append("```")
            for r in m["routes"]:
                L.append(r)
            L.append("```")
            L.append("")
    else:
        L.append("（无）")
        L.append("")

    L.append("## S3 静态表有 + 模块无数据（盲补风险高）")
    L.append("")
    if data["s3"]:
        L.append("| 模块 | 缺口 | 原因 |")
        L.append("|---|---:|---|")
        for m in data["s3"]:
            L.append("| %s | %d | %s |"
                     % (m["module"], len(m["routes"]), m["l1_note"]))
        L.append("")
        for m in data["s3"]:
            L.append("<details><summary>%s（%d 条）</summary>"
                     % (m["module"], len(m["routes"])))
            L.append("")
            L.append("```")
            for r in m["routes"]:
                L.append(r)
            L.append("```")
            L.append("</details>")
            L.append("")
    else:
        L.append("（无）")
        L.append("")

    L.append("## S4 死路由（handler 有、静态表无）")
    L.append("")
    L.append("服务端多写的。可能是历史兼容（PC 抓包有而安卓静态表没有）、"
             "也可能是名字拼错导致客户端永远打不到。")
    L.append("")
    if data["dead"]:
        L.append("```")
        for r in data["dead"]:
            L.append(r)
        L.append("```")
    else:
        L.append("（无）")
    L.append("")

    if data["bare_handlers"]:
        L.append("## 裸名 handler（只有 PC 多斜杠 URL 才解析得到）")
        L.append("")
        L.append("客户端安卓形态 `/index.php/1000Ctl/Act` 解析出的 key 一定是 "
                 "`Ctl/Act`；下面这些注册名不含 `/`，安卓客户端永远打不到：")
        L.append("")
        L.append("```")
        for r in data["bare_handlers"]:
            L.append(r)
        L.append("```")
        L.append("")
    return "\n".join(L) + "\n"


def _display_path(path: Path) -> str:
    try:
        return str(path.relative_to(BASE))
    except ValueError:
        return str(path)


def _safe_out(path_arg: str, default_name: str) -> Path:
    """输出路径必须落在仓库内（工具只写 docs/ 下两个产物）。"""
    path = Path(path_arg).expanduser()
    if not path.is_absolute():
        path = BASE / path
    root = Path(os.path.normpath(str(BASE))).resolve()
    full = Path(os.path.normpath(str(path))).resolve()
    if os.path.commonpath([str(root), str(full)]) != str(root):
        raise SystemExit("输出路径必须在仓库内：%s" % full)
    return full


def _arg(argv, name):
    if name in argv:
        i = argv.index(name)
        if i + 1 < len(argv):
            return argv[i + 1]
    return None


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    static_path = Path(_arg(argv, "--static") or "tools/_simrecon_requrls_map.out")
    if not static_path.is_absolute():
        static_path = BASE / static_path
    handlers_path = Path(_arg(argv, "--handlers") or "server/handlers.py")
    if not handlers_path.is_absolute():
        handlers_path = BASE / handlers_path
    server_path = Path(_arg(argv, "--server") or "server/gfserver.py")
    if not server_path.is_absolute():
        server_path = BASE / server_path
    log_path = Path(_arg(argv, "--log") or ".tmp/dev/requests.log")
    if not log_path.is_absolute():
        log_path = BASE / log_path
    l1_path = Path(_arg(argv, "--l1") or ".tmp/dev/l1.json")
    if not l1_path.is_absolute():
        l1_path = BASE / l1_path

    cap_args = []
    for i, a in enumerate(argv):
        if a == "--capture" and i + 1 < len(argv):
            cap_args.append(argv[i + 1])
    if not cap_args and "--no-capture" not in argv:
        cap_args = [str(BASE / ".tmp/routes/*.json")]
    elif "--no-capture" in argv:
        cap_args = []

    print("=" * 56)
    print("   路由覆盖审计  →  客户端 vs 服务端")
    print("=" * 56)
    static_missing = None
    if not static_path.is_file():
        # 客户端静态表（tools/_simrecon_requrls_map.out）是本地未跟踪输入；
        # 缺失时不能静默当全部已验证，也不该崩溃：明确提示覆盖率未验证，
        # 仍继续完成服务端注册面/内联端点/PLAIN_ACK 统计。
        static_missing = (
            "客户端覆盖率未验证：找不到客户端静态表 %s（客户端路由输入缺失）"
            % static_path)
        print("[!] %s" % static_missing)
        print("      缺失路径：%s" % static_path)
        print("      仅完成服务端注册面 / 网关内联 / PLAIN_ACK 统计")
        static = []
    else:
        print("[1/4] 读静态表 %s" % static_path.name)
        static = read_static(static_path)
        print("      %d 条（去重后）" % len(static))

    print("[2/4] 读实抓与日志")
    cap, cap_files = read_capture(cap_args)
    log = read_log(log_path)
    print("      抓包 %d 条（%d 个文件）、日志 %d 条"
          % (len(cap), len(cap_files), len(log)))

    print("[3/4] 读服务端注册面")
    handlers, plain_ack, inline_keys, inline_acts = read_server(
        handlers_path, server_path)
    print("      handler %d 个、网关内联 %d 个、PLAIN_ACK %d 个"
          % (len(handlers), len(inline_keys) + len(inline_acts),
             len(plain_ack)))

    print("[4/4] 读 l1 数据量")
    l1 = read_l1(l1_path)
    print("      %d 个顶层键" % len(l1))

    data = audit(static, cap, log, handlers, plain_ack,
                 inline_keys, inline_acts, l1)
    data["coverage_verified"] = static_missing is None
    data["static_missing_reason"] = static_missing or ""
    data["inputs"] = {
        "static": _display_path(static_path),
        "static_missing": static_missing or "",
        "capture_glob": "、".join(cap_args) or "（无）",
        "captures": cap_files,
        "log": _display_path(log_path),
        "handlers": _display_path(handlers_path),
        "server": _display_path(server_path),
    }
    md = render_md(data, data["inputs"])

    md_arg = _arg(argv, "--out")
    json_arg = _arg(argv, "--json-out")
    written = []
    # 缺客户端静态表时不自动覆盖默认 docs 产物（覆盖率未验证的降级结果），
    # 只有显式 --out/--json-out 才写出。
    if md_arg is not None or not static_missing:
        md_path = _safe_out(md_arg or "docs/ROUTE_COVERAGE.md", "")
        md_path.write_text(md, encoding="utf-8")
        written.append(md_path)
    if json_arg is not None or not static_missing:
        json_path = _safe_out(json_arg or "docs/ROUTE_COVERAGE.json", "")
        json_path.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                             encoding="utf-8")
        written.append(json_path)

    c = data["counts"]
    print()
    print("S0 别名 %d ｜ S1 实证缺口 %d ｜ S1p 仅PC %d ｜ S1s 静态表缺口 %d"
          % (c["alias"], c["s1"], c["s1_pc"], c["static_gap"]))
    print("S2 数据支撑 %d 条/%d 模块 ｜ S3 无数据 %d 条/%d 模块 ｜ S4 死路由 %d"
          % (c["s2_routes"], c["s2_modules"],
             c["s3_routes"], c["s3_modules"], c["dead"]))
    if data["s1"]:
        print()
        print("S1 实证缺口（点到就弹「程序运行错误」）：")
        for r in data["s1"]:
            print("  %-38s 抓包%3d 日志%4d 历史%3d  %s"
                  % (r["route"], r["capture"], r["log"], r["history"],
                     "静态表有" if r["in_static"] else "静态表无"))
    print()
    if written:
        print("已写入：")
        for path in written:
            print("  %s" % path)
    else:
        print("未写默认审计产物（客户端覆盖率未验证；可显式传 --out/--json-out）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
