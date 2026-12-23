"""Unit tests for thinksmart_client.config (standard library only)."""

import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

_CLIENT_ROOT = str(pathlib.Path(__file__).resolve().parent)
if _CLIENT_ROOT not in sys.path:
    sys.path.insert(0, _CLIENT_ROOT)

from thinksmart_client import config


class TestThinkSmartConfig(unittest.TestCase):
    def test_wake_words_only_contains_xiaomai_and_safe_defaults(self) -> None:
        labels = [item.split("@")[-1] for item in config.DEFAULTS["wake_words"]]
        self.assertEqual(labels, ["小麦小麦"])
        self.assertLessEqual(config.DEFAULTS["kws_gain_db"], 8)
        self.assertEqual(config.DEFAULTS["wake_verify"], "hub")
        self.assertFalse(config.DEFAULTS["speaker_auto_greet"])

    def test_mac_reads_first_available_interface_and_falls_back_empty(self) -> None:
        def fake_read_text(self: pathlib.Path, *args, **kwargs) -> str:
            if "eth0" in str(self).replace("\\", "/"):
                return "94:08:53:2c:f0:4b\n"
            raise OSError("missing")

        with mock.patch.object(pathlib.Path, "read_text", fake_read_text):
            self.assertEqual(config._mac(), "94:08:53:2c:f0:4b")

        with mock.patch.object(pathlib.Path, "read_text", side_effect=OSError("none")):
            self.assertEqual(config._mac(), "")

    def test_load_creates_ids_and_persists_when_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = pathlib.Path(tmp) / "sub" / "config.json"
            with (
                mock.patch.object(config, "PATH", cfg_path),
                mock.patch.object(config, "_mac", return_value="aa:bb:cc:dd:ee:ff"),
            ):
                loaded = config.load()
                self.assertEqual(loaded["device_id"], "aa:bb:cc:dd:ee:ff")
                self.assertTrue(loaded["client_id"])
                saved = json.loads(cfg_path.read_text(encoding="utf-8"))
                self.assertEqual(saved["device_id"], "aa:bb:cc:dd:ee:ff")
                self.assertEqual(saved["client_id"], loaded["client_id"])

    def test_load_merges_valid_user_file_and_recovers_from_invalid_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = pathlib.Path(tmp) / "config.json"
            cfg_path.write_text(
                json.dumps({"device_id": "dev-1", "client_id": "cli-1", "brightness": 42}),
                encoding="utf-8",
            )
            with mock.patch.object(config, "PATH", cfg_path):
                loaded = config.load()
                self.assertEqual(loaded["device_id"], "dev-1")
                self.assertEqual(loaded["client_id"], "cli-1")
                self.assertEqual(loaded["brightness"], 42)

            cfg_path.write_text("{bad-json", encoding="utf-8")
            with (
                mock.patch.object(config, "PATH", cfg_path),
                mock.patch.object(config, "_mac", return_value=""),
            ):
                recovered = config.load()
                self.assertEqual(len(recovered["device_id"]), 12)
                self.assertTrue(recovered["client_id"])


if __name__ == "__main__":
    unittest.main()
