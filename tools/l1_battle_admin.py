"""L1 战斗态管理（备份 / 查看 / 清空），给「重登恢复」验收当保险绳。

背景：`Mission/startMission|teamMove|startTurn` 现在会把战斗态写进 L1 的
`mission_act_info`（字典，键=mission_id 字符串）。真服务端在「没有进行中
作战」时该键就是 `null`（实抓 samples.json 的 Index/index 实证），所以清空
= 写回 `null`（不是删键）。

用法：
  python tools/l1_battle_admin.py backup      # 备份 l1.json（带时间戳）
  python tools/l1_battle_admin.py show        # 打印 mission_act_info 现状
  python tools/l1_battle_admin.py clear       # 写回 null（客户端登录解析的安全态）
  python tools/l1_battle_admin.py list        # 备份文件清单
"""
import json
import shutil
import sys
import time
from pathlib import Path

PLAYER = Path(r"D:\claude\gf\gfserver\server\content\player")
L1 = PLAYER / "l1.json"

sys.path.insert(0, str(Path(r"D:\claude\gf\gfserver\server")))
import state  # noqa: E402


def backup():
    dst = PLAYER / ("l1.json.%s_bak" % time.strftime("%m%d_%H%M%S"))
    shutil.copy2(L1, dst)
    print("backup ->", dst, L1.stat().st_size, "bytes")


def show():
    d = json.loads(L1.read_text(encoding="utf-8"))
    v = d.get("mission_act_info", "<no key>")
    print("mission_act_info:", json.dumps(v, ensure_ascii=False, indent=2)[:3000])
    for k in ("auto_mission_act_info", "team_in_coin_mission_info"):
        if k in d:
            print("%s: %s" % (k, json.dumps(d[k], ensure_ascii=False)[:300]))


def clear():
    def apply(l1):
        l1["mission_act_info"] = None
    state.mutate(apply, "battle-admin: clear mission_act_info -> null")
    print("mission_act_info -> null")


def listbak():
    for p in sorted(PLAYER.glob("l1.json.*_bak")):
        print("%-40s %10d  %s" % (p.name, p.stat().st_size,
                                  time.strftime("%m-%d %H:%M",
                                                time.localtime(p.stat().st_mtime))))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "show"
    {"backup": backup, "show": show, "clear": clear, "list": listbak}[cmd]()
