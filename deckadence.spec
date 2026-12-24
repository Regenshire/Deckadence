# -*- mode: python ; coding: utf-8 -*-
import os
import runpy
import shutil
import subprocess
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

# The shell's PATH can put an unrelated Java installation ahead of Python.
# Prefer one complete VC++ runtime for both the app and its update helper.
# This PATH belongs only to the PyInstaller process and its children.
if sys.platform == 'win32':
    prefix = Path(sys.base_prefix)
    crt = ('msvcp140.dll', 'msvcp140_1.dll', 'vcruntime140.dll', 'vcruntime140_1.dll')
    for folder in (prefix, prefix / 'Library' / 'bin'):
        if all((folder / name).is_file() for name in crt):
            os.environ['PATH'] = str(folder) + os.pathsep + os.environ.get('PATH', '')
            print(f'Windows C++ runtime from {folder}', flush=True)
            break

hiddenimports = ['paths', 'settings', 'image_export_templates', 'pack_label_templates']
# This installer is reached only when the user sets up Studio.
hiddenimports += ['plugin_system.python_runtime']
hiddenimports += collect_submodules('db')
hiddenimports += collect_submodules('modes')
hiddenimports += collect_submodules('ui')
hiddenimports += collect_submodules('plugin_system')

ROOT = Path(SPECPATH)
sys.path.insert(0, str(ROOT))
from scanner.release import package_files as scanner_package_files
scanner_files = scanner_package_files(ROOT, Path(workpath) / 'scanner-release')
hiddenimports += ['pyclipper', 'onnxruntime', 'rapidocr_onnxruntime', 'cheroot.wsgi', 'cheroot.ssl.builtin']
release_settings = runpy.run_path(str(ROOT / 'settings.py'))
# Bundle the same validated source payload as the standalone Studio ZIP.
# Local models, virtual environments and user prompt overrides are excluded.
studio_builder = runpy.run_path(str(ROOT / 'plugin_src/build_card_finishing_plugin.py'))
studio_manifest, studio_files = studio_builder['validate_package'](ROOT / 'plugin_src/card-finishing-studio')
studio_datas = [(str(path), str(Path('plugin_src/card-finishing-studio') / Path(name).parent))
                for name, path in studio_files.items()]
# MPCFill is an application feature; its modules and UI ship with the app.
runpy.run_path(str(ROOT / 'plugin_src/check_mpcfill.py'))['validate_application'](ROOT)
compile((ROOT / 'plugin_system/python_runtime.py').read_bytes(), 'plugin_system/python_runtime.py', 'exec')
assets = runpy.run_path(str(ROOT / 'release_assets.py'))
assets['write_backup_defaults'](ROOT)
excluded_asset = assets['excluded_asset']


a = Analysis(
    ['app.py'],
    pathex=['.'],
    binaries=[],
    datas=[
        ('backup_defaults.json', '.'),
        ('templates', 'templates'),
        ('static', 'static'),
        ('print', 'print'),
        ('db', 'db'),
        ('modes', 'modes'),
    ] + studio_datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)

# Recursive PyInstaller inputs include ignored files in a developer checkout.
a.datas = [item for item in a.datas if not excluded_asset(item[0])] + scanner_files
a.binaries = [item for item in a.binaries if not excluded_asset(item[0])]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Deckadence',
    icon=str(ROOT / 'static' / 'img' / 'Logos' / 'deckadence_d.ico'),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=os.environ.get('DECKADENCE_CODESIGN_IDENTITY') or None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='Deckadence',
)

distribution_dir = os.path.join(DISTPATH, 'Deckadence')
# The frozen scanner must work without the developer's Python or Java on PATH.
scanner_env = os.environ.copy()
if sys.platform == 'win32':
    windows = Path(os.environ['SystemRoot'])
    scanner_env['PATH'] = os.pathsep.join([str(windows / 'System32'), str(windows)])
subprocess.run([os.path.join(distribution_dir, os.path.basename(exe.name)), '--check-scanner'],
               cwd=distribution_dir, env=scanner_env, check=True, timeout=120)

# A self-contained helper runs outside the files it replaces. In particular,
# Windows must not load this helper from the live application's _internal.
updater_analysis = Analysis(
    ['update_system.py'], pathex=['.'], binaries=[], datas=[],
    hiddenimports=[], hookspath=[], runtime_hooks=[], excludes=[], noarchive=False,
)
updater_pyz = PYZ(updater_analysis.pure)
updater_exe = EXE(
    updater_pyz, updater_analysis.scripts, updater_analysis.binaries,
    updater_analysis.datas, [], name='DeckadenceUpdater',
    console=sys.platform != 'win32', strip=False, upx=False,
    codesign_identity=os.environ.get('DECKADENCE_CODESIGN_IDENTITY') or None,
)
shutil.copy2(updater_exe.name, os.path.join(distribution_dir, os.path.basename(updater_exe.name)))

if sys.platform == 'win32':
    shutil.copy2(ROOT / '.dev_prompts' / 'Start_Deckadence.bat', distribution_dir)
else:
    launcher_name = 'Start_Deckadence.command' if sys.platform == 'darwin' else 'Start_Deckadence.sh'
    launcher = Path(distribution_dir) / launcher_name
    launcher.write_text('''#!/bin/sh
set -eu
cd -- "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
if [ -f .deckadence-update/transaction.json ]; then
    ./.deckadence-update/runner recover --root "$PWD" || exit $?
fi
exec ./Deckadence "$@"
''', encoding='utf-8')
    launcher.chmod(0o755)
    if sys.platform == 'darwin':
        import plistlib
        app_bundle = Path(distribution_dir) / 'Deckadence.app'
        macos = app_bundle / 'Contents' / 'MacOS'
        macos.mkdir(parents=True, exist_ok=True)
        wrapper = macos / 'DeckadenceLauncher'
        wrapper.write_text('''#!/bin/sh
set -eu
cd -- "$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)"
exec ./Start_Deckadence.command "$@"
''', encoding='utf-8')
        wrapper.chmod(0o755)
        with (app_bundle / 'Contents' / 'Info.plist').open('wb') as stream:
            release_version = release_settings['APP_VERSION']
            plistlib.dump({'CFBundleExecutable': 'DeckadenceLauncher',
                          'CFBundleIdentifier': 'com.regenshire.deckadence',
                          'CFBundleVersion': release_version,
                          'CFBundleShortVersionString': release_version,
                          'CFBundleName': 'Deckadence', 'CFBundlePackageType': 'APPL'}, stream)

assets['write_release_docs'](ROOT, Path(distribution_dir))
