import hashlib
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import core  # noqa: E402


class SettingsTests(unittest.TestCase):
    def test_merge_preserves_keys(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "settings.json")
            core.save_settings({"ashita_exe": "C:/a/Ashita.exe"}, path)
            merged = core.save_settings({"ffxi_dir": "C:/FFXI"}, path)
            self.assertEqual(merged["ashita_exe"], "C:/a/Ashita.exe")
            self.assertEqual(merged["ffxi_dir"], "C:/FFXI")
            with open(path) as f:
                on_disk = json.load(f)
            self.assertEqual(on_disk["ashita_exe"], "C:/a/Ashita.exe")

    def test_load_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            s = core.load_settings(os.path.join(d, "nope.json"))
            self.assertIn("close_after_launch", s)


class HashTests(unittest.TestCase):
    def test_sha256_and_needed(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a.txt")
            with open(p, "wb") as f:
                f.write(b"hello")
            digest = hashlib.sha256(b"hello").hexdigest()
            self.assertEqual(core.sha256_file(p), digest)
            manifest = {"manifest": [
                {"filename": "a.txt", "sha256": digest},
                {"filename": "b.txt", "sha256": "0" * 64},
                {"filename": "../evil.txt", "sha256": "0" * 64},
            ]}
            needed = core.files_needing_update(manifest, d)
            self.assertEqual([e["filename"] for e in needed], ["b.txt"])


class TraversalTests(unittest.TestCase):
    def test_safe_join(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(core.safe_join(d, "sub/file.dat").startswith(d))
            for bad in ["../evil", "a/../../evil", "..\\evil", ""]:
                with self.assertRaises(ValueError):
                    core.safe_join(d, bad)


class VersionTests(unittest.TestCase):
    def test_compare(self):
        self.assertTrue(core.is_newer("3.0.1", "3.0.0"))
        self.assertTrue(core.is_newer("v4", "3.9.9"))
        self.assertFalse(core.is_newer("3.0.0", "3.0.0"))
        self.assertFalse(core.is_newer("2.1.5", "3.0.0"))


if __name__ == "__main__":
    unittest.main()
