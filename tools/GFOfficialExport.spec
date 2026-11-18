# -*- mode: python ; coding: utf-8 -*-
import os

# 三个内置数据文件按 spec 自身位置拼相对路径，不写死机器上的绝对路径。
# PyInstaller 会把 SPECPATH 注入为 spec 文件所在目录（= tools/），
# 目标目录仍写 'savepack'，打包后落在 exe 内的 savepack/ 下，
# 与 official.bundle_dir()（sys._MEIPASS/savepack）一致。
_DATAS = [os.path.join('savepack', n) for n in (
    'official_template.json',
    'official_baseline.json',
    'official_item_ids.json',
)]


a = Analysis(
    ['official_entry.py'],
    pathex=['.'],
    binaries=[],
    datas=[(os.path.join(SPECPATH, p), 'savepack') for p in _DATAS],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='GFOfficialExport',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    uac_admin=True,
)
