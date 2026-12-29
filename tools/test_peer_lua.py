"""Run the unchanged collaborator test with its workspace parent inside the copy."""
import hashlib
from pathlib import Path
import runpy
import sys
import tempfile

ROOT = Path(__file__).absolute().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from test_isolation import IsolationError, local_regular, require_isolated_root
from test_copy_runtime import enter_copy
from test_copy_inputs import PEER_LUA_COPY, PEER_LUA_SOURCE
# Pin the reviewed source (newline-normalized), including its built-in replay fallback.
SOURCE_SHA256 = '5cd43bcd6e9ad4063aeddee315c86722745d6f76bfe25ab1ffd528aea56384ff'
FIXTURES = ('docs/patches/connection_3060.lua', 'docs/patches/pass_buy_3010.lua')


def run():
    root = require_isolated_root()
    enter_copy(root)
    path = root / PEER_LUA_COPY
    local_regular(root, path)
    data = path.read_bytes()
    if hashlib.sha256(data.replace(b'\r\n', b'\n')).hexdigest() != SOURCE_SHA256:
        raise IsolationError('collaborator Lua test changed; review workspace-relative accesses before executing')
    with tempfile.TemporaryDirectory(dir=root / '.tmp', prefix='peer_lua_') as folder:
        workspace = Path(folder)
        # The original script computes root from __file__.parents[2], then
        # w = root.parents[2]. Both now point within the copy, including on 3.12.
        project = workspace / 'project' / 'tree' / 'repo'
        transferred = project / PEER_LUA_SOURCE
        transferred.parent.mkdir(parents=True)
        with transferred.open('xb') as fh:
            fh.write(data)
        for rel in FIXTURES:
            original = root / rel
            local_regular(root, original)
            staged = project / rel
            staged.parent.mkdir(parents=True, exist_ok=True)
            with staged.open('xb') as fh:
                fh.write(original.read_bytes())
        runpy.run_path(str(transferred), run_name='__main__')


if __name__ == '__main__':
    run()
