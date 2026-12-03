"""Check the released templates and the clean-directory preparation contract."""
import json
from pathlib import Path
import tempfile
import unittest

import prepare_portable as portable

ROOT = Path(__file__).resolve().parent


class ReleaseTests(unittest.TestCase):
    def test_every_template_supports_three_branches(self):
        for name in portable.WORKFLOWS:
            with self.subTest(name=name):
                path = ROOT / 'workflows' / name
                graph = portable.configured_workflow(path, style=False)
                nodes = {node['id']: node for node in graph['nodes']}
                links = {link[0]: link for link in graph['links']}
                for node in nodes.values():
                    for index, item in enumerate(node.get('inputs', [])):
                        if item.get('link') is not None:
                            _, source, slot, dest, target, _ = links[item['link']]
                            self.assertEqual((dest, target), (node['id'], index))
                            self.assertIn(item['link'], nodes[source]['outputs'][slot]['links'])
                for node_id in (8, 108, 224):
                    self.assertEqual(nodes[node_id]['type'], 'SaveImage')
                for node_id in (141, 142, 143, 220):
                    self.assertFalse(nodes[node_id]['widgets_values'][0])
                for node_id in (213, 214, 215, 216):
                    self.assertEqual(nodes[node_id]['widgets_values'][1], 0)
                for branch in (6, 106, 222):
                    self.assertEqual(nodes[branch]['type'], 'KSampler')
                styled = portable.configured_workflow(path, style=True)
                self.assertEqual([node['widgets_values'][1] for node in
                                  sorted(styled['nodes'], key=lambda item: item['id'])
                                  if node['id'] in (213, 214, 215, 216)], [0.5, 0.5, 0.4, 0])

    def test_prepares_fresh_runtime_without_optional_weights(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder).resolve() / 'Moss fresh test'
            self.assertEqual(portable.prepare(ROOT, target), target)
            self.assertTrue((target / 'Start-MOSS.cmd').is_file())
            self.assertTrue((target / portable.COMFY_ROOT / 'main.py').is_file())
            helper = portable.GUI / '提示词助手' / 'PromptForge-离线.html'
            self.assertEqual((target / helper).read_bytes(), (ROOT / 'src' / helper).read_bytes())
            self.assertEqual(list((target / 'models' / 'loras').iterdir()), [])
            state = json.loads((target / 'install-layout.json').read_text(encoding='utf-8'))
            self.assertFalse(state['style'])
            with self.assertRaises(FileExistsError):
                portable.prepare(ROOT, target)


if __name__ == '__main__':
    unittest.main()
