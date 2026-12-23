"""Seam tests for GeminiSpeechCoordinator, markdown-to-speech chunking, HTTP endpoints, and wake barge-in."""
import asyncio
import sys
import types
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp.test_utils import TestClient, TestServer

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _stub_linux_audio_deps():
    if "soxr" not in sys.modules:
        soxr = types.ModuleType("soxr")
        soxr.resample = lambda x, *_a, **_kw: x
        sys.modules["soxr"] = soxr
    if "sounddevice" not in sys.modules:
        sd = types.ModuleType("sounddevice")
        sd.InputStream = MagicMock()
        sd.OutputStream = MagicMock()
        sd.default = MagicMock()
        sys.modules["sounddevice"] = sd
    if "thinksmart_client.opus" not in sys.modules:
        opus = types.ModuleType("thinksmart_client.opus")
        opus.Encoder = MagicMock()
        opus.Decoder = MagicMock()
        sys.modules["thinksmart_client.opus"] = opus
    if "thinksmart_client.speex_aec" not in sys.modules:
        speex = types.ModuleType("thinksmart_client.speex_aec")
        speex.LinearAec = MagicMock()
        sys.modules["thinksmart_client.speex_aec"] = speex
    if "fcntl" not in sys.modules:
        fcntl_mod = types.ModuleType("fcntl")
        fcntl_mod.ioctl = lambda *_a, **_kw: 0
        fcntl_mod.flock = lambda *_a, **_kw: 0
        fcntl_mod.LOCK_EX = 2
        fcntl_mod.LOCK_NB = 4
        fcntl_mod.LOCK_UN = 8
        sys.modules["fcntl"] = fcntl_mod
    if "sherpa_onnx" not in sys.modules:
        sys.modules["sherpa_onnx"] = types.ModuleType("sherpa_onnx")
    if "thinksmart_client.aec" not in sys.modules:
        aec = types.ModuleType("thinksmart_client.aec")
        aec.Aec = MagicMock()
        sys.modules["thinksmart_client.aec"] = aec


def test_extract_spoken_chunks_skips_code_and_tables_and_caps_length():
    from thinksmart_client.gemini_tts import extract_spoken_chunks

    md = (
        "## 结论\n"
        "这是**重要说明**，详细链接请看 [官方文档](https://example.com)。\n\n"
        "```python\n"
        "def very_long_code():\n"
        "    return 42\n"
        "```\n\n"
        "| 参数 | 默认值 |\n"
        "| --- | --- |\n"
        "| timeout | 30 |\n\n"
        + ("这是一段用来验证长文本切片上限的正常中文说明句子。" * 20)
    )
    chunks = extract_spoken_chunks(md, max_chars=180)
    assert len(chunks) >= 2
    assert all(0 < len(c) <= 180 for c in chunks)
    joined = "".join(chunks)
    assert "very_long_code" not in joined
    assert "timeout" not in joined
    assert "https://" not in joined
    assert "重要说明" in joined
    assert "代码和表格已显示在屏幕上" in joined


def test_extract_spoken_chunks_empty_and_code_only():
    from thinksmart_client.gemini_tts import extract_spoken_chunks

    assert extract_spoken_chunks("   \n\t ") == []
    only_code = extract_spoken_chunks("~~~js\nconsole.log('hi')\n~~~")
    assert only_code == ["代码已显示在屏幕上。"]


def test_coordinator_plays_chunks_in_order_and_emits_idle_on_complete():
    from thinksmart_client.gemini_tts import GeminiSpeechCoordinator

    async def _run():
        synthed = []
        played = []
        events = []
        stops = []

        async def synth(text, speaker=None):
            synthed.append((text, speaker))
            return text.encode("utf-8")

        async def play(wav, stop_event):
            played.append(wav.decode("utf-8"))
            await asyncio.sleep(0.01)

        coord = GeminiSpeechCoordinator(
            synth_fn=synth,
            play_chunk_fn=play,
            stop_audio_fn=lambda: stops.append(True),
            publish_event=lambda name, payload: events.append((name, payload)),
            get_speaker_role=lambda: "dad",
        )
        text = ("第一段测试内容。" * 25) + "最后一句。"
        res = await coord.speak(text)
        assert res["ok"] is True
        assert res["chunks"] >= 2
        assert coord.is_speaking() is True

        await asyncio.sleep(0.12)
        assert coord.is_speaking() is False
        assert len(played) == res["chunks"]
        assert [t for t, _ in synthed] == played
        assert all(s == "dad" for _, s in synthed)
        assert events[0][0] == "gemini_tts" and events[0][1]["state"] == "speaking"
        assert events[-1][0] == "gemini_tts" and events[-1][1]["state"] == "idle"
        assert events[-1][1]["reason"] == "completed"
        assert stops == []

    asyncio.run(_run())


