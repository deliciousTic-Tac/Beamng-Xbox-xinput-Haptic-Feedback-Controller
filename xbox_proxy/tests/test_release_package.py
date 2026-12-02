"""Clean install packaging regression tests. No DLL loading or network access."""
from pathlib import Path
import hashlib
import importlib.util
import io
import json
import tempfile
import unittest
import zipfile

PROJECT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('package_release', PROJECT/'tools/package_release.py')
package = importlib.util.module_from_spec(spec)
spec.loader.exec_module(package)


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='haptics-install-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.version = '1.0.27.0'

    def fixture(self, *, bad_hash=False, unsafe_path=False):
        dll = b'fixture DLL - never executed'
        name = '../unsafe.lua' if unsafe_path else 'lua/fixture.lua'
        lua = b'return {}'
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as z:
            z.writestr(name, lua)
        mod = buffer.getvalue()
        manifest = {
            'Version':self.version, 'Mode':'test',
            'DLL':{'Version':self.version, 'SHA256':package.digest(dll)},
            'LuaZipSHA256':package.digest(mod),
            'Inputs':[{'Path':'revlimiter_haptics/mod/'+name, 'SHA256':package.digest(lua)}],
        }
        if bad_hash:
            manifest['DLL']['SHA256'] = '0'*64
        candidate = self.root/'candidate.zip'
        with zipfile.ZipFile(candidate, 'w') as z:
            z.writestr('manifest.json', json.dumps(manifest))
            z.writestr('Bin64/XInput1_4.dll', dll)
            z.writestr(f'mods/Xbox-Haptic-Feedback-Controller-{self.version}-test.zip', mod)
            z.writestr('sources.zip', b'excluded development sources')
            z.writestr('TEST-CANDIDATE.txt', b'excluded build metadata')
        return candidate, dll, mod

    def test_only_install_files_with_matching_checksums(self):
        candidate, dll, mod = self.fixture()
        output = package.build_install_archive(candidate, self.version, 'Changes\n- Fix\n')
        with zipfile.ZipFile(output) as z:
            expected = {
                'Bin64/XInput1_4.dll',
                f'mods/Xbox-Haptic-Feedback-Controller-{self.version}-mod.zip',
                'README.txt', 'CHANGELOG.txt', 'SHA256SUMS.txt',
            }
            self.assertEqual(set(z.namelist()), expected)
            self.assertEqual(z.read('Bin64/XInput1_4.dll'), dll)
            self.assertEqual(z.read(f'mods/Xbox-Haptic-Feedback-Controller-{self.version}-mod.zip'), mod)
            for line in z.read('SHA256SUMS.txt').decode().splitlines():
                digest, name = line.split('  ', 1)
                self.assertEqual(package.digest(z.read(name)), digest)
            self.assertIn(self.version, z.read('README.txt').decode())
            self.assertNotIn('@VERSION@', z.read('README.txt').decode())
        checksum = Path(str(output)+'.sha256').read_text().split()[0]
        self.assertEqual(checksum, hashlib.sha256(output.read_bytes()).hexdigest().upper())

    def test_corrupted_component_rejected_before_output(self):
        candidate, _, _ = self.fixture(bad_hash=True)
        output = self.root/'install.zip'
        with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
            package.build_install_archive(candidate, self.version, 'Changes', output)
        self.assertFalse(output.exists())

    def test_version_mismatch_rejected(self):
        candidate, _, _ = self.fixture()
        with self.assertRaisesRegex(ValueError, 'version mismatch'):
            package.build_install_archive(candidate, '1.0.28.0', 'Changes')

    def test_unsafe_inner_path_rejected(self):
        candidate, _, _ = self.fixture(unsafe_path=True)
        with self.assertRaisesRegex(ValueError, 'paths differ'):
            package.build_install_archive(candidate, self.version, 'Changes')

    def test_existing_archive_is_preserved(self):
        candidate, _, _ = self.fixture()
        output = self.root/'existing.zip'
        output.write_bytes(b'preserve this existing archive')
        with self.assertRaises(FileExistsError):
            package.build_install_archive(candidate, self.version, 'Changes', output)
        self.assertEqual(output.read_bytes(), b'preserve this existing archive')


if __name__ == '__main__':
    unittest.main(verbosity=2)
