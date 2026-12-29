# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['desktop_fiscal/autoengine_comptable_app.py'],
    pathex=[],
    binaries=[],
    datas=[('chat_grow/templates/audit_comptable.html', 'chat_grow/templates')],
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
    name='AUTOENGINE_Comptable',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['chat_grow/static/grow_icon_official.png'],
)
