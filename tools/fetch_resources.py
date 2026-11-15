#!/usr/bin/env python3
"""从 GitHub Releases 下载资源分卷，校验后流式解压到 android3060/。

为什么要它：仓库里 11GB 的资源不可能塞进 app 本体，所以打进 GitHub Releases
分卷，由服务端按需拉下来落地。

分卷约定（与 dist/ 目录一致）：
    res-android3060-part-aa .. -af    每卷 < 1.9GB（GitHub 单文件上限 2GB）
    SHA256SUMS.txt                    每卷一行，格式 "<sha256> *<文件名>"

解压是流式的：把分卷按序拼成一个只读流交给 tarfile，不落地中间 tar，
省掉一份 11GB 的临时文件。归档成员逐个校验后手写落地，不使用
tarfile.extract（该接口在旧版本有路径穿越问题）。

安全约束（硬性）：
  * 只允许 http / https；
  * 发请求前解析 host，任一地址落在环回/私有/链路本地/保留/组播段就拒绝；
  * 每一跳重定向都重新校验，防止被 302 到内网；
  * SHA256SUMS.txt 来自远端、属于不可信输入，其中的文件名只允许纯文件名；
    归档成员同样只允许落在目标目录内部。

两条例外，都不削弱防 SSRF 的意图：
  * host 直接写 IP 字面量时照原规则判定 —— 手写内网地址没有借口；
  * host 是域名、解析结果落在**代理 fake-ip 池**时放行。那是代理软件 TUN 模式
    接管 DNS 的标记（真连接由 VPN 层按 SNI 还原），本地根本看不到真实地址；
    死守本地解析只会在开着代理的用户身上误杀（`github.com -> 198.18.3.226`）。
    该段没有任何真实主机，未装代理时不可路由，不构成 SSRF 通路。

用法：
    python -I tools/fetch_resources.py \\
        --base-url https://github.com/<owner>/<repo>/releases/download/res-v1 \\
        --dest server/data/cdn/android3060 \\
        --proxy http://127.0.0.1:7890

    --only res-android3060-part-aa   只下指定分卷（调试用）
    --allow-local                    放行 127.0.0.1（仅本机自测）
    --proxy                          HTTP 代理；国内直连 GitHub TLS 会被阻断
"""

import argparse
import hashlib
import io
import ipaddress
import os
import socket
import sys
import tarfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

CHUNK = 1 << 20
SUMS_NAME = "SHA256SUMS.txt"

# 代理软件 TUN 模式下的 fake-ip 池：域名被回一个假地址，真实连接由 VPN 层
# 按 TLS SNI 还原。Clash / mihomo 默认 198.18.0.1/16 + fdfe:dcba:9876::/126，
# Surge 用 198.18.0.0/15，这里取并集。这段地址在本机没有真实主机
# （没装代理时直接不可路由），所以放行它不构成 SSRF 通路。
FAKE_IP_NETS = (
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("fdfe:dcba:9876::/48"),
)

