"""Run the unchanged PassBuy Lua harness in the disposable copy.

Exit codes: 0 = passed; 1 = guard or Lua assertions failed;
77 = fixed Pandoc/Lua runtime not available (the test did not run).
"""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).absolute().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from test_isolation import IsolationError, require_isolated_root
from test_isolation_lua import LuaRuntimeUnavailable, run


def main():
    try:
        require_isolated_root()
        run(('passbuy',))
    except LuaRuntimeUnavailable as exc:
        print(f'固定 Pandoc/Lua 运行时不可用；未运行：{exc}', file=sys.stderr)
        return 77
    except (IsolationError, OSError, subprocess.TimeoutExpired) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
