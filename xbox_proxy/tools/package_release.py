"""Create a minimal install archive from the build pipeline's validated candidate.

No DLL is loaded and no archive is extracted. Internal build receipts, sources
and test executables stay in the development package, not the install ZIP.
"""
from pathlib import Path
import argparse
import hashlib
import io
import json
import re
import zipfile

README_TEMPLATE = r"""Xbox Haptic Feedback Controller @VERSION@

REQUIREMENTS
Windows 10/11 x64, BeamNG.drive x64, and a controller exposed through XInput
and Windows.Gaming.Input. Xbox impulse-trigger effects require physical
trigger motors and a compatible driver. Other controllers may only provide
ordinary body vibration. No external bridge needs to be started.

INSTALLATION
1. Close BeamNG.drive.
2. Back up any existing XInput1_4.dll in the game's Bin64 folder.
3. Copy Bin64/XInput1_4.dll from this package into that Bin64 folder, beside
   BeamNG.drive.x64.exe. Never copy it into Windows/System32.
4. Copy mods/Xbox-Haptic-Feedback-Controller-@VERSION@-mod.zip into the mods folder of your
   active BeamNG user folder. Use Manage User Folder in the BeamNG launcher
   to locate it. Keep this inner mod ZIP compressed.
5. Disable older versions of the haptics mod. Enable this version and
   Other protocols in BeamNG's options if needed.
6. Load a combustion-engine vehicle. F6 opens the settings by default;
   previous custom bindings are preserved. Change the shortcut in Controls.

The game installation and BeamNG user folder are separate locations.
Use the DLL and inner mod ZIP from this package together. OutGauge and
MotionSim are not required. Do not install this outer package as a BeamNG mod.

CONTROLLER SELECTION
The mod selects the sole connected XInput controller at any index 0-3.
Custom effects suspend if multiple XInput or WGI controllers are detected,
and pairing resumes when only one remains. Ordinary XInput requests are
forwarded while custom output is unavailable. The panel reports the selected
index, controller counts, pairing, telemetry and last output commands.
If pairing fails, try USB and check whether Steam Input or another remapper
is exposing additional controllers. Keep only the intended controller active.

SETTINGS
RT rev-limiter feedback, LT ABS/wheel-lock feedback, gear-shift effects and
engine-start feedback are adjustable in the panel. Body mixing supports
maximum, addition, custom priority and legacy directional modes, with
separate game/mod gains. Settings are saved by BeamNG.

DIAGNOSTICS AND LIMITS
The proxy log is at:
%LOCALAPPDATA%\BeamNG-Controller-Haptics\proxy.log

The four overlay values represent sampled, successful API commands, not
physical motor measurements. Driver calls remain synchronous and cannot be
interrupted by the timing diagnostics. The 250 ms telemetry timeout depends
on continued XInput polling; crash-independent motor shutdown is not guaranteed.
Split-screen/multiseat and PlayStation-specific adaptive-trigger backends
are not supported by this package.

Unsigned Windows x64 build. Automated native, Lua and packaging checks passed;
in-game verification of this version remains pending.

UNINSTALL / ROLLBACK
Close BeamNG, remove this version's inner mod ZIP and restore your original
Bin64/XInput1_4.dll backup. If no local DLL existed before installation, remove
only the DLL supplied by this mod. Keep backups outside Bin64.

CHECKSUMS
SHA256SUMS.txt lists the included runtime files and documents. The outer ZIP
also has a companion .sha256 file. Checksums verify file integrity; they are
not an Authenticode signature.

Project: https://github.com/deliciousTic-Tac/Beamng-Xbox-xinput-Haptic-Feedback-Controller
This project was created using AI.
"""


def digest(data):
    return hashlib.sha256(data).hexdigest().upper()


def valid_name(name):
    return bool(name) and not name.startswith('/') and ':' not in name and "\\" not in name and '..' not in name.split('/')