# 显式列出不该访问的网段。不用 ip.is_private / is_loopback 那一组属性：
# 它们的语义随 Python 版本漂移（3.11 把 100.64.0.0/10 算 private，3.13 起
# 改成 False），而手机里嵌的是 3.11、宿主是 3.14 —— 同一份安全判定不能
# 在两端给出不同答案。表按 IANA special-purpose registry 列。
BLOCKED_NETS = (
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.0.0.0/24"),
    ipaddress.ip_network("192.0.2.0/24"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("198.51.100.0/24"),
    ipaddress.ip_network("203.0.113.0/24"),
    ipaddress.ip_network("224.0.0.0/4"),
    ipaddress.ip_network("240.0.0.0/4"),
    ipaddress.ip_network("::/128"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("::ffff:0:0/96"),
    ipaddress.ip_network("64:ff9b::/96"),
    ipaddress.ip_network("100::/64"),
    ipaddress.ip_network("2001:db8::/32"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("ff00::/8"),
)


def is_public(ip):
    """能不能当公网目标。fake-ip 不在此列（调用方先一步特判放行）。"""
    return not any(ip in net for net in BLOCKED_NETS)

# 连接被掐断时 SSL read 不一定报错（表现为永久阻塞），所以每卷断点续传，
# 单卷最多重试 RETRIES 轮；READ_TIMEOUT 是单次 socket 读的静默上限。
RETRIES = 6
READ_TIMEOUT = 45
socket.setdefaulttimeout(READ_TIMEOUT)


def validate_url(url, allow_local=False, via_proxy=False):
    """只放行公网 http(s)。不合规直接 SystemExit。

    via_proxy 为真表示这次请求走显式 HTTP 代理，目标域名由代理端解析，
    本地 DNS 结果说明不了任何事，所以跳过本地判定（写死的 IP 字面量照旧拦）。
    """
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise SystemExit("只允许 http/https，收到：%s" % url)
    host = parsed.hostname
    if not host:
        raise SystemExit("URL 没有主机名：%s" % url)
    if allow_local and host in ("127.0.0.1", "localhost", "::1"):
        return url

    literal = _as_ip(host)
    if literal is not None:
        _reject_private(literal, host, text=host, literal=True)
        return url
    if via_proxy:
        return url

    try:
        infos = socket.getaddrinfo(host, None)
    except OSError as exc:
        raise SystemExit("解析主机失败 %s：%s" % (host, exc))
    parsed_addrs = []
    for info in infos:
        addr = info[4][0]
        ip = _as_ip(addr)
        if ip is None:
            continue
        if is_fake_ip(ip):
            # 出现 fake-ip 就说明本地 DNS 被代理接管了，同一次解析的其余
            # 结果同样不可信；真假交给代理端判断。
            return url
        parsed_addrs.append((ip, addr))
    for ip, addr in parsed_addrs:
        _reject_private(ip, host, text="%s -> %s" % (host, addr))
    return url


def _as_ip(text):
    try:
        return ipaddress.ip_address(text.split("%")[0])
    except ValueError:
        return None


def _reject_private(ip, host, text=None, literal=False):
    if is_public(ip):
        return
    detail = text or "%s -> %s" % (host, ip)
    if literal and is_fake_ip(ip):
        raise SystemExit(
            "拒绝环回/私有/保留地址：%s\n"
            "  这是代理软件（Clash / Surge / 加速器）的 fake-ip 段，"
            "不能直接当服务器地址用。\n"
            "  请把源地址写成域名（如 https://github.com/...），"
            "让代理自己还原真实地址。" % detail)
    raise SystemExit(
        "拒绝环回/私有/保留地址：%s\n"
        "  如果你开着代理 / 加速器，是它的 fake-ip 把域名指到了假地址。\n"
        "  两个办法：用 --proxy 指定代理；"
        "或者在代理里把 %s 设为真实解析（fake-ip-filter）。" % (detail, host))


def is_fake_ip(ip):
    """是不是代理软件 TUN 模式的 fake-ip 应答地址。"""
    return any(ip in net for net in FAKE_IP_NETS)


def normalize_proxy(proxy):
    """把 "host:port" / "http://host:port" 归一成 http://host:port；空返回 None。

    代理是通道不是被抓取的目标，所以不套用 validate_url 的内网拦截。
    """
    if proxy is None:
        return None
    text = str(proxy).strip()
    if not text:
        return None
    parsed = urllib.parse.urlparse(text if "://" in text else "http://" + text)
    if parsed.scheme != "http":
        raise SystemExit("代理只支持 http://，收到：%s" % proxy)
    if not parsed.hostname or not parsed.port:
        raise SystemExit("代理需要 host:port，收到：%s" % proxy)
    return "http://%s:%d" % (parsed.hostname, parsed.port)


def safe_name(name):
    """校验纯文件名（SHA256SUMS 里的一行）。"""
    if not name or name in (".", "..") or "/" in name or "\\" in name:
        raise SystemExit("非法文件名：%r" % name)
    return name


def safe_under(root, rel):
    """把归档内相对路径解析成绝对路径，并确保没有跑出 root。"""
    rel = rel.replace("\\", "/")
    if rel.startswith("/"):
        raise SystemExit("归档里有绝对路径：%s" % rel)
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if not parts:
        raise SystemExit("归档里有空成员名")
    if any(p == ".." for p in parts):
        raise SystemExit("归档里有上跳路径：%s" % rel)
    root_abs = Path(root).resolve()
    target = root_abs.joinpath(*parts).resolve()
    if not target.is_relative_to(root_abs):
        raise SystemExit("归档成员逃出目标目录：%s" % rel)
    return target


class SafeRedirect(urllib.request.HTTPRedirectHandler):
    """GitHub Releases 会 302 到 objects.githubusercontent.com，每一跳都要复验。"""

    def __init__(self, allow_local, via_proxy=False):
        self.allow_local = allow_local
        self.via_proxy = via_proxy

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_url(newurl, self.allow_local, self.via_proxy)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_url(url, allow_local=False, proxy=None, headers=None):
    via_proxy = bool(proxy)
    validate_url(url, allow_local, via_proxy)
    handlers = [SafeRedirect(allow_local, via_proxy)]
    if proxy:
        handlers.append(urllib.request.ProxyHandler(
            {"http": proxy, "https": proxy}))
    opener = urllib.request.build_opener(*handlers)
    hdrs = {"User-Agent": "gfserver-fetch/1"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    return opener.open(req, timeout=READ_TIMEOUT)


def fetch_text(url, allow_local, proxy=None):
    with open_url(url, allow_local, proxy) as resp:
        return resp.read().decode("utf-8", "replace")


def probe_size(url, allow_local, proxy):
    """用 Range: bytes=0-0 探分卷总长（GitHub 支持 206）。拿不到返回 0。"""
    try:
        with open_url(url, allow_local, proxy, {"Range": "bytes=0-0"}) as resp:
            content_range = resp.headers.get("Content-Range") or ""
            if "/" in content_range:
                tail = content_range.rsplit("/", 1)[1].strip()
                if tail.isdigit():
                    return int(tail)
            return int(resp.headers.get("Content-Length") or 0)
    except Exception:  # noqa: BLE001 - 探测失败不影响主流程
        return 0


def stream_to(url, fh, allow_local, label, proxy=None,
              start=0, expect_total=0):
    """把 url 的内容写进已打开的文件句柄。本函数不接触任何路径。

    start > 0 时发 Range 请求续传；服务端回 200（不认 Range）就截断重写。
    """
    headers = {}
    if start > 0:
        headers["Range"] = "bytes=%d-" % start
    with open_url(url, allow_local, proxy, headers) as resp:
        if start > 0 and resp.getcode() != 206:
            sys.stdout.write("\n  %s 服务端不支持 Range（HTTP %s），从头重下\n"
                             % (label, resp.getcode()))
            fh.seek(0)
            fh.truncate()
            start = 0
        length = int(resp.headers.get("Content-Length") or 0)
        total = expect_total or (length + start)
        done = start
        while True:
            chunk = resp.read(CHUNK)
            if not chunk:
                break
            fh.write(chunk)
            done += len(chunk)
            if total:
                sys.stdout.write("\r  %-32s %6.1f%%  %.0f/%.0f MB"
                                 % (label, done * 100.0 / total,
                                    done / 1048576.0, total / 1048576.0))
            else:
                sys.stdout.write("\r  %-32s %.0f MB" % (label, done / 1048576.0))
            sys.stdout.flush()
    sys.stdout.write("\n")
    return done


def download_part(url, part_path, tmp_path, expect_size, expect_sha,
                  allow_local, proxy):
    """下载一卷并校验。断点续传，单卷最多 RETRIES 轮，成功后改名为正式文件。"""
    label = part_path.name
    for attempt in range(1, RETRIES + 1):
        have = tmp_path.stat().st_size if tmp_path.is_file() else 0
        if expect_size and have > expect_size:
            tmp_path.unlink()
            have = 0
        if expect_size and have == expect_size:
            if sha256_file(tmp_path) == expect_sha:
                tmp_path.replace(part_path)
                return True
            print("  %s 已有分卷校验不符，重下" % label)
            tmp_path.unlink()
            have = 0
        if have:
            print("  %s 续传，从 %.0f MB 起（第 %d/%d 轮）"
                  % (label, have / 1048576.0, attempt, RETRIES))
        try:
            with tmp_path.open("r+b" if have else "wb") as fh:
                fh.seek(have)
                stream_to(url, fh, allow_local, label, proxy,
                          start=have, expect_total=expect_size)
        except Exception as exc:  # noqa: BLE001 - 网络异常一律重试
            print("  %s 第 %d/%d 轮中断：%s" % (label, attempt, RETRIES, exc))
            if attempt == RETRIES:
                raise
            time.sleep(min(20, 3 * attempt))
            continue

        size = tmp_path.stat().st_size
        if expect_size and size != expect_size:
            print("  %s 只到 %d / %d 字节，下一轮续传" % (label, size, expect_size))
            if attempt == RETRIES:
                raise SystemExit("下载不完整：%s（%d/%d）"
                                 % (label, size, expect_size))
            continue

        got = sha256_file(tmp_path)
        if got != expect_sha:
            print("  %s sha256 不符，删掉重下\n    期望 %s\n    实际 %s"
                  % (label, expect_sha, got))
            tmp_path.unlink()
            if attempt == RETRIES:
                raise SystemExit("校验失败：%s" % label)
            continue

        tmp_path.replace(part_path)
        return True
    return False


def sha256_file(path):
    d = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(CHUNK), b""):
            d.update(chunk)
    return d.hexdigest()


def parse_sums(text):
    """解析 "sha256 *name" / "sha256  name" 两种写法。"""
    sums = {}
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        digest = parts[0].lower()
        name = parts[-1]
        if name.startswith("*"):
            name = name[1:]
        sums[name] = digest
    return sums


class ConcatReader(io.RawIOBase):
    """把多个分卷按顺序暴露成一个只读流，供 tarfile 流式读取。"""

    def __init__(self, paths):
        self._paths = list(paths)
        self._idx = 0
        self._fp = None

    def readable(self):
        return True

    def _open_next(self):
        if self._idx >= len(self._paths):
            return False
        self._fp = Path(self._paths[self._idx]).open("rb")
        return True

    def readinto(self, buf):
        while True:
            if self._fp is None and not self._open_next():
                return 0
            n = self._fp.readinto(buf)
            if n:
                return n
            self._fp.close()
            self._fp = None
            self._idx += 1

    def close(self):
        if self._fp is not None:
            self._fp.close()
            self._fp = None
        super().close()


def extract_into(tar, dest_root):
    """逐个成员校验后手写落地；跳过链接与设备节点。"""
    dest_abs = Path(dest_root).resolve()
    count = 0
    total = 0
    for member in tar:
        target = safe_under(dest_abs, member.name)
        if member.isdir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        if not member.isfile():
            print("  跳过非普通文件：%s" % member.name)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        src = tar.extractfile(member)
        if src is None:
            continue
        with src, target.open("wb") as out:
            while True:
                chunk = src.read(CHUNK)
                if not chunk:
                    break
                out.write(chunk)
        count += 1
        total += member.size
    return count, total


def main():
    ap = argparse.ArgumentParser(description="下载并解压 GitHub Releases 资源分卷")
    ap.add_argument("--base-url", required=True,
                    help="放分卷的目录 URL，末尾不加斜杠")
    ap.add_argument("--dest", required=True, help="解压目标目录（android3060）")
    ap.add_argument("--only", default="", help="逗号分隔，只处理这些分卷")
    ap.add_argument("--allow-local", action="store_true",
                    help="放行 127.0.0.1（仅本机自测）")
    ap.add_argument("--keep-parts", action="store_true", help="解压后保留分卷")
    ap.add_argument("--prefix", default="res-android3060-part-")
    ap.add_argument("--proxy", default="", help="HTTP 代理，如 http://127.0.0.1:7890")
    args = ap.parse_args()

    base = args.base_url.rstrip("/")
    proxy_url = normalize_proxy(args.proxy)
    dest = Path(args.dest).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    work = (dest.parent / (dest.name + ".dl")).resolve()
    work.mkdir(parents=True, exist_ok=True)

    print("源   %s" % base)
    print("目标 %s" % dest)
    print("缓存 %s" % work)
    print("代理 %s" % (proxy_url or "（直连）"))

    only = [s.strip() for s in args.only.split(",") if s.strip()]

    print("\n[1/4] 取 SHA256SUMS.txt")
    sums = parse_sums(fetch_text("%s/%s" % (base, SUMS_NAME), args.allow_local,
                                 proxy_url))
    if not sums:
        raise SystemExit("SHA256SUMS.txt 是空的")
    print("      解析到 %d 条" % len(sums))

    wanted = sorted(n for n in sums if n.startswith(args.prefix))
    if only:
        wanted = [n for n in wanted if n in only]
    if not wanted:
        raise SystemExit("没有可下载的分卷（前缀 %s）" % args.prefix)
    print("      待下载 %d 卷" % len(wanted))

    print("\n[2/4] 逐卷下载并校验")
    local_parts = []
    for i, name in enumerate(wanted, 1):
        safe_name(name)
        expect = sums[name]
        part_path = safe_under(work, name)
        tmp_path = safe_under(work, name + ".part")

        if part_path.is_file() and sha256_file(part_path) == expect:
            print("  [%d/%d] %-32s 已存在且校验通过，跳过" % (i, len(wanted), name))
            local_parts.append(part_path)
            continue

        url = "%s/%s" % (base, urllib.parse.quote(name))
        size = probe_size(url, args.allow_local, proxy_url)
        if size:
            print("  [%d/%d] %-32s 共 %.0f MB"
                  % (i, len(wanted), name, size / 1048576.0))
        download_part(url, part_path, tmp_path, size, expect,
                      args.allow_local, proxy_url)
        print("  [%d/%d] %-32s sha256 OK" % (i, len(wanted), name))
        local_parts.append(part_path)

    print("\n[3/4] 流式解压到 %s" % dest)
    reader = ConcatReader(str(p) for p in local_parts)
    with tarfile.open(fileobj=io.BufferedReader(reader), mode="r|") as tf:
        count, total = extract_into(tf, dest)
    print("      落地 %d 个文件，%.3f GB" % (count, total / 1073741824.0))

    if not args.keep_parts:
        print("\n[4/4] 清理分卷")
        for p in local_parts:
            p.unlink(missing_ok=True)
        try:
            work.rmdir()
        except OSError:
            pass
    else:
        print("\n[4/4] 保留分卷在 %s" % work)

    print("\n完成。下一步：python tools/verify_device_parity.py --device-ls <真机 ls 输出>")
    return 0


if __name__ == "__main__":
    sys.exit(main())
