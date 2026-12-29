"""Argument-only helper for historical diagnostics through an adb-forwarded port."""
import argparse
import ipaddress

LIVE_REQUIRED = '需要显式在线授权（--live HOST:PORT），未运行'


def parse_live_probe(argv, allowed):
    if not argv or argv[0] != '--live':
        print(LIVE_REQUIRED)
        raise SystemExit(2)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', required=True, metavar='HOST:PORT')
    parser.add_argument('path')
    parser.add_argument('body', nargs='?', default='{}')
    args = parser.parse_args(argv)
    if args.path not in allowed:
        raise SystemExit('path not allowed: %r' % args.path)
    raw_host, sep, raw_port = args.live.rpartition(':')
    try:
        if raw_host.startswith('[') and raw_host.endswith(']'):
            raw_host = raw_host[1:-1]
        host = ipaddress.ip_address(raw_host)
        port = int(raw_port)
        if not sep or not host.is_loopback or not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        parser.error('--live 仅接受 adb forward 的回环 IP 字面量及端口，不接受宿主服务或外部目标')
    return str(host), port, args.path, args.body
