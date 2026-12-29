"""Offline connection-boundary fixtures shared by the Android update and regression gates."""
import hashlib
import io
import json
import os
import socket
import ssl
import tempfile
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch


ORIGIN = 'https://origin.test/update'
PROXY = 'http://127.0.0.1:12001'
PROXY_PEER = ('127.0.0.1', 12001)
ORIGIN_IP = '8.8.8.8'
ASSET_IP = '1.1.1.1'
TUNNEL = b'HTTP/1.1 200 Connection established\r\n\r\n'


def _eq(actual, expected, label):
    if actual != expected:
        raise AssertionError(f'{label}: expected {expected!r}, got {actual!r}')


def _response(body, status='200 OK', headers=''):
    return (f'HTTP/1.1 {status}\r\n{headers}Content-Length: {len(body)}\r\n\r\n'.encode('ascii')
            + body)


def _redirect(url):
    return _response(b'', '302 Found', f'Location: {url}\r\n')


class _OfflineNetwork:
    def __init__(self):
        self.dns = []
        self.peers = []
        self.wire = []
        self.tls = []
        self.replies = []

    def resolve(self, host, port, *args, **kwargs):
        self.dns.append(host)
        answers = {
            'origin.test': (ORIGIN_IP,), 'assets.test': (ASSET_IP,),
            'printer.local': ('192.168.1.9',), 'mixed.test': (ORIGIN_IP, '10.0.0.1'),
            'reserved.test': ('192.0.2.1',), 'fake.test': ('198.18.3.226',),
            'fake_mixed.test': ('198.18.3.226', '10.0.0.1'),
            'empty.test': (),
        }
        if host not in answers:
            raise socket.gaierror('synthetic DNS failure')
        return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', (ip, port))
                for ip in answers[host]]

    def new_socket(self, *_args, **_kwargs):
        network = self

        class OfflineSocket:
            def connect(self, peer):
                network.peers.append(peer)

            def settimeout(self, timeout):
                pass

            def setsockopt(self, *_args):
                pass

            def sendall(self, data):
                network.wire.append(data)

            def makefile(self, *_args, **_kwargs):
                if not network.replies:
                    raise AssertionError(f'unexpected HTTP request: {network.wire!r}')
                return io.BytesIO(network.replies.pop(0))

            def close(self):
                pass

        return OfflineSocket()

    def create_connection(self, peer, *_args, **_kwargs):
        sock = self.new_socket()
        sock.connect(peer)
        return sock

    def wrap(self, context, sock, *, server_hostname):
        _eq((context.check_hostname, context.verify_mode), (True, ssl.CERT_REQUIRED),
            'TLS verifies certificate and hostname')
        self.tls.append(server_hostname)
        return sock

    def reply(self, *responses, proxy=None):
        for response in responses:
            if proxy:
                self.replies.append(TUNNEL)
            self.replies.append(response)

    def verify(self, destinations, requests, tls, proxy=None):
        expected_wire = []
        for (ip, port), request in zip(destinations, requests, strict=True):
            if proxy:
                authority = f'{ip}:{port}'
                expected_wire.append(f'CONNECT {authority} HTTP/1.1\r\nHost: {authority}\r\n\r\n'.encode('ascii'))
            expected_wire.append(request)
        _eq(self.peers, [PROXY_PEER] * len(destinations) if proxy else destinations,
            'socket peers must be validated IPs or the selected proxy')
        _eq(len(self.wire), len(expected_wire), 'no additional tunnel or request')
        for actual, expected in zip(self.wire, expected_wire, strict=True):
            if expected.startswith(b'CONNECT '):
                _eq(actual, expected, 'proxy tunnel pins the numeric authority')
            else:
                path, host, range_ = expected.split(b' ', 2)
                _eq(actual.split(b'\r\n', 1)[0], b'GET ' + path + b' HTTP/1.1', 'origin-form request')
                _eq(b'Host: ' + host + b'\r\n' in actual, True, 'HTTP Host keeps origin authority')
                if range_:
                    _eq(b'Range: ' + range_ + b'\r\n' in actual, True, 'Range survives redirect')
        _eq(self.tls, tls, 'TLS/SNI keeps URL hostname on every HTTPS hop')
        _eq(self.replies, [], 'all planned responses consumed')


