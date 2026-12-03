import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import download_core as d

DATA = b'synthetic non-private bytes for local downloader tests' * 100
REAL_VALIDATOR = d.valid_initial_url


class FakeResponse(io.BytesIO):
    def __init__(self, start):
        super().__init__(DATA[start:])
        self.status = 206 if start else 200
        self.headers = {'Content-Range': 'bytes {}-{}/{}'.format(start, len(DATA)-1, len(DATA))} if start else {}

    def getcode(self):
        return self.status


class FakeOpener:
    def open(self, req, timeout):
        start = int(req.get_header('Range', 'bytes=0-')[6:-1])
        return FakeResponse(start)


class NoResumeOpener:
    def open(self, req, timeout):
        return FakeResponse(0)


class Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=str(Path(__file__).parent))
        self.addCleanup(self.temp.cleanup)
        self.entry = {'requirement': 'core', 'filename': 'fixture.safetensors',
                      'target_subdir': 'diffusion_models', 'local_size_bytes': len(DATA),
                      'official_source_sha256': hashlib.sha256(DATA).hexdigest(),
                      'download_url': 'http://127.0.0.1/fixture'}
        self.folder = Path(self.temp.name) / 'diffusion_models'
        self.folder.mkdir()
        self.dest = self.folder / self.entry['filename']
        self.part = self.folder / (self.entry['filename'] + '.part')
        # Production policy never accepts HTTP. Only this fixture patches the URL validator.
        policy = patch.object(d, 'valid_initial_url', return_value=True)
        policy.start()
        self.addCleanup(policy.stop)

    def test_resume(self):
        self.part.write_bytes(DATA[:123])
        self.assertEqual(d.download_one(self.temp.name, self.entry, FakeOpener()), 'DOWNLOADED_SHA_VERIFIED')
        self.assertEqual(self.dest.read_bytes(), DATA)
        self.assertFalse(self.part.exists())

    def test_checksum_failure_keeps_partial(self):
        self.entry['official_source_sha256'] = '0' * 64
        self.assertEqual(d.download_one(self.temp.name, self.entry, FakeOpener()), 'SHA_MISMATCH_PART_KEPT')
        self.assertTrue(self.part.exists())
        self.assertFalse(self.dest.exists())

    def test_server_ignores_range_keeps_original_part(self):
        self.part.write_bytes(DATA[:17])
        self.assertEqual(d.download_one(self.temp.name, self.entry, NoResumeOpener()),
                         'RESUME_NOT_SUPPORTED_PART_KEPT')
        self.assertEqual(self.part.read_bytes(), DATA[:17])

    def test_existing_file_is_never_overwritten(self):
        self.dest.write_bytes(b'existing')
        self.assertEqual(d.download_one(self.temp.name, self.entry, FakeOpener()), 'EXISTS_NOT_OVERWRITTEN')
        self.assertEqual(self.dest.read_bytes(), b'existing')

    def test_url_whitelist_and_license_gate(self):
        self.assertFalse(REAL_VALIDATOR(self.entry['download_url'], self.entry))
        official = ('https://huggingface.co/Comfy-Org/MOSS-Image/resolve/main/'
                    'diffusion_models/fixture.safetensors')
        self.assertTrue(REAL_VALIDATOR(official, self.entry))
        self.assertFalse(REAL_VALIDATOR(official + '?token=secret', self.entry))
        self.assertFalse(REAL_VALIDATOR(official.replace('huggingface.co', 'bad.example'), self.entry))
        with patch.object(d.urllib.request, 'build_opener', side_effect=AssertionError('no network')):
            self.assertEqual(d.main(['--models-dir', self.temp.name]), 2)


if __name__ == '__main__':
    unittest.main()
