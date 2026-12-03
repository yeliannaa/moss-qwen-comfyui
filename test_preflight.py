import json
import tempfile
import unittest
from pathlib import Path

import preflight


class OfflineTests(unittest.TestCase):
    def test_nvidia_missing_gives_failure(self):
        message, status = preflight.report('Windows', [], None, None, None)
        self.assertEqual(status, 2)
        self.assertIn('未检测到可用的 NVIDIA GPU', message)

    def test_synthetic_gpus_and_readiness(self):
        gpus = preflight.parse_gpus('Example GPU, 8192, 555.1\nBad, N/A, x\n')
        memory = {'physical_available': 9 * preflight.GIB, 'physical_total': 16 * preflight.GIB,
                  'commit_available': 12 * preflight.GIB, 'commit_limit': 32 * preflight.GIB}
        message, status = preflight.report('Windows', gpus, memory, 90 * preflight.GIB, [])
        self.assertEqual(status, 0)
        self.assertIn('8.00 GiB', message)
        self.assertIn('系统提交余量：12.00 GiB', message)

    def test_missing_core_is_incomplete_optional_not_blocker(self):
        gpu = [{'name': 'Synthetic', 'memory_mib': 8192, 'driver': 'test'}]
        optional = {'requirement': 'optional_referenced', 'status': 'MISSING',
                    'filename': 'x', 'expected_bytes': 7}
        _, status = preflight.report('Windows', gpu, None, 100, [optional])
        self.assertEqual(status, 0)
        _, status = preflight.report('Windows', gpu, None, 100, [dict(optional, requirement='style_profile')])
        self.assertEqual(status, 0)
        required = dict(optional, requirement='core')
        _, status = preflight.report('Windows', gpu, None, 100, [required])
        self.assertEqual(status, 1)

    def test_model_path_and_size(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / 'loras').mkdir()
            (Path(directory) / 'loras' / 'fixture.safetensors').write_bytes(b'abc')
            entry = {'filename': 'fixture.safetensors', 'target_subdir': 'loras',
                     'requirement': 'core', 'local_size_bytes': 3}
            self.assertEqual(preflight.inspect_models(directory, [entry])[0]['status'], 'SIZE_MATCH')
            entry['local_size_bytes'] = 4
            self.assertEqual(preflight.inspect_models(directory, [entry])[0]['status'], 'SIZE_MISMATCH')
            for name in ('../user.png', 'a\\b', 'C:secret'):
                entry['filename'] = name
                with self.assertRaises(ValueError):
                    preflight.safe_model_path(directory, entry)

    def test_manifest(self):
        manifest = json.loads(Path(__file__).with_name('model_manifest.json').read_text(encoding='utf-8'))
        self.assertEqual(sum(x['requirement'] == 'core' for x in manifest['models']), 6)
        self.assertEqual(sum(x['requirement'] == 'style_profile' for x in manifest['models']), 3)
        self.assertIsNone(next(x for x in manifest['models'] if 'detail_sft' in x['filename'])['download_url'])


if __name__ == '__main__':
    unittest.main()
