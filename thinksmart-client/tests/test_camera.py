"""Unit tests for thinksmart_client.camera (no hardware required)."""

import asyncio
import pathlib
import sys
import unittest

import numpy as np

_CLIENT_ROOT = str(pathlib.Path(__file__).resolve().parent.parent)
if _CLIENT_ROOT not in sys.path:
    sys.path.insert(0, _CLIENT_ROOT)

from thinksmart_client import camera  # noqa: E402


def _pack_raw10(arr_u16, stride=None):
    h, w = arr_u16.shape
    row_packed = (w // 4) * 5
    stride = stride or row_packed
    out = np.zeros((h, stride), dtype=np.uint8)
    g = arr_u16.reshape(h, w // 4, 4)
    out[:, :row_packed].reshape(h, w // 4, 5)[:, :, 0] = (g[:, :, 0] >> 2) & 0xFF
    out[:, :row_packed].reshape(h, w // 4, 5)[:, :, 1] = (g[:, :, 1] >> 2) & 0xFF
    out[:, :row_packed].reshape(h, w // 4, 5)[:, :, 2] = (g[:, :, 2] >> 2) & 0xFF
    out[:, :row_packed].reshape(h, w // 4, 5)[:, :, 3] = (g[:, :, 3] >> 2) & 0xFF
    out[:, :row_packed].reshape(h, w // 4, 5)[:, :, 4] = (
        (g[:, :, 0] & 0x03)
        | ((g[:, :, 1] & 0x03) << 2)
        | ((g[:, :, 2] & 0x03) << 4)
        | ((g[:, :, 3] & 0x03) << 6)
    )
    return out.tobytes()


class TestCamera(unittest.TestCase):
    def test_unpack_raw10_bit_exact_with_stride_padding(self):
        rng = np.random.default_rng(7)
        src = rng.integers(0, 1024, size=(4, 8), dtype=np.uint16)
        packed = _pack_raw10(src, stride=16)
        unpacked = camera.unpack_raw10_grbg(packed, width=8, height=4, stride=16)
        np.testing.assert_array_equal(unpacked, src)

    def test_unpack_raw10_rejects_short_buffer(self):
        with self.assertRaises(ValueError):
            camera.unpack_raw10_grbg(b"\x00" * 10, width=8, height=4)

    def test_raw10_to_rgb24_detects_dark_and_rotates(self):
        dark = np.full((8, 8), 64, dtype=np.uint16)
        u8, stats = camera.raw10_to_rgb24(dark)
        self.assertTrue(stats["likely_dark"])
        self.assertEqual(u8.shape, (4, 4, 3))

        bright = np.full((8, 8), 500, dtype=np.uint16)
        bright[0:2, 0:2] = 900  # top-left bright corner should move to bottom-right after 180 deg
        u8_b, stats_b = camera.raw10_to_rgb24(bright, rotate_180=True)
        self.assertFalse(stats_b["likely_dark"])
        self.assertGreater(u8_b[-1, -1].mean(), u8_b[0, 0].mean())

    def test_parse_video_node(self):
        sample = (
            "- entity 43: msm_vfe0_video0 (1 pad, 1 link)\n"
            "             type Node subtype V4L flags 0\n"
            "             device node name /dev/video2\n"
        )
        self.assertEqual(camera.parse_video_node(sample), "/dev/video2")
        self.assertEqual(camera.parse_video_node("nothing here"), camera.VIDEO_DEV)

    def test_take_photo_success_and_missing_vision_config(self):
        cmds = []
        uploads = []

        async def fake_runner(cmd, _timeout):
            cmds.append(cmd)
            if "--stream-to=" in " ".join(cmd):
                target = [a for a in cmd if a.startswith("--stream-to=")][0].split("=", 1)[1]
                arr = np.full((camera.HEIGHT, camera.WIDTH), 420, dtype=np.uint16)
                pathlib.Path(target).write_bytes(_pack_raw10(arr, stride=1632))
            return 0, b"", b""

        async def fake_encoder(rgb_u8, _timeout):
            self.assertEqual(rgb_u8.shape, (camera.HEIGHT // 2, camera.WIDTH // 2, 3))
            return b"\xff\xd8\xff\xe0FAKEJPEG\xff\xd9"

        async def fake_uploader(url, token, dev_id, cli_id, question, jpeg_bytes, _timeout):
            uploads.append((url, token, dev_id, cli_id, question, jpeg_bytes))
            return {"success": True, "action": "RESPONSE", "response": "桌上有个杯子"}

        cam = camera.Camera(
            device_id="94:08:53:2c:f0:4b",
            client_id="cid-1",
            runner=fake_runner,
            encoder=fake_encoder,
            uploader=fake_uploader,
        )

        missing = asyncio.run(cam.take_photo("这是什么", vision_url="", token=""))
        self.assertFalse(missing["success"])
        self.assertEqual(cmds, [])

        ok = asyncio.run(
            cam.take_photo("这是什么", vision_url="http://192.168.1.100:16688/mcp/vision/explain", token="jwt-1")
        )
        self.assertTrue(ok["success"])
        self.assertEqual(ok["response"], "桌上有个杯子")
        self.assertEqual(len(uploads), 1)
        self.assertEqual(uploads[0][0], "http://192.168.1.100:16688/mcp/vision/explain")
        self.assertEqual(uploads[0][1], "jwt-1")
        self.assertEqual(uploads[0][2], "94:08:53:2c:f0:4b")
        self.assertEqual(uploads[0][3], "cid-1")
        self.assertEqual(uploads[0][4], "这是什么")
        self.assertTrue(uploads[0][5].startswith(b"\xff\xd8"))
        self.assertTrue(any("media-ctl" in c[0] for c in cmds))
        self.assertTrue(any("v4l2-ctl" in c[0] for c in cmds))

    def test_take_photo_handles_capture_and_upload_errors(self):
        async def fail_runner(_cmd, _timeout):
            return 1, b"", b"device busy"

        async def ok_runner(cmd, _timeout):
            if "--stream-to=" in " ".join(cmd):
                target = [a for a in cmd if a.startswith("--stream-to=")][0].split("=", 1)[1]
                arr = np.full((camera.HEIGHT, camera.WIDTH), 64, dtype=np.uint16)
                pathlib.Path(target).write_bytes(_pack_raw10(arr, stride=1632))
            return 0, b"", b""

        async def ok_encoder(_rgb, _timeout):
            return b"\xff\xd8\xff\xd9"

        async def fail_uploader(*_args):
            raise RuntimeError("hub offline")

        cam_fail = camera.Camera(runner=fail_runner, encoder=ok_encoder, uploader=fail_uploader)
        res1 = asyncio.run(cam_fail.take_photo("看", vision_url="http://x", token="t"))
        self.assertFalse(res1["success"])
        self.assertIn("拍照失败", res1["message"])

        cam_up = camera.Camera(runner=ok_runner, encoder=ok_encoder, uploader=fail_uploader)
        res2 = asyncio.run(cam_up.take_photo("看", vision_url="http://x", token="t"))
        self.assertFalse(res2["success"])
        self.assertIn("上传图片识别失败", res2["message"])


if __name__ == "__main__":
    unittest.main()
