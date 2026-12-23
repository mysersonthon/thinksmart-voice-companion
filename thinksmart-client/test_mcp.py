"""Unit tests for thinksmart_client.mcp tool dispatch and handlers (stdlib only)."""

import asyncio
import json
import pathlib
import sys
import types
import unittest
from unittest import mock

_CLIENT_ROOT = str(pathlib.Path(__file__).resolve().parent)
if _CLIENT_ROOT not in sys.path:
    sys.path.insert(0, _CLIENT_ROOT)

from thinksmart_client import mcp  # noqa: E402


class _FakeClient:
    def __init__(self) -> None:
        self.volume = 55
        self.sleep = {"enabled": False, "start": "22:00", "end": "07:00"}
        self.sleeping = False
        self.level = 70
        self.alarm_volume = 80
        self.speaker = types.SimpleNamespace(view=lambda: {"role": "dad", "label": "爸爸"})
        self.vision_config = {"url": "", "token": ""}
        self.camera = types.SimpleNamespace(take_photo=self._take_photo)
        self.last_photo_call = None
        self.items = [
            {"id": 1, "kind": "alarm", "type": "alarm", "label": "起床", "when": "07:00", "in": "1h", "repeat": "daily"},
            {"id": 2, "kind": "timer", "type": "timer", "label": "泡茶", "when": "10:05", "in": "5m", "repeat": ""},
        ]
        self.synced = True
        self.snooze_result = [{"id": 1, "type": "alarm", "when": "07:10", "in": "10m"}]

    async def set_volume(self, vol, _source):
        self.volume = int(vol)
        return self.volume

    async def device_volume(self):
        return self.volume

    async def set_sleep(self, enabled=None, start=None, end=None):
        self.sleep = {"enabled": bool(enabled), "start": start or "22:00", "end": end or "07:00"}
        return self.sleep

    async def set_brightness(self, level=None, change=None):
        if level is not None:
            self.level = int(level)
        elif change is not None:
            self.level += int(change)
        return {"level": self.level, "dimmed": False}

    def brightness(self):
        return {"level": self.level, "dimmed": False}

    async def create_alarm(self, **kwargs):
        return {"id": 9, "type": kwargs.get("kind"), "label": kwargs.get("label"), "when": "07:00", "in": "8h", "repeat": "daily"}

    def alarm_view(self):
        return {"items": list(self.items), "missed": [], "synced": self.synced}

    async def delete_alarm(self, aid):
        for item in self.items:
            if item["id"] == aid:
                return item
        return None

    async def snooze_alarm(self, minutes):
        if not self.snooze_result:
            return []
        return [{**self.snooze_result[0], "in": f"{minutes}m"}]

    async def set_alarm_volume(self, volume=None, change=None):
        if volume is not None:
            self.alarm_volume = int(volume)
        elif change is not None:
            self.alarm_volume += int(change)
        return self.alarm_volume

    async def select_speaker(self, role, source="mcp"):
        if role not in ("dad", "crab"):
            raise ValueError("invalid role")
        return {"role": role, "label": "爸爸" if role == "dad" else "小螃蟹"}

    async def switch_mode(self, mode):
        if mode not in ("daily", "gemini", "agy"):
            raise ValueError("invalid mode")
        return {"mode": mode}

    def set_vision_config(self, url, token):
        self.vision_config = {"url": str(url or "").strip(), "token": str(token or "").strip()}

    async def _take_photo(self, question, *, vision_url, token):
        self.last_photo_call = (question, vision_url, token)
        return {"success": True, "action": "RESPONSE", "response": "一个白色杯子"}