def build_install_archive(candidate, version, changelog, output=None):
    if not re.fullmatch(r"\d+\.\d+\.\d+\.\d+", version):
        raise ValueError('Invalid version')
    candidate = Path(candidate)
    with zipfile.ZipFile(candidate) as z:
        if len(z.namelist()) != len(set(z.namelist())) or not all(valid_name(n) for n in z.namelist()):
            raise ValueError('Duplicate or unsafe candidate paths')
        def bounded_read(name, limit=10*1024*1024):
            if z.getinfo(name).file_size > limit:
                raise ValueError('Oversized candidate component')
            return z.read(name)
        manifest = json.loads(bounded_read('manifest.json', 1024*1024).decode('utf-8-sig'))
        if manifest['Version'] != version or manifest['DLL']['Version'] != version:
            raise ValueError('Candidate version mismatch')
        if manifest['Mode'] != 'test':
            raise ValueError('This packaging profile expects an unsigned test build')
        dll = bounded_read('Bin64/XInput1_4.dll')
        mod = bounded_read(f'mods/Xbox-Haptic-Feedback-Controller-{version}-test.zip')
        if digest(dll) != manifest['DLL']['SHA256'].upper() or digest(mod) != manifest['LuaZipSHA256'].upper():
            raise ValueError('Candidate runtime checksum mismatch')
        prefix = 'revlimiter_haptics/mod/'
        inputs = [v for v in manifest['Inputs'] if v['Path'].startswith(prefix)]
        expected = {v['Path'][len(prefix):]:v['SHA256'].upper() for v in inputs}
        if not expected or len(expected) != len(inputs):
            raise ValueError('Missing or duplicate mod inputs')
        with zipfile.ZipFile(io.BytesIO(mod)) as inner:
            names = inner.namelist()
            if len(names) != len(expected) or set(names) != set(expected) or not all(valid_name(n) for n in names):
                raise ValueError('Mod ZIP paths differ from build receipt')
            for name in names:
                if inner.getinfo(name).file_size > 1024*1024 or digest(inner.read(name)) != expected[name]:
                    raise ValueError('Mod ZIP content differs from build receipt')
    entries = {
        'Bin64/XInput1_4.dll':dll,
        f'mods/Xbox-Haptic-Feedback-Controller-{version}-mod.zip':mod,
        'README.txt':README_TEMPLATE.replace('@VERSION@', version).replace('\n','\r\n').encode('utf-8'),
        'CHANGELOG.txt':changelog.replace('\r\n','\n').replace('\n','\r\n').encode('utf-8'),
    }
    entries['SHA256SUMS.txt'] = ''.join(f'{digest(data)}  {name}\r\n' for name,data in sorted(entries.items())).encode('ascii')
    output = Path(output) if output else candidate.with_name(f'Xbox-Haptic-Feedback-Controller-{version}.zip')
    with zipfile.ZipFile(output, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name,data in sorted(entries.items()):
            info=zipfile.ZipInfo(name)
            info.compress_type=zipfile.ZIP_DEFLATED
            info.create_system=0
            z.writestr(info,data)
    with zipfile.ZipFile(output) as z:
        if set(z.namelist()) != set(entries) or z.testzip() is not None:
            raise ValueError('Install archive verification failed')
        for name,data in entries.items():
            if z.read(name) != data:
                raise ValueError('Install archive content mismatch')
    Path(str(output)+'.sha256').write_text(f'{digest(output.read_bytes())}  {output.name}\n',encoding='ascii')
    return output.resolve()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',required=True,type=Path)
    args=parser.parse_args()
    project=Path(__file__).resolve().parents[1]
    definition=(project/'version.h').read_text()
    match=re.search(r'HAPTICS_VERSION_STRING\s+"([^"\n]+)"',definition)
    if not match:
        raise ValueError('Missing version definition')
    version=match.group(1)
    changelog=(project.parent/'CHANGELOG.md').read_text(encoding='utf-8-sig')
    section=re.search(r'^## '+re.escape(version)+r'[^\n]*\n(.*?)(?=^## |\Z)',changelog,re.MULTILINE|re.DOTALL)
    if not section:
        raise ValueError('Missing changelog for this version')
    notes=f'Xbox Haptic Feedback Controller {version}\n\n'+section.group(1).strip()+'\n'
    print(build_install_archive(args.input,version,notes))


if __name__ == '__main__':
    main()
