"""Independent synthetic PR3 Lua checks: no server imports, archive reads or disk access in Lua."""
import argparse
import os
from pathlib import Path
import stat
import subprocess
import tempfile

ROOT = Path(__file__).absolute().parents[1]
PANDOC = Path('E:/zcode会话/.zcode/preinstalled-tools/production/bin/pandoc.exe')
BASELINE = ROOT / 'tools/pr3_compat_baseline.lua'
CANDIDATE = ROOT / 'tools/pr3_compat_3060.lua'
SPEC = ROOT / 'tools/pr3_compat_spec.lua'
PRELUDE = ROOT / 'tools/pr3_lua_sandbox.lua'
LIMIT = 256 * 1024
CASES = ('negative', 'baseline', 'surround', 'gift', 'mall', 'home', 'tickets', 'timed', 'guide', 'conflicts', 'mail')


def plain(path, kind):
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        if (info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or stat.S_ISLNK(info.st_mode)
                or (part != path and not stat.S_ISDIR(info.st_mode))):
            raise ValueError('redirected or invalid check input path')
    if not kind(info.st_mode) or (kind is stat.S_ISREG and info.st_nlink != 1):
        raise ValueError('expected a plain check input')
    return info


def read(path):
    before = plain(path, stat.S_ISREG)
    if not 0 < before.st_size <= LIMIT:
        raise ValueError('Lua input size outside limit')
    with path.open('rb') as file:
        if not os.path.samestat(before, os.fstat(file.fileno())):
            raise ValueError('input identity changed')
        data = file.read(LIMIT + 1)
    if len(data) != before.st_size:
        raise ValueError('input length changed')
    return data


def call(work, *args, data=None):
    env = {k: v for k, v in os.environ.items() if k.upper() in ('SYSTEMROOT', 'WINDIR')}
    env.update({k: str(work) for k in ('TEMP', 'TMP', 'TMPDIR', 'APPDATA', 'LOCALAPPDATA', 'USERPROFILE', 'HOME')})
    env['PATH'] = str(PANDOC.parent)
    result = subprocess.run([str(PANDOC), *args], cwd=work, env=env, shell=False,
                            input=b'' if data is None else data, capture_output=True, timeout=12)
    if len(result.stdout) + len(result.stderr) >= 8192:
        raise ValueError('Lua output exceeded budget')
    if result.returncode:
        raise ValueError(result.stderr.decode('utf-8', 'replace')[-1400:])
    return result.stdout.decode('utf-8').splitlines()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case', choices=(*CASES, 'compile', 'all'))
    parser.add_argument('--baseline', action='store_true', help='run the same assertions against the pre-PR3 source')
    args = parser.parse_args()
    case = args.case
    if Path.cwd() != ROOT:
        raise SystemExit('run from repository root')
    try:
        plain(PANDOC, stat.S_ISREG)
        plain(ROOT / '.tmp', stat.S_ISDIR)
        source = read(BASELINE if args.baseline else CANDIDATE)
        spec, prelude = read(SPEC), read(PRELUDE)
        with tempfile.TemporaryDirectory(dir=ROOT / '.tmp', prefix='pr3_lua_') as name:
            work = Path(name)
            plain(work, stat.S_ISDIR)
            version = call(work, '--version')
            if not {'pandoc 3.13', 'Scripting engine: Lua 5.4'} <= set(version):
                raise ValueError('unexpected Pandoc runtime')
            for selected in CASES if case == 'all' else (case,):
                mode = 'compile' if selected == 'compile' else 'run'
                data = b''.join(x.hex().encode('ascii') + b'\n' for x in
                                (mode.encode(), selected.encode(), source, spec))
                want = 'PR3_COMPILE_OK' if mode == 'compile' else 'PR3_CASE_OK ' + selected
                lines = call(work, 'lua', '-e', prelude.decode('utf-8'), data=data)
                if lines != [want]:
                    raise ValueError('unexpected sandbox response')
                print(want)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        raise SystemExit(f'PR3 check: {exc}') from None


if __name__ == '__main__':
    main()