@contextmanager
def _offline(*, no_proxy='*', ambient=True):
    network = _OfflineNetwork()
    proxy_env = {'http': 'http://127.0.0.1:12002', 'https': 'http://127.0.0.1:12002',
                 'no': no_proxy} if ambient else {}
    # Preserve stdlib HTTP parsing and TLS context construction. Only DNS, socket IO
    # and the handshake are replaced; direct connects can never touch the network.
    with (patch.object(socket, 'getaddrinfo', network.resolve),
          patch.object(socket, 'socket', network.new_socket),
          patch.object(socket, 'create_connection', network.create_connection),
          patch.object(ssl.SSLContext, 'wrap_socket', lambda context, *a, **kw: network.wrap(context, *a, **kw)),
          patch.object(urllib.request, 'getproxies', return_value=proxy_env) as getproxies,
          patch.dict(os.environ, {'no_proxy': no_proxy})):
        yield network, getproxies


def check_connections(mod, temp_root):
    """Exercise the actual update check and partial download, not a stubbed opener."""
    errors = []
    for proxy in (None, PROXY):
        # Two default probe/read chains with no proxy; one read chain for a manual proxy.
        # no_proxy='*' must not bypass the manual proxy, and environment proxy config
        # for automatic mode must not redirect the direct probe to the ambient proxy.
        with _offline(no_proxy='*' if proxy else 'never.test') as (net, ambient):
            payload = b'fixture APK bytes'
            sha = hashlib.sha256(payload).hexdigest()
            latest = json.dumps({'versionCode': 4, 'versionName': '0.2.2', 'size': len(payload),
                                 'sha256': sha, 'apk': mod.APK_NAME}).encode('utf-8')
            reads = 1 if proxy else 2
            for _ in range(reads):
                net.reply(_redirect('/via'), _redirect('https://assets.test:8443/latest.json'),
                          _response(latest), proxy=proxy)
            result = json.loads(mod.check(ORIGIN, '', 3, proxy or ''))
            try:
                net.verify([(ORIGIN_IP, 443), (ORIGIN_IP, 443), (ASSET_IP, 8443)] * reads,
                           [b'/update/latest.json origin.test ', b'/via origin.test ',
                            b'/latest.json assets.test:8443 '] * reads,
                           ['origin.test', 'origin.test', 'assets.test'] * reads, proxy)
            except AssertionError as exc:
                errors.append(f'{"manual" if proxy else "direct"}: {exc}')
                continue
            _eq((result.get('ok'), result.get('proxyUsed'), result.get('proxyAuto')),
                (True, proxy or '', False), 'check transport mode')
            _eq(net.dns, ['origin.test'] + ['origin.test', 'origin.test', 'assets.test'] * reads,
                'one resolution per actual hop (plus base validation)')
            ambient.assert_not_called()

        with _offline() as (net, ambient), tempfile.TemporaryDirectory(dir=temp_root) as folder:
            dest = Path(folder)
            (dest / (mod.APK_NAME + '.part')).write_bytes(payload[:3])
            if not proxy:
                net.reply(_response(latest))  # direct probe only; no Range here
            net.reply(_redirect('https://assets.test:8443/update.apk'),
                      _response(payload[3:], '206 Partial Content',
                                f'Content-Range: bytes 3-{len(payload) - 1}/{len(payload)}\r\n'),
                      proxy=proxy)
            result = json.loads(mod.download(ORIGIN, dest, len(payload), sha, proxy or ''))
            prefix = [] if proxy else [b'/update/latest.json origin.test ']
            net.verify([(ORIGIN_IP, 443)] * (2 - bool(proxy)) + [(ASSET_IP, 8443)],
                       prefix + [b'/update/app-debug.apk origin.test bytes=3-',
                                 b'/update.apk assets.test:8443 bytes=3-'],
                       ['origin.test'] * (2 - bool(proxy)) + ['assets.test'], proxy)
            _eq((result.get('ok'), result.get('proxyUsed')), (True, proxy or ''), 'download transport mode')
            _eq((dest / mod.APK_NAME).read_bytes(), payload, '206 only appends the missing suffix')
            _eq((dest / (mod.APK_NAME + '.part')).exists(), False, 'verified file replaces .part')
            ambient.assert_not_called()
    if errors:
        raise AssertionError('; '.join(errors))


def _expect_rejection(mod, url, proxy, diagnostic, *, http_error=False):
    try:
        with mod.open_public_url(url, proxy):
            pass
    except urllib.error.HTTPError as exc:
        with exc:
            if not http_error or exc.code != 302 or diagnostic not in str(exc):
                raise AssertionError(f'unexpected HTTP rejection for {url}: {exc}') from exc
    except ValueError as exc:
        if http_error or diagnostic not in str(exc):
            raise AssertionError(f'unexpected URL rejection for {url}: {exc}') from exc
    else:
        raise AssertionError(f'update target was accepted: {url}')


