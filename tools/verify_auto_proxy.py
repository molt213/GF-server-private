#!/usr/bin/env python3
"""代理自动探测自测（标准库，不访问外网）。

用法：
    python -X utf8 -I tools/verify_auto_proxy.py

对 android-server 与 tools 两份 fetch_resources.py 分别验证：
  * AUTO_PROXY_PORTS 不含 8080/8443；AUTO_PROXY_HOSTS 含 127.0.0.1 与 10.0.2.2；
  * probe_http_proxy / detect_local_http_proxy 按 ports 顺序选第一个可用代理，
    跳过会回非 HTTP 文本的假 TCP 服务；
  * auto_select_proxy：手填优先且不探测/不回退；直连成功返回 ("direct")；
    直连失败走扫描返回 ("auto", 代理 URL)；无可用代理返回 "none"。
本机临时端口起两个 HTTP 代理 stub（CONNECT 回 200 空 body）与一个假 TCP 服务。
每项打印 PASS/FAIL，退出码 0 表示全过。
"""
import importlib.util
import socketserver
import sys
import threading
from pathlib import Path

# 加载 fetch_resources 时不要生成 __pycache__（Chaquopy 会把整个 python 目录打进 APK）
sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parent.parent
ANDROID_FR = (ROOT / "android-server" / "app" / "src" / "main" / "python"
              / "fetch_resources.py")
TOOLS_FR = ROOT / "tools" / "fetch_resources.py"

TEST_HTTPS_URL = "https://example.com/updates/latest.json"
TEST_HTTP_URL = "http://example.com/updates/SHA256SUMS.txt"


class _ThreadingTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class _ProxyStubHandler(socketserver.StreamRequestHandler):
    """最小 HTTP 代理 stub：CONNECT 回 200 空 body；GET 回 200 OK 空 body。"""

    def handle(self):
        try:
            self.request.settimeout(2.0)
            data = b""
            while b"\r\n\r\n" not in data and len(data) < 8192:
                chunk = self.request.recv(1024)
                if not chunk:
                    break
                data += chunk
            first = data.split(b"\r\n", 1)[0].decode("latin-1", "replace")
            if first.startswith("CONNECT "):
                self.request.sendall(
                    b"HTTP/1.1 200 Connection established\r\n"
                    b"Content-Length: 0\r\nConnection: close\r\n\r\n")
            elif first.startswith("GET "):
                self.request.sendall(
                    b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n"
                    b"Connection: close\r\n\r\n")
            else:
                self.request.sendall(
                    b"HTTP/1.1 400 Bad Request\r\n"
                    b"Content-Length: 0\r\nConnection: close\r\n\r\n")
        except OSError:
            pass


class _FakeTcpHandler(socketserver.BaseRequestHandler):
    """回非 HTTP 文本的假 TCP 服务（例如误填成 SSH/SOCKS 端口）。"""

    def handle(self):
        try:
            self.request.settimeout(2.0)
            try:
                self.request.recv(1024)
            except OSError:
                pass
            self.request.sendall(b"SSH-2.0-OpenSSH_9.0 not-http\r\n")
        except OSError:
            pass


def _start_server(handler):
    srv = _ThreadingTCPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


