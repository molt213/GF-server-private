"""Run the Lua-level PassBuy response test (tools/test_passbuy_response.lua).

Usage::

    python -X utf8 -I tools/test_passbuy_response.py

Why this wrapper exists
-----------------------
`tools/test_passbuy_response.lua` mocks CS / xlua / util and exercises the
hotfix v5 behaviour that the old string-needle assertions could not observe:
the CreateConnection<RequestGetBonus> success callback receives the *request*
object (no response fields), while the real response only exists inside
`RequestGetBonus.SuccessHandleData(UnityEngine.WWW)` via `www.text`
(`ConnectionController.DecodeAndMapJson`).  The harness asserts:

  * success (`{"bonus":{},"unlock_items":[...]}`) captured from www.text is
    decoded and reported as status=1 → bought + unlock_items remembered;
  * `{"status":0}` marks failed marker and keeps retry allowed;
  * callback invoked with the request object and no capture must NOT be
    treated as a JsonData response (old `else root=data` regression);
  * non-type-99 (official type=1) responses do not steal the pending capture;
  * `read_status` / `remember_unlock_items` accept RequestResult.jsonData or
    a JsonData object, and reject a raw RequestGetBonus request.

Runtime discovery
-----------------
1. ``GF_LUA53_LIB`` — explicit Lua 5.3/5.4 DLL path (Windows, loaded with
   ctypes; the Lua chunk is executed and its return value asserted).
2. ``lua53`` / ``lua5.3`` / ``lua54`` / ``lua5.4`` / ``lua`` / ``luajit`` on
   PATH (executed with the source path argument).
3. Common Windows DLL names on PATH / working directory (``lua53-64.dll``,
   ``lua53.dll``, ``lua54-64.dll``, ``lua54.dll``).

Exit codes: 0 = passed; 1 = Lua assertion failed; 77 = no Lua runtime found
(caller must report "not run" rather than treating as passed, and must not
use this as a substitute for the static source assertions).
"""
import ctypes
import os
import shutil
import subprocess
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
HARNESS = os.path.join(BASE, "test_passbuy_response.lua")
SOURCE = os.path.join(BASE, "_lua_new", "passbuypassbox.lua")
EXPECTED_SUMMARY = "LUA_TEST_OK 10 cases"


def _run_dll(path):
    lib = ctypes.CDLL(path)
    lib.luaL_newstate.restype = ctypes.c_void_p
    lib.luaL_openlibs.argtypes = [ctypes.c_void_p]
    lib.luaL_loadfilex.argtypes = [ctypes.c_void_p, ctypes.c_char_p,
                                   ctypes.c_char_p]
    lib.luaL_loadfilex.restype = ctypes.c_int
    lib.lua_close.argtypes = [ctypes.c_void_p]
    lib.lua_pcallk.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                               ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p]
    lib.lua_pcallk.restype = ctypes.c_int
    lib.lua_tolstring.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                  ctypes.POINTER(ctypes.c_size_t)]
    lib.lua_tolstring.restype = ctypes.c_char_p
    lib.lua_pushstring.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    lib.lua_setglobal.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    state = lib.luaL_newstate()
    if not state:
        return 1, "luaL_newstate failed"
    lib.luaL_openlibs(state)
    try:
        lib.lua_pushstring(state, SOURCE.encode("utf-8"))
        lib.lua_setglobal(state, b"PASSBUY_SOURCE")
        rc = lib.luaL_loadfilex(state, HARNESS.encode("utf-8"), None)
        if rc != 0:
            return 1, "load harness failed rc=%s: %s" % (
                rc, _stack_string(lib, state))
        rc = lib.lua_pcallk(state, 0, 1, 0, None, None)
        if rc != 0:
            return 1, "Lua assertions failed rc=%s: %s" % (
                rc, _stack_string(lib, state))
        out = _stack_string(lib, state)
        if out != EXPECTED_SUMMARY:
            return 1, "unexpected Lua summary: %r" % (out,)
        print(f"{EXPECTED_SUMMARY} (via {path})")
        return 0, ""
    finally:
        lib.lua_close(state)


def _stack_string(lib, state):
    n = ctypes.c_size_t()
    msg = lib.lua_tolstring(state, -1, ctypes.byref(n))
    if not msg:
        return ""
    return msg.decode("utf-8", "replace")


def main():
    explicit = os.environ.get("GF_LUA53_LIB")
    if explicit:
        if not os.path.isfile(explicit):
            print("GF_LUA53_LIB 指向的文件不存在：%s" % explicit,
                  file=sys.stderr)
            return 1
        rc, err = _run_dll(explicit)
        if rc != 0:
            print(err, file=sys.stderr)
        return rc

    for exe in ("lua53", "lua5.3", "lua54", "lua5.4", "lua", "luajit"):
        found = shutil.which(exe)
        if not found:
            continue
        cp = subprocess.run([found, HARNESS, SOURCE], cwd=ROOT, shell=False,
                            capture_output=True, text=True, timeout=60)
        if cp.returncode != 0 or EXPECTED_SUMMARY not in cp.stdout.splitlines():
            print("Lua harness failed via %s rc=%s out=%r err=%r"
                  % (found, cp.returncode, cp.stdout[-600:], cp.stderr[-600:]),
                  file=sys.stderr)
            return 1
        print(f"{EXPECTED_SUMMARY} (via {found})")
        return 0

    for name in ("lua53-64.dll", "lua53.dll", "lua54-64.dll", "lua54.dll"):
        dirs = (ROOT, BASE, os.getcwd(),
                os.path.join(os.path.expanduser("~"), "Desktop",
                             "Cheat Engine 7.5"))
        for d in dirs:
            cand = os.path.join(d, name)
            if os.path.isfile(cand):
                rc, err = _run_dll(cand)
                if rc != 0:
                    print(err, file=sys.stderr)
                return rc

    print("未找到 Lua 5.3/5.4 运行库（设置 GF_LUA53_LIB 指向 lua53 库，"
          "或把 lua53/lua54 加入 PATH）；本测试未运行", file=sys.stderr)
    return 77


if __name__ == "__main__":
    sys.exit(main())