def check_rejected_hops(mod):
    rejects = (
        ('https://127.0.0.1/x', '环回/私有/保留'),
        ('https://localhost:10080/x', 'localhost'),
        ('https://printer.local/x', '环回/私有/保留'),
        ('https://mixed.test/x', '环回/私有/保留'),
        ('https://reserved.test/x', '环回/私有/保留'),
        ('https://198.18.3.226/x', '环回/私有/保留'),
        ('https://unresolved.test/x', '无法解析'),
        ('https://empty.test/x', '无法解析'),
    )
    for proxy in (None, PROXY):
        with _offline(ambient=False, no_proxy='never.test') as (net, ambient):
            for url, diagnostic in (*rejects, ('file:///etc/passwd', 'http/https')):
                _expect_rejection(mod, url, proxy, diagnostic)
            _eq((net.peers, net.wire), ([], []), 'unsafe first hop must not open any socket')
            ambient.assert_not_called()

        https_hops = [(url, diagnostic, False) for url, diagnostic in rejects]
        https_hops.append(('http://assets.test/x', '不允许从 HTTPS 重定向到 HTTP', True))
        # Exercise the original HTTP redirect negatives without letting the TLS
        # downgrade check mask the destination check; file: is rejected by urllib.
        http_hops = [(url.replace('https:', 'http:', 1), diagnostic, False)
                     for url, diagnostic in rejects[:3]]
        http_hops.append(('file:///etc/passwd', 'not allowed', True))
        for start, port, tls, hops in ((ORIGIN, 443, ['origin.test'] * 2, https_hops),
                                       ('http://origin.test/update', 80, [], http_hops)):
            for url, diagnostic, http_error in hops:
                with _offline(ambient=False, no_proxy='never.test') as (net, ambient):
                    net.reply(_redirect('/via'), _redirect(url), proxy=proxy)
                    _expect_rejection(mod, start, proxy, diagnostic, http_error=http_error)
                    net.verify([(ORIGIN_IP, port)] * 2, [b'/update origin.test ', b'/via origin.test '],
                               tls, proxy)
                    ambient.assert_not_called()

    # fake-ip TUN: a domain resolving into the proxy's fake-ip pool is allowed,
    # connects only to fake-ip addresses, and keeps the original Host/TLS name.
    for proxy in (None, PROXY):
        for host in ('fake.test', 'fake_mixed.test'):
            with _offline(ambient=False, no_proxy='never.test') as (net, ambient):
                net.reply(_response(b'ok'), proxy=proxy)
                with mod.open_public_url(f'https://{host}/x', proxy) as resp:
                    _eq(resp.read(), b'ok', 'fake-ip domain accepted')
                net.verify([('198.18.3.226', 443)], [f'/x {host} '.encode()],
                           [host], proxy)
                ambient.assert_not_called()
    with _offline(ambient=False, no_proxy='never.test') as (net, ambient):
        net.reply(_redirect('https://fake.test/final'), _response(b'ok'))
        with mod.open_public_url(ORIGIN) as resp:
            _eq(resp.read(), b'ok', 'redirect to fake-ip domain accepted')
        net.verify([(ORIGIN_IP, 443), ('198.18.3.226', 443)],
                   [b'/update origin.test ', b'/final fake.test '],
                   ['origin.test', 'fake.test'])
        ambient.assert_not_called()

    # If the proxy refuses numeric CONNECT, do not try an origin hostname or switch to direct.
    with _offline(no_proxy='never.test') as (net, ambient):
        net.replies.append(_response(b'', '403 Forbidden'))
        try:
            with mod.open_public_url(ORIGIN, PROXY):
                pass
        except urllib.error.URLError as exc:
            if not isinstance(exc.reason, OSError) or 'CONNECT（403）' not in str(exc.reason):
                raise AssertionError(f'expected refusal of numeric CONNECT, got {exc}') from exc
        else:
            raise AssertionError('refused proxy CONNECT was accepted')
        _eq(net.peers, [PROXY_PEER], 'failed proxy cannot change channel')
        _eq(net.wire, [b'CONNECT 8.8.8.8:443 HTTP/1.1\r\nHost: 8.8.8.8:443\r\n\r\n'],
            'no hostname CONNECT or origin request after tunnel refusal')
        _eq((net.tls, net.replies), ([], []), 'no handshake after tunnel refusal')
        ambient.assert_not_called()