def _load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def check_module(label, mod, fake_port, proxy_a_port, proxy_b_port):
    # 1) 常量安全：本机服务端端口 8080/8443 不得进入代理候选
    if 8080 in mod.AUTO_PROXY_PORTS or 8443 in mod.AUTO_PROXY_PORTS:
        raise AssertionError("%s: AUTO_PROXY_PORTS 混入 8080/8443：%r"
                             % (label, mod.AUTO_PROXY_PORTS))
    for host in ("127.0.0.1", "10.0.2.2"):
        if host not in mod.AUTO_PROXY_HOSTS:
            raise AssertionError("%s: AUTO_PROXY_HOSTS 缺少 %s：%r"
                                 % (label, host, mod.AUTO_PROXY_HOSTS))

    # 2) probe_http_proxy：CONNECT 200 / absolute-form GET / 非 HTTP 文本
    if not mod.probe_http_proxy("127.0.0.1", proxy_a_port, TEST_HTTPS_URL, 0.8):
        raise AssertionError("%s: https CONNECT 探测未识别可用代理" % label)
    if not mod.probe_http_proxy("127.0.0.1", proxy_a_port, TEST_HTTP_URL, 0.8):
        raise AssertionError("%s: http absolute-form 探测未识别可用代理" % label)
    if mod.probe_http_proxy("127.0.0.1", fake_port, TEST_HTTPS_URL, 0.8):
        raise AssertionError("%s: 非 HTTP 假服务被误判为 https 代理" % label)
    if mod.probe_http_proxy("127.0.0.1", fake_port, TEST_HTTP_URL, 0.8):
        raise AssertionError("%s: 非 HTTP 假服务被误判为 http 代理" % label)

    # 3) detect_local_http_proxy：按 ports 顺序，跳过假的，选第一个可用
    detect_logs = []
    found = mod.detect_local_http_proxy(
        TEST_HTTPS_URL, hosts=("127.0.0.1",),
        ports=(fake_port, proxy_b_port, proxy_a_port), timeout=0.8,
        log=detect_logs.append)
    want_b = "http://127.0.0.1:%d" % proxy_b_port
    if found != want_b:
        raise AssertionError("%s: 自动探测未按端口顺序选中第一个可用代理：%r（期望 %r）"
                             % (label, found, want_b))
    if not any("自动检测" in line for line in detect_logs):
        raise AssertionError("%s: detect_local_http_proxy 未记录探测日志" % label)
    none = mod.detect_local_http_proxy(
        TEST_HTTPS_URL, hosts=("127.0.0.1",), ports=(fake_port,),
        timeout=0.8, log=detect_logs.append)
    if none is not None:
        raise AssertionError("%s: 只有假服务时应返回 None，实际 %r" % (label, none))

    # 4) 手填代理优先：不直连探测、不扫描本地端口、不回退
    manual_calls = []

    def manual_direct_probe():
        manual_calls.append("direct")
        return False

    manual_logs = []
    got = mod.auto_select_proxy(
        "10.0.2.2:12000", test_url=TEST_HTTPS_URL, log=manual_logs.append,
        hosts=("127.0.0.1",), ports=(proxy_b_port,),
        direct_probe=manual_direct_probe)
    if got != ("http://10.0.2.2:12000", "manual"):
        raise AssertionError("%s: 手填代理未优先返回 manual：%r" % (label, got))
    if manual_calls:
        raise AssertionError("%s: 手填代理仍触发了直连探测" % label)
    if any("自动检测" in line or "直连失败" in line for line in manual_logs):
        raise AssertionError("%s: 手填代理仍触发了自动探测：%r"
                             % (label, manual_logs))

    invalid_calls = []

    def invalid_direct_probe():
        invalid_calls.append("direct")
        return False

    try:
        mod.auto_select_proxy(
            "socks5://127.0.0.1:1080", test_url=TEST_HTTPS_URL,
            log=lambda *_: None, hosts=("127.0.0.1",),
            ports=(proxy_b_port,), direct_probe=invalid_direct_probe)
    except ValueError:
        pass
    else:
        raise AssertionError("%s: 非法手填代理未被拒绝" % label)
    if invalid_calls:
        raise AssertionError("%s: 非法手填代理仍触发了探测" % label)

    # 5) 直连优先：direct_probe 为真 → (None, "direct")，不做扫描
    direct_logs = []
    got = mod.auto_select_proxy(
        "", test_url=TEST_HTTPS_URL, log=direct_logs.append,
        hosts=("127.0.0.1",), ports=(proxy_b_port,),
        direct_probe=lambda: True)
    if got != (None, "direct"):
        raise AssertionError("%s: 直连成功应返回 (None, direct)：%r" % (label, got))
    if any("自动检测" in line or "直连失败" in line for line in direct_logs):
        raise AssertionError("%s: 直连成功后仍触发了自动探测：%r"
                             % (label, direct_logs))

    # 6) 直连失败 → 扫描本地端口 → ("自动检测代理URL", "auto")
    auto_logs = []
    got = mod.auto_select_proxy(
        "", test_url=TEST_HTTPS_URL, log=auto_logs.append,
        hosts=("127.0.0.1",), ports=(fake_port, proxy_b_port, proxy_a_port),
        direct_probe=lambda: False)
    if got != (want_b, "auto"):
        raise AssertionError("%s: 直连失败后未返回自动探测结果：%r" % (label, got))
    if not any("直连失败，正在自动检测本地 HTTP 代理" in line
               for line in auto_logs):
        raise AssertionError("%s: 未记录直连失败提示：%r" % (label, auto_logs))
    if not any("已自动检测到 HTTP 代理 %s" % want_b in line
               for line in auto_logs):
        raise AssertionError("%s: 未记录自动检测到代理：%r" % (label, auto_logs))

    # 7) 直连失败且无可用代理 → (None, "none")
    got = mod.auto_select_proxy(
        "", test_url=TEST_HTTPS_URL, log=lambda *_: None,
        hosts=("127.0.0.1",), ports=(fake_port,), direct_probe=lambda: False)
    if got != (None, "none"):
        raise AssertionError("%s: 无可用代理应返回 (None, none)：%r" % (label, got))

    # 8) direct_probe 抛异常按直连失败处理，仍能走扫描
    def raising_probe():
        raise RuntimeError("boom")

    got = mod.auto_select_proxy(
        "", test_url=TEST_HTTPS_URL, log=lambda *_: None,
        hosts=("127.0.0.1",), ports=(proxy_a_port,),
        direct_probe=raising_probe)
    if got != ("http://127.0.0.1:%d" % proxy_a_port, "auto"):
        raise AssertionError("%s: direct_probe 异常未按直连失败处理：%r"
                             % (label, got))
    return "常量/probe/detect/manual/direct/auto/none 全部通过"


def main():
    for path in (ANDROID_FR, TOOLS_FR):
        if not path.is_file():
            print("FAIL 缺少 %s" % path)
            return 1
    servers = []
    try:
        srv_a, port_a = _start_server(_ProxyStubHandler)
        servers.append(srv_a)
        srv_b, port_b = _start_server(_ProxyStubHandler)
        servers.append(srv_b)
        srv_fake, port_fake = _start_server(_FakeTcpHandler)
        servers.append(srv_fake)

        android_mod = _load_module("gf_verify_auto_proxy_android", ANDROID_FR)
        tools_mod = _load_module("gf_verify_auto_proxy_tools", TOOLS_FR)

        checks = [
            ("android fetch_resources 自动代理探测",
             lambda: check_module("android", android_mod, port_fake,
                                  port_a, port_b)),
            ("tools fetch_resources 自动代理探测",
             lambda: check_module("tools", tools_mod, port_fake,
                                  port_a, port_b)),
        ]
        failed = 0
        for name, fn in checks:
            try:
                detail = fn()
                print("PASS %s | %s" % (name, detail))
            except Exception as exc:  # noqa: BLE001
                print("FAIL %s | %s" % (name, exc))
                failed += 1
        print("---- 结果：%d PASS, %d FAIL ----" % (len(checks) - failed, failed))
        return 0 if failed == 0 else 1
    finally:
        for srv in servers:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:  # noqa: BLE001
                pass


if __name__ == "__main__":
    sys.exit(main())
