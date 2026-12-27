"""独立的抓包路由清单工具 —— 与存档导出程序完全分开。

它只做一件事：把抓包里客户端**实际请求过**的网关业务路由
（`/index.php/<数字><Ctl>/<Act>`）全部提取出来，按调用次数排序落盘。

为什么单独一个工具：存档导出程序的职责是产出 `gfsave.zip`；路由清单是
另一件事（校准私服该实现哪些端点），两者的抓包时机、界面操作提示和失败
语义都不一样，混在一起只会把导出链搞复杂。

判读（配合静态表 `tools/_simrecon_requrls_map.out`，511 条，反汇编
`libil2cpp.so` 的 `RequestUrls::.cctor` 得到）：

  抓包有、服务端没 handler → 必补，客户端点到就弹「程序运行错误」
  静态表有、抓包没有       → 界面点不到，或该版本未启用
  服务端有、客户端没有     → 服务端多写的死路由

顺带说明 PC 端为什么不能像安卓那样离线取静态表：PC 的
`GrilsFrontLine_Data/il2cpp_data/Metadata/global-metadata.dat` 被易盾 NEP2
整体加密（熵 7.914，连 `System.String` 都搜不到），安卓那套位置 XOR `0x66`
解不开，所以 PC 侧只能走抓包这条路。

用法：
  python tools/route_dump.py                      # 现场抓包（自动提权）
  python tools/route_dump.py --from-pcap a.pcapng # 离线解析已有抓包
  python tools/route_dump.py --duration 180        # 抓 180 秒后自动停（免交互）
  python tools/route_dump.py --no-filter           # 网关不走 80 端口时
  python tools/route_dump.py --keep-capture        # 保留抓包文件
  python tools/route_dump.py --out D:\\tmp\\routes  # 指定输出目录

只读：不发任何写接口，不碰游戏文件；出结果后抓包默认删除。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

from savepack import capture, live, proxy

# 客户端拼 URL 时 `/index.php/1000` 后面**没有**斜杠（设备 requests.log 实证），
# 而历史抓包里是 `/index.php/1000/...`，两种都要认。
_ROUTE_RE = re.compile(
    r"/index\.php/\d+/?([A-Za-z_][A-Za-z_0-9]*/[A-Za-z_][A-Za-z_0-9]*)")


# ---------------------------------------------------------------- 输出路径
def _safe_out(out_dir: Path, name: str) -> Path:
    """结果文件路径：名字必须是固定格式，且规范化后仍落在 out_dir 内。

    名字由时间戳拼成、不含分隔符；下面两道检查把这条约束写死，防止将来
    被改成带参数的入口。
    """
    if "/" in name or "\\" in name or ".." in name:
        raise SystemExit("非法输出文件名：%r" % name)
    root = Path(os.path.normpath(str(out_dir))).resolve()
    path = Path(os.path.normpath(os.path.join(str(root), name))).resolve()
    if os.path.commonpath([str(root), str(path)]) != str(root):
        raise SystemExit("输出路径越界：%s" % path)
    return path


# ---------------------------------------------------------------- 提权
def _relaunch_as_admin() -> bool:
    """非管理员时用 UAC 重新拉起自己；成功返回 True（当前进程该退出）。"""
    if proxy.is_admin():
        return False
    try:
        import ctypes
        params = subprocess.list2cmdline([sys.executable] + sys.argv)
        rc = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", sys.executable, params, None, 1)
        return rc > 32
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------- 路由提取
def _printable(data, limit: int = 160) -> str:
    """请求体摘要：能按 UTF-8 解就解（gw 请求是 form 明文），否则给 hex 头。"""
    if not data:
        return ""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return data[:limit].hex()
    return text.replace("\r", " ").replace("\n", " ")[:limit]


def collect_routes(scan: dict) -> dict:
    """从 `live.scan_capture` 的结果里提取路由（只读，不改任何状态）。

    返回：
      routes   [{route, count, methods, target, body_bytes, body_sample}]
      transit  [{name, count}]   c=/a= 形式的明文域参数（bannerAndSpot 等）
      hosts    [{host, count}]
      skipped  既不是业务域、也没有 a= 的请求数
    """
    routes: dict = {}
    transit: dict = {}
    hosts: dict = {}
    skipped = 0
    for req in scan.get("requests") or []:
        target = req.target or ""
        m = _ROUTE_RE.search(target)
        if not m:
            parsed = urllib.parse.urlparse(target)
            name = (urllib.parse.parse_qs(parsed.query).get("a") or [""])[0]
            if name:
                transit[name] = transit.get(name, 0) + 1
            else:
                skipped += 1
            continue
        route = m.group(1)
        rec = routes.get(route)
        if rec is None:
            rec = routes[route] = {
                "route": route, "count": 0, "methods": [],
                "target": target.split("?")[0],
                "body_bytes": 0, "body_sample": "",
            }
        rec["count"] += 1
        if req.method and req.method not in rec["methods"]:
            rec["methods"].append(req.method)
        if req.body:
            rec["body_bytes"] += len(req.body)
            if not rec["body_sample"]:
                rec["body_sample"] = _printable(req.body)
        host = (req.headers or {}).get("host", "")
        if host:
            hosts[host] = hosts.get(host, 0) + 1

    def _ranked(d: dict, field: str):
        return [{field: k, "count": v}
                for k, v in sorted(d.items(), key=lambda kv: (-kv[1], kv[0]))]

    return {
        "path": str(scan.get("path") or ""),
        "requests": len(scan.get("requests") or []),
        "routes": sorted(routes.values(),
                         key=lambda r: (-r["count"], r["route"])),
        "transit": _ranked(transit, "name"),
        "hosts": _ranked(hosts, "host"),
        "skipped": skipped,
    }


# ---------------------------------------------------------------- 渲染
def render_text(data: dict, pcap_name: str) -> str:
    rows = data["routes"]
    total_calls = sum(r["count"] for r in rows)
    width = max([len(r["route"]) for r in rows] or [12])
    lines = [
        "# 客户端实际调用过的路由（抓包 %s）" % pcap_name,
        "# 共 %d 条 / %d 次调用；transit %d 条；未归类 %d"
        % (len(rows), total_calls, len(data["transit"]), data["skipped"]),
        "",
    ]
    for r in rows:
        lines.append("%-*s  %4d  %-5s  %s"
                     % (width, r["route"], r["count"],
                        "/".join(r["methods"])[:5],
                        r["body_sample"][:90]))
    if data["transit"]:
        lines.append("")
        lines.append("# transit 域（?c=game&a=<名>）")
        for t in data["transit"]:
            lines.append("%-*s  %4d" % (width, t["name"], t["count"]))
    if data["hosts"]:
        lines.append("")
        lines.append("# 命中主机")
        for h in data["hosts"]:
            lines.append("%-*s  %4d" % (width, h["host"], h["count"]))
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- 入口
def _arg_value(argv, name):
    if name in argv:
        i = argv.index(name)
        if i + 1 < len(argv):
            return argv[i + 1]
    return None


def main() -> int:
    argv = list(sys.argv[1:])
    from_pcap = _arg_value(argv, "--from-pcap")
    out_dir_arg = _arg_value(argv, "--out")
    keep = "--keep-capture" in argv
    use_filter = "--no-filter" not in argv
    gateway = _arg_value(argv, "--gateway")
    duration = 0
    dur_arg = _arg_value(argv, "--duration")
    if dur_arg:
        try:
            duration = max(10, int(dur_arg))
        except (TypeError, ValueError):
            raise SystemExit("--duration 需要整数秒（>=10）：%r" % dur_arg)

    out_dir = Path(out_dir_arg).expanduser().resolve() if out_dir_arg else Path.cwd()

    print("=" * 52)
    print("   GF 路由清单  →  客户端实际调用过的端点")
    print("=" * 52)
    print()

    if not from_pcap:
        if _relaunch_as_admin():
            return 0
        if not proxy.is_admin():
            print("[错误] 抓包需要管理员权限，请右键 →「以管理员身份运行」。")
            print("       （只想解析已有抓包时加 --from-pcap <文件>，不需要管理员）")
            return 1

    cap = None
    pcap = None
    ok = False
    try:
        if from_pcap:
            pcap = Path(from_pcap).expanduser().resolve()
            if not pcap.is_file():
                raise SystemExit("抓包文件不存在：%s" % pcap)
            print("[1/3] 跳过抓包，直接读：%s" % pcap)
        else:
            print("[1/3] 准备抓包…")
            print("      只抓 TCP 80 端口，不限服务器")
            print("      （官方有 M4 / iOS 等多个分区，域名不同；抓完从请求头认）")
            cap = capture.Capture()
            cap.start(ips=[gateway] if gateway else None, use_filter=use_filter)
            print("      pktmon 已开始抓包：%s" % cap.status_text())
            print()
            print("[2/3] 现在启动游戏，把这几个界面各点开一遍（越全越好）：")
            print("      登录进主界面 → 格纳库 → 工厂（人形/装备/妖精制造）")
            print("      → 宿舍 → 任务 → 商城 → 编成 → 好友。")
            print("      每进一个界面停一两秒，让客户端把请求发完。")
            print()
            if duration:
                print("      抓包 %d 秒后自动停止（不用按回车）。" % duration)
                left = duration
                while left > 0:
                    step = min(15, left)
                    time.sleep(step)
                    left -= step
                    if left:
                        print("        剩余 %d 秒…" % left, flush=True)
            else:
                print("      做完回到这里按回车继续。")
                try:
                    input("      按回车继续… ")
                except (EOFError, KeyboardInterrupt):
                    raise SystemExit("已取消") from None
            print("      停止抓包。")
            pcap = cap.stop()
            print("      抓包已停止：%.1f MB"
                  % (pcap.stat().st_size / 1048576.0))

        print()
        print("[3/3] 解析路由…")
        scan = live.scan_capture(pcap)
        print("      %s" % scan["reader"])
        print("      包 %d、TCP 流 %d、HTTP 请求 %d"
              % (scan["stats"]["packets"], len(scan["flows"]),
                 len(scan["requests"])))
        data = collect_routes(scan)
        rows = data["routes"]
        print("      业务路由 %d 条（共 %d 次调用）、transit %d 条、未归类 %d"
              % (len(rows), sum(r["count"] for r in rows),
                 len(data["transit"]), data["skipped"]))
        if not rows:
            print()
            print("      !! 一条业务路由都没抓到。常见原因：")
            print("         · 抓包期间只登录、没进任何业务界面；")
            print("         · 网关不是 80 端口（加 --no-filter 再试）；")
            print("         · 游戏走了加速器，流量不在本机网卡上。")

        stamp = time.strftime("%Y%m%d-%H%M%S")
        data["generated"] = stamp
        text = render_text(data, pcap.name)

        txt_path = _safe_out(out_dir, "routes-%s.txt" % stamp)
        json_path = _safe_out(out_dir, "routes-%s.json" % stamp)
        try:
            txt_path.write_text(text, encoding="utf-8")
        except OSError:
            txt_path = None
        try:
            json_path.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                                 encoding="utf-8")
        except OSError as exc:
            print("      !! 写 JSON 失败（%s），只在屏幕上输出" % exc)
            json_path = None

        print()
        print(text)
        print("清单已保存：")
        if txt_path:
            print("  %s" % txt_path)
        if json_path:
            print("  %s" % json_path)
        print()
        print("和静态表 tools/_simrecon_requrls_map.out（511 条）做差集：")
        print("  · 抓包有、服务端没 handler → 必补；")
        print("  · 静态表有、抓包没有       → 界面点不到或版本未启用；")
        print("  · 服务端有、客户端没有     → 服务端多写的死路由。")
        ok = True
        return 0
    finally:
        if cap is not None:
            kept = cap.cleanup(keep=(keep or not ok))
            if kept:
                print()
                print("抓包已保留：%s" % kept)


if __name__ == "__main__":
    sys.exit(main())
