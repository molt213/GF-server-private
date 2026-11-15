"""PyInstaller 打包入口：双击 exe 就打包存档。

三件事：
  1. 把控制台代码页改成 UTF-8，否则中文输出在 cp936 的 cmd 里是乱码
  2. 调 savepack.auto 的 main
  3. 结束前停住等回车，别让窗口一闪就关

--no-pause 供脚本/自测调用（不等人按键）。
"""
import os
import sys


def _setup_console() -> None:
    if os.name != "nt":
        return
    try:
        import ctypes
        ctypes.windll.kernel32.SetConsoleOutputCP(65001)
        ctypes.windll.kernel32.SetConsoleTitleW("GF 存档打包")
    except Exception:  # noqa: BLE001
        pass


def main() -> int:
    _setup_console()
    argv = list(sys.argv[1:])
    no_pause = False
    if "--no-pause" in argv:
        argv.remove("--no-pause")
        no_pause = True

    from savepack.auto import main as auto_main
    try:
        rc = auto_main(argv)
    except KeyboardInterrupt:
        rc = 130
    except Exception:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        rc = 1

    if not no_pause:
        try:
            input("\n按回车键退出…")
        except (EOFError, KeyboardInterrupt):
            pass
    return rc


if __name__ == "__main__":
    sys.exit(main())