def test_coordinator_stop_and_replace_cancel_old_audio_immediately():
    from thinksmart_client.gemini_tts import GeminiSpeechCoordinator

    async def _run():
        played = []
        stops = []
        events = []
        started_first = asyncio.Event()

        async def synth(text, speaker=None):
            return text.encode("utf-8")

        async def play(wav, stop_event):
            msg = wav.decode("utf-8")
            played.append(msg)
            started_first.set()
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=5.0)
            except asyncio.TimeoutError:
                pass

        coord = GeminiSpeechCoordinator(
            synth_fn=synth,
            play_chunk_fn=play,
            stop_audio_fn=lambda: stops.append(True),
            publish_event=lambda name, payload: events.append((name, payload)),
        )
        await coord.speak("旧回答第一句。")
        await asyncio.wait_for(started_first.wait(), timeout=1.0)

        # New speak replaces old session cleanly
        await coord.speak("新回答。")
        await asyncio.sleep(0.03)
        assert stops, "replacing active speech must trim audio buffer"

        # Explicit stop interrupts immediately and clears buffer
        stop_res = await coord.stop(reason="wake_word")
        assert stop_res["ok"] is True
        assert coord.is_speaking() is False
        assert events[-1][1]["state"] == "idle"
        assert events[-1][1]["reason"] == "wake_word"

    asyncio.run(_run())


def test_http_gemini_speak_and_stop_and_wake_barge_in():
    async def _run():
        _stub_linux_audio_deps()
        from thinksmart_client.app import Client, Events
        from thinksmart_client.gemini_tts import GeminiSpeechCoordinator
        from thinksmart_client.web import make_app

        c: Any = object.__new__(Client)
        c.cfg = {"follow_up_seconds": 15, "device_id": "ts-test"}
        c.events = Events()
        c.state = "idle"
        c.ui_mode = "gemini"
        c.ring = None
        c.preview = None
        c.models = {"current": None, "options": []}
        c.alarm_view = dict
        c.bt = MagicMock()
        c.bt.view.return_value = {}
        c.air = MagicMock()
        c.air.view.return_value = {}
        c.threads = {}
        c.view_entry = lambda: None
        c.status = lambda: {"state": c.state}
        c.audio = MagicMock()
        c.audio._streams = []
        c.audio.player.trim = MagicMock()
        c.hub_seen = 0.0
        c.screen = MagicMock()
        c.speaker = MagicMock()
        c.speaker.role = "dad"
        c._speaker_locked_in_session = False
        c._speaker_manual_idle_until = 0.0
        c._turn_audio = []
        c._turn_audio_samples = 0

        started = asyncio.Event()

        async def synth(text, speaker=None):
            return b"fakewav"

        async def play(wav, stop_event):
            started.set()
            await stop_event.wait()

        c._gemini_tts = GeminiSpeechCoordinator(
            synth_fn=synth,
            play_chunk_fn=play,
            stop_audio_fn=lambda: c.audio.player.trim(0),
            publish_event=lambda name, payload: c.events.publish(name, payload),
        )

        app = make_app(c)
        async with TestClient(TestServer(app)) as cli:
            bad = await cli.post("/api/gemini/speak", json={"text": "   "})
            assert bad.status == 400

            ok = await cli.post("/api/gemini/speak", json={"text": "你好，这是网页回答。"})
            assert ok.status == 200
            data = await ok.json()
            assert data["ok"] is True
            await asyncio.wait_for(started.wait(), timeout=1.0)

            st = await cli.get("/api/gemini/speak/status")
            assert st.status == 200
            assert (await st.json())["state"] == "speaking"

            # Wake word interrupts active Gemini reading immediately
            await c._prepare_wake()
            assert c._gemini_tts.is_speaking() is False
            c.audio.player.trim.assert_called_with(0)

            # Start again and stop via UI mode switch away from gemini
            await cli.post("/api/gemini/speak", json={"text": "再读一段。"})
            await asyncio.sleep(0.02)
            assert c._gemini_tts.is_speaking() is True
            sw = await cli.post("/api/ui-mode", json={"mode": "daily"})
            assert sw.status == 200
            assert c._gemini_tts.is_speaking() is False

    asyncio.run(_run())
