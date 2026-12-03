import json
import os
import tempfile
import unittest
from pathlib import Path
from scripts.init_config import initialize

class ConfigTests(unittest.TestCase):
    def test_initializer_creates_private_random_configuration_and_refuses_replacement(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);path=root/'config/config.json'
            initialize(path,home=root);data=json.loads(path.read_text())
            self.assertGreaterEqual(len(data['image_token']),32)
            self.assertEqual(path.stat().st_mode&0o777,0o600)
            self.assertTrue(Path(data['snapshot_path']).is_absolute())
            with self.assertRaises(FileExistsError):initialize(path,home=root)
            self.assertEqual(json.loads(path.read_text())['image_token'],data['image_token'])
