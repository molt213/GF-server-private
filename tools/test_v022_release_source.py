"""Offline regression for the release CLI; run from the repository with python -I -B."""
import hashlib
import json
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack, contextmanager, redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch


ROOT = Path('D:/claude/gf/gfserver')
REPO = 'fixture/release'
TAG = 'v0.2.2'
APK = 'app-debug.apk'
CURRENT = b'4 0.2.2\n'
OLD = b'3 0.2.1\n'
_offline = False


class ExternalAccessForbidden(BaseException):
    """Stop even if the release CLI would catch an ordinary exception."""


def _deny_external(event, _args):
    if _offline and (event.startswith(('socket.', 'subprocess.', 'os.startfile'))
                     or event in {'os.system', 'os.exec', 'os.posix_spawn', 'os.spawn',
                                  'os.fork', 'os.forkpty', 'urllib.Request'}):
        raise ExternalAccessForbidden(event)


sys.addaudithook(_deny_external)


@contextmanager
def _fixture():
    global _offline
    if not (sys.flags.isolated and sys.dont_write_bytecode and Path.cwd() == ROOT):
        raise RuntimeError('从固定仓库根使用 python -I -B 运行')
    temp = ROOT / '.tmp'
    info = temp.lstat()
    if (not stat.S_ISDIR(info.st_mode)
            or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise RuntimeError('仓库 .tmp 必须是普通目录')
    _offline = True
    try:
        fixture = tempfile.TemporaryDirectory(dir=temp, prefix='v022-release-source-')
        try:
            yield Path(fixture.name)
        finally:
            fixture.cleanup()
    finally:
        _offline = False


def _asset_digest(data):
    return hashlib.sha256(data).hexdigest()


def _synthetic_apk_version(stream):
    # Only replace decoding of the APK manifest; the CLI compares this result itself.
    stream.seek(0)
    code, name = stream.read(64).decode('ascii').split()
    return int(code), name


class ReleaseSourceTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = stack.enter_context(_fixture())
        stack.enter_context(patch.object(sys, 'path', [str(ROOT / 'tools'), *sys.path]))
        import verify_release_assets as release

        self.release = release
        local = {name: [root / path.relative_to(ROOT) for path in paths]
                 for name, paths in release.LOCAL_SOURCES.items()}
        self.legacy = root / '.tmp' / 'relfix' / APK
        self.built = root / 'android-server/app/build/outputs/apk/debug' / APK
        self.candidate = root / '.tmp' / 'v022-candidate' / APK
        self.candidate.parent.mkdir(parents=True)
        self.legacy.parent.mkdir()
        self.built.parent.mkdir(parents=True)
        self.legacy.write_bytes(OLD)
        self.built.write_bytes(CURRENT)

        gradle = root / 'build.gradle'
        gradle.write_text('android {\n defaultConfig {\n versionCode 4\n'
                          ' versionName "0.2.2"\n }\n}\n', encoding='utf-8')
        bodies = {APK: CURRENT, 'gf_cn_506_local.apk': b'fixture client',
                  'GFSaveExport.exe': b'fixture export'}
        for name in ('gf_cn_506_local.apk', 'GFSaveExport.exe'):
            local[name][0].parent.mkdir(parents=True, exist_ok=True)
            local[name][0].write_bytes(bodies[name])
        bodies['latest.json'] = json.dumps(dict(apk=APK, size=len(CURRENT),
                                               sha256=_asset_digest(CURRENT),
                                               versionCode=4, versionName='0.2.2')).encode('utf-8')
        bodies['SHA256SUMS.txt'] = ''.join(f'{_asset_digest(data)}  {name}\n'
                                          for name, data in bodies.items()).encode('utf-8')
        assets = [dict(id=name, name=name, size=len(data), digest='sha256:' + _asset_digest(data))
                  for name, data in bodies.items()]
        metadata = json.dumps(dict(id=1, tag_name=TAG, assets=assets)).encode('utf-8')
        release_request = [f'repos/{REPO}/releases/tags/{TAG}']
        asset_requests = [['-H', 'Accept: application/octet-stream',
                           f'repos/{REPO}/releases/assets/{name}']
                          for name in ('SHA256SUMS.txt', 'latest.json', APK)]
        self.expected_requests = [release_request, *asset_requests]
        self.requests = []

        def gh_api(args, stdout=subprocess.PIPE):
            self.requests.append(args)
            if args == release_request and stdout == subprocess.PIPE:
                return metadata
            for request, name in zip(asset_requests, ('SHA256SUMS.txt', 'latest.json', APK)):
                if args == request:
                    if name == APK:
                        stdout.write(bodies[name])
                        return None
                    self.assertEqual(stdout, subprocess.PIPE)
                    return bodies[name]
            self.fail(f'非预期的合成 gh 请求：{args!r}')

        stack.enter_context(patch.multiple(release, ROOT=root, GRADLE=gradle, LOCAL_SOURCES=local,
                                           _gh_api=gh_api, read_apk_version=_synthetic_apk_version))

    def _run_main(self, flags, expected, diagnostic):
        self.requests.clear()
        with redirect_stdout(StringIO()) as output:
            result = self.release.main(['--repo', REPO, '--tag', TAG, *flags])
        self.assertEqual(self.requests, self.expected_requests)
        self.assertEqual(result, expected, output.getvalue())
        self.assertIn(f'{6 - expected} PASS, {expected} FAIL', output.getvalue())
        self.assertIn(diagnostic, output.getvalue())

    def test_candidate_wins_over_equal_size_legacy(self):
        self.assertEqual(len(OLD), len(CURRENT))
        self.assertNotEqual(OLD, CURRENT)
        self.candidate.write_bytes(CURRENT)
        self._run_main(['--candidate-v022'], 0, 'PASS 本地三件套源文件与 Release 字节一致')

    def test_missing_candidate_does_not_fall_back(self):
        self.legacy.write_bytes(CURRENT)
        self._run_main(['--candidate-v022'], 1, '找不到 v0.2.2 候选 APK')

    def test_candidate_digest_mismatch_is_rejected(self):
        self.legacy.write_bytes(CURRENT)
        self.candidate.write_bytes(OLD)
        self._run_main(['--candidate-v022'], 1, '本地 app-debug.apk SHA-256 与 Release 资产不一致')

    def test_default_mode_keeps_legacy_order(self):
        self.candidate.write_bytes(CURRENT)
        self._run_main([], 1, '本地 app-debug.apk SHA-256 与 Release 资产不一致')
        self.legacy.unlink()
        self._run_main([], 0, 'PASS 本地三件套源文件与 Release 字节一致')

    def test_candidate_conflicts_with_no_local(self):
        with redirect_stderr(StringIO()) as error, self.assertRaises(SystemExit) as exc:
            self.release.main(['--candidate-v022', '--no-local'])
        self.assertEqual(exc.exception.code, 2)
        self.assertIn('not allowed with argument', error.getvalue())
        self.assertIn('--candidate-v022', error.getvalue())
        self.assertIn('--no-local', error.getvalue())
        self.assertEqual(self.requests, [])

    def test_candidate_hard_link_is_rejected(self):
        self.candidate.hardlink_to(self.built)
        self._run_main(['--candidate-v022'], 1, '候选 APK 必须是无链接的普通文件')


if __name__ == '__main__':
    unittest.main()