class TestThinkSmartMcp(unittest.TestCase):
    def _call(self, payload, client=None):
        return asyncio.run(mcp.handle(payload, client=client))

    def _call_tool(self, client, name, arguments=None):
        resp = self._call(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments or {}}},
            client=client,
        )
        return resp

    def test_protocol_methods_and_tool_inventory(self) -> None:
        self.assertIsNone(self._call({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        client = _FakeClient()
        init = self._call(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"capabilities": {"vision": {"url": "http://hub/mcp/vision/explain", "token": "tok"}}},
            },
            client=client,
        )
        self.assertEqual(init["result"]["serverInfo"]["name"], "thinksmart-client")
        self.assertEqual(client.vision_config, {"url": "http://hub/mcp/vision/explain", "token": "tok"})

        listed = self._call({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = [t["name"] for t in listed["result"]["tools"]]
        self.assertEqual(len(names), 16)
        self.assertIn("self.camera.take_photo", names)
        self.assertIn("self.ui.switch_mode", names)
        self.assertNotIn("self.air.get_status", names)

        bad_method = self._call({"jsonrpc": "2.0", "id": 3, "method": "foo/bar"})
        self.assertIn("Method not implemented", bad_method["error"]["message"])

        no_client = self._call_tool(None, "self.audio_speaker.get_volume")
        self.assertIn("Unknown tool", no_client["error"]["message"])

        removed = self._call_tool(_FakeClient(), "self.air.get_status")
        self.assertIn("Unknown tool", removed["error"]["message"])

    def test_all_fourteen_handlers_and_error_paths(self) -> None:
        client = _FakeClient()
        cases = [
            ("self.audio_speaker.set_volume", {"volume": 40}, lambda d: d["volume"] == 40),
            ("self.audio_speaker.get_volume", {}, lambda d: d["volume"] == 40),
            ("self.sleep_mode.set", {"enabled": True, "start": "23:00", "end": "07:00"}, lambda d: d["sleep"]["enabled"]),
            ("self.sleep_mode.get", {}, lambda d: d["active"] is False),
            ("self.screen.set_brightness", {"change": -10}, lambda d: d["level"] == 60),
            ("self.screen.get_brightness", {}, lambda d: d["level"] == 60),
            ("self.alarm.create", {"kind": "alarm", "time": "07:00", "repeat": "daily", "label": "早起"}, lambda d: d["id"] == 9),
            ("self.alarm.list", {"kind": "alarm"}, lambda d: len(d["items"]) == 1),
            ("self.alarm.cancel", {"id": 1}, lambda d: d["success"] is True and len(d["cancelled"]) == 1),
            ("self.alarm.cancel", {"id": 999}, lambda d: d["success"] is False),
            ("self.alarm.cancel", {"all": True, "kind": "timer"}, lambda d: d["success"] is True),
            ("self.alarm.snooze", {"minutes": 15}, lambda d: d["success"] is True and d["minutes"] == 15),
            ("self.alarm.set_volume", {"volume": 65}, lambda d: d["volume"] == 65),
            ("self.alarm.get_volume", {}, lambda d: d["volume"] == 65),
            ("self.speaker.switch", {"role": "crab"}, lambda d: d["role"] == "crab"),
            ("self.speaker.get", {}, lambda d: d["role"] == "dad"),
            ("self.camera.take_photo", {"question": "手里是什么"}, lambda d: d["success"] is True and "杯子" in d["response"]),
            ("self.ui.switch_mode", {"mode": "gemini"}, lambda d: d["success"] is True and d["mode"] == "gemini"),
            ("self.ui.switch_mode", {"mode": "agy"}, lambda d: d["success"] is True and d["mode"] == "agy"),
            ("self.ui.switch_mode", {"mode": "daily"}, lambda d: d["success"] is True and d["mode"] == "daily"),
        ]
        for name, args, check in cases:
            resp = self._call_tool(client, name, args)
            self.assertFalse(resp["result"]["isError"], f"{name} returned error: {resp}")
            data = json.loads(resp["result"]["content"][0]["text"])
            self.assertTrue(check(data), f"{name} unexpected data: {data}")

        # Unsynced alarm list note & empty snooze branch
        client.synced = False
        unsynced = json.loads(self._call_tool(client, "self.alarm.list")["result"]["content"][0]["text"])
        self.assertIn("note", unsynced)

        client.snooze_result = []
        no_snooze = json.loads(self._call_tool(client, "self.alarm.snooze")["result"]["content"][0]["text"])
        self.assertFalse(no_snooze["success"])

        # Handler exception branch (missing id/all in cancel, invalid role in switch)
        bad_cancel = self._call_tool(client, "self.alarm.cancel", {})
        self.assertTrue(bad_cancel["result"]["isError"])
        bad_role = self._call_tool(client, "self.speaker.switch", {"role": "invalid"})
        self.assertTrue(bad_role["result"]["isError"])
        bad_mode = self._call_tool(client, "self.ui.switch_mode", {"mode": "invalid"})
        self.assertTrue(bad_mode["result"]["isError"])

    def test_wpctl_volume_helpers(self) -> None:
        async def _fake_wpctl(*args):
            return "Volume: 0.42\n" if args[0] == "get-volume" else ""

        with mock.patch.object(mcp, "_wpctl", side_effect=_fake_wpctl) as patched:
            self.assertEqual(asyncio.run(mcp.get_volume()), 42)
            asyncio.run(mcp.set_volume(120))
            patched.assert_any_call("set-volume", "@DEFAULT_AUDIO_SINK@", "1.00")


if __name__ == "__main__":
    unittest.main()
