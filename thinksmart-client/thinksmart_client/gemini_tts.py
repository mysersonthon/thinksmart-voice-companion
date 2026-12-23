"""Deep module for chunked, interruptible Web Gemini TTS reading on ThinkSmart View."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import re
from collections.abc import Awaitable, Callable
from typing import Any

log = logging.getLogger(__name__)

MAX_TTS_CHUNK_CHARS = 180  # Safe margin below hub /kiosk/tts KIOSK_TTS_MAX_CHARS (200)
MAX_TTS_CHUNKS = 40
DEFAULT_GEMINI_SPEECH_GAIN = 0.85
DEFAULT_GEMINI_CHUNK_MAX_SECONDS = 90.0

_FENCED_CODE_RE = re.compile(r"(```|~~~)[^\n]*\n.*?\1", re.DOTALL)
_UNCLOSED_FENCE_RE = re.compile(r"(```|~~~)[^\n]*\n.*$", re.DOTALL)
_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_URL_RE = re.compile(r"https?://\S+")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$")
_TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
_HEADING_OR_QUOTE_RE = re.compile(r"^\s*(?:#{1,6}|>+)\s*", re.MULTILINE)
_LIST_MARKER_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+", re.MULTILINE)
_MD_EMPHASIS_RE = re.compile(r"[*_~]{1,3}")
_HR_RE = re.compile(r"^\s*([-*_])\1{2,}\s*$", re.MULTILINE)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？!?；;\n])")
_WHITESPACE_RE = re.compile(r"[ \t\r\f\v]+")
_MULTI_NL_RE = re.compile(r"\n{2,}")

_STOP_READING_PHRASES = frozenset({
    "停止", "停下", "停", "别念了", "不要念了", "别读了", "不要读了",
    "停止朗读", "别说了", "闭嘴", "安静", "暂停朗读",
})


def is_stop_reading_command(text: str) -> bool:
    """Return True if a short utterance solely requests stopping active reading."""
    cleaned = re.sub(r"[。！？!?，,、\s]+", "", str(text or "")).strip().lower()
    return cleaned in _STOP_READING_PHRASES


def _strip_markdown_tables(text: str) -> tuple[str, bool]:
    lines = text.splitlines()
    kept: list[str] = []
    has_table = False
    i = 0
    while i < len(lines):
        line = lines[i]
        is_header = _TABLE_ROW_RE.match(line) is not None
        is_sep_next = (i + 1 < len(lines)) and (_TABLE_SEP_RE.match(lines[i + 1]) is not None)
        if is_header and is_sep_next:
            has_table = True
            i += 2
            while i < len(lines) and _TABLE_ROW_RE.match(lines[i]):
                i += 1
            continue
        if _TABLE_SEP_RE.match(line):
            has_table = True
            i += 1
            continue
        kept.append(line)
        i += 1
    return "\n".join(kept), has_table


def _hard_split(segment: str, max_chars: int) -> list[str]:
    """Break an over-long sentence cleanly on commas or hard length boundary."""
    if len(segment) <= max_chars:
        return [segment]
    pieces: list[str] = []
    sub_parts = re.split(r"(?<=[，,、：:])", segment)
    buf = ""
    for part in sub_parts:
        if not part:
            continue
        if len(part) > max_chars:
            if buf:
                pieces.append(buf.strip())
                buf = ""
            for start in range(0, len(part), max_chars):
                chunk = part[start:start + max_chars].strip()
                if chunk:
                    pieces.append(chunk)
        elif len(buf) + len(part) <= max_chars:
            buf += part
        else:
            if buf.strip():
                pieces.append(buf.strip())
            buf = part
    if buf.strip():
        pieces.append(buf.strip())
    return pieces


def extract_spoken_chunks(
    markdown_text: str,
    max_chars: int = MAX_TTS_CHUNK_CHARS,
    max_chunks: int = MAX_TTS_CHUNKS,
) -> list[str]:
    """Clean Markdown into natural spoken Chinese chunks skipping code and tables."""
    raw = str(markdown_text or "").strip()
    if not raw:
        return []

    has_code = False
    if _FENCED_CODE_RE.search(raw):
        has_code = True
        raw = _FENCED_CODE_RE.sub("\n", raw)
    if _UNCLOSED_FENCE_RE.search(raw):
        has_code = True
        raw = _UNCLOSED_FENCE_RE.sub("\n", raw)

    raw, has_table = _strip_markdown_tables(raw)

    raw = _IMAGE_RE.sub("", raw)
    raw = _LINK_RE.sub(r"\1", raw)
    raw = _URL_RE.sub("", raw)
    raw = _HTML_TAG_RE.sub("", raw)
    raw = _HR_RE.sub("\n", raw)
    raw = _HEADING_OR_QUOTE_RE.sub("", raw)
    raw = _LIST_MARKER_RE.sub("", raw)
    raw = _INLINE_CODE_RE.sub(r"\1", raw)
    raw = _MD_EMPHASIS_RE.sub("", raw)
    raw = _WHITESPACE_RE.sub(" ", raw)
    raw = _MULTI_NL_RE.sub("\n", raw).strip()

    limit = max(20, int(max_chars))
    sentences: list[str] = []
    for part in _SENTENCE_SPLIT_RE.split(raw):
        cleaned = part.strip()
        if not cleaned:
            continue
        sentences.extend(_hard_split(cleaned, limit))

    if has_code and has_table:
        sentences.append("代码和表格已显示在屏幕上。")
    elif has_code:
        sentences.append("代码已显示在屏幕上。")
    elif has_table:
        sentences.append("表格已显示在屏幕上。")

    if not sentences:
        return []

    chunks: list[str] = []
    buf = ""
    for sentence in sentences:
        if not buf:
            buf = sentence
        elif len(buf) + len(sentence) <= limit:
            buf += sentence
        else:
            chunks.append(buf)
            buf = sentence
            if len(chunks) >= max_chunks:
                break
    if buf and len(chunks) < max_chunks:
        chunks.append(buf)
    return chunks


class GeminiSpeechCoordinator:
    """Single-active-session chunked TTS player with 1-chunk prefetch and instant cancel."""

    def __init__(
        self,
        synth_fn: Callable[[str, str | None], Awaitable[bytes | None]],
        play_chunk_fn: Callable[[bytes, asyncio.Event], Awaitable[None]],
        stop_audio_fn: Callable[[], Any] | None = None,
        publish_event: Callable[[str, dict[str, Any]], Any] | None = None,
        get_speaker_role: Callable[[], str | None] | None = None,
        wake_screen_fn: Callable[[], Any] | None = None,
        is_blocked_fn: Callable[[], bool] | None = None,
    ) -> None:
        self._synth = synth_fn
        self._play_chunk = play_chunk_fn
        self._stop_audio = stop_audio_fn
        self._publish = publish_event
        self._get_speaker_role = get_speaker_role
        self._wake_screen = wake_screen_fn
        self._is_blocked = is_blocked_fn

        self._session_id = 0
        self._task: asyncio.Task[None] | None = None
        self._stop_event: asyncio.Event | None = None
        self._state = "idle"
        self._chunk = 0
        self._total = 0

    def is_speaking(self) -> bool:
        return self._state == "speaking"

    def status(self) -> dict[str, Any]:
        return {
            "state": self._state,
            "chunk": self._chunk,
            "total": self._total,
            "session_id": self._session_id,
        }

    def _emit(self, reason: str = "") -> None:
        if self._publish is None:
            return
        payload = self.status()
        if reason:
            payload["reason"] = reason
        self._publish("gemini_tts", payload)

    async def _cancel_current(self, reason: str) -> None:
        task = self._task
        stop_event = self._stop_event
        was_active = (self._state == "speaking") or (task is not None and not task.done())
        self._task = None
        self._stop_event = None
        if stop_event is not None:
            stop_event.set()
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        if was_active and self._stop_audio is not None:
            try:
                self._stop_audio()
            except Exception:
                log.exception("failed to stop audio buffer for gemini_tts")
        if self._state != "idle":
            self._state = "idle"
            self._chunk = 0
            self._total = 0
            self._emit(reason=reason)

    async def speak(self, text: str) -> dict[str, Any]:
        """Start reading markdown reply aloud, replacing any active reading session."""
        chunks = extract_spoken_chunks(text)
        if not chunks:
            return {"ok": False, "error": "没有可朗读的文字内容", "chunks": 0}
        if self._is_blocked is not None and self._is_blocked():
            return {"ok": False, "error": "当前正在响铃或通话中，请稍后再朗读", "chunks": 0}

        if self._state == "speaking" or (self._task is not None and not self._task.done()):
            await self._cancel_current(reason="replaced")

        if self._wake_screen is not None:
            self._wake_screen()

        self._session_id += 1
        sid = self._session_id
        stop_event = asyncio.Event()
        self._stop_event = stop_event
        self._state = "speaking"
        self._chunk = 0
        self._total = len(chunks)
        self._emit(reason="started")

        self._task = asyncio.create_task(self._run_session(sid, chunks, stop_event))
        return {"ok": True, "session_id": sid, "chunks": len(chunks), "state": self._state}

    async def stop(self, reason: str = "user") -> dict[str, Any]:
        """Immediately stop active reading and flush buffered audio."""
        self._session_id += 1
        await self._cancel_current(reason=reason)
        return {"ok": True, "state": self._state, "reason": reason}

    async def _run_session(self, sid: int, chunks: list[str], stop_event: asyncio.Event) -> None:
        role = self._get_speaker_role() if self._get_speaker_role is not None else None
        reason = "completed"
        prefetch_task: asyncio.Task[bytes | None] | None = None
        try:
            prefetch_task = asyncio.create_task(self._synth(chunks[0], role))
            for idx, _chunk_text in enumerate(chunks):
                if stop_event.is_set() or sid != self._session_id:
                    reason = "cancelled"
                    return
                wav = await prefetch_task
                prefetch_task = None
                if stop_event.is_set() or sid != self._session_id:
                    reason = "cancelled"
                    return
                # Start synthesizing the next chunk while playing the current one
                if idx + 1 < len(chunks):
                    prefetch_task = asyncio.create_task(self._synth(chunks[idx + 1], role))
                if not wav:
                    log.warning("gemini_tts synth returned empty wav for chunk %d/%d", idx + 1, len(chunks))
                    continue
                self._chunk = idx + 1
                self._emit()
                await self._play_chunk(wav, stop_event)
        except asyncio.CancelledError:
            reason = "cancelled"
            raise
        except Exception:
            log.exception("gemini_tts session %d failed", sid)
            reason = "error"
        finally:
            if prefetch_task is not None and not prefetch_task.done():
                prefetch_task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await prefetch_task
            if sid == self._session_id and self._state == "speaking":
                self._state = "idle"
                self._chunk = 0
                self._total = 0
                self._task = None
                self._stop_event = None
                self._emit(reason=reason)
