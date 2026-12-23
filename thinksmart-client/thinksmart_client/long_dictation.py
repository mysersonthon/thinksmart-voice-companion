"""State machine for ThinkSmart Dad-mode long dictation (manual VAD bypass + live draft accumulation)."""

from __future__ import annotations

import re
import time
from collections.abc import Sequence
from typing import Literal

DictationStatus = Literal['idle', 'recording', 'committing']

ALLOWED_ROLE = 'dad'
_TRAILING_PUNCT = frozenset('，。！？；：、,.!?;:…')
_ASCII_TAIL_RE = re.compile(r'[A-Za-z0-9]$')
_ASCII_HEAD_RE = re.compile(r'^[A-Za-z0-9]')


def count_dictation_chars(text: str) -> int:
    """Return user-visible character count of the accumulated dictation draft."""
    return len(str(text or '').strip())


def merge_dictation_segments(segments: Sequence[str]) -> str:
    """Concatenate segmented transcripts into a readable draft without losing sentence flow."""
    out = ''
    for raw in segments:
        piece = str(raw or '').strip()
        if not piece:
            continue
        if not out:
            out = piece
            continue
        last_ch = out[-1]
        if last_ch in _TRAILING_PUNCT:
            if last_ch in ',.;:!?' and _ASCII_HEAD_RE.search(piece):
                out += ' '
            out += piece
        elif _ASCII_TAIL_RE.search(last_ch) and _ASCII_HEAD_RE.search(piece):
            out += f' {piece}'
        else:
            out += f'，{piece}'
    return out


class LongDictationManager:
    """Self-contained long dictation state machine isolated to Dad mode."""

    def __init__(self) -> None:
        self.enabled: bool = False
        self.status: DictationStatus = 'idle'
        self.segments: list[str] = []
        self.draft_text: str = ''
        self.char_count: int = 0
        self.started_at: float | None = None
        self.last_segment_at: float | None = None
        self.pause_count: int = 0
        self.recording_lock: bool = False

    @staticmethod
    def is_allowed(role: str | None) -> bool:
        """Long dictation is exclusively available in Dad mode."""
        return (role or '').strip().lower() == ALLOWED_ROLE

    @property
    def active(self) -> bool:
        """Whether a dictation capture or final flush is currently in progress."""
        return self.status in ('recording', 'committing')

    def set_enabled(self, enabled: bool, role: str | None) -> dict:
        """Toggle long dictation switch; forbids enabling outside Dad mode."""
        target = bool(enabled)
        if target and not self.is_allowed(role):
            self.enabled = False
            raise PermissionError('小螃蟹模式下已禁用长口述模式，请先切换到爸爸模式')
        self.enabled = target
        if not target and self.active:
            self.cancel()
        return self.view(role)

    def start(self, role: str | None, now: float | None = None) -> dict:
        """Enter recording state and acquire the dictation recording lock."""
        if not self.is_allowed(role):
            self.enabled = False
            self.cancel()
            raise PermissionError('小螃蟹模式下已禁用长口述模式，请先切换到爸爸模式')
        ts = time.monotonic() if now is None else float(now)
        self.enabled = True
        self.status = 'recording'
        self.segments = []
        self.draft_text = ''
        self.char_count = 0
        self.started_at = ts
        self.last_segment_at = None
        self.pause_count = 0
        self.recording_lock = True
        return self.view(role, now=ts)

    def append_segment(
        self,
        text: str,
        now: float | None = None,
        *,
        is_final: bool = False,
    ) -> dict | None:
        """Append an incremental ASR transcript chunk while recording or flushing."""
        if not self.active:
            return None
        cleaned = str(text or '').strip()
        ts = time.monotonic() if now is None else float(now)
        if not cleaned:
            if is_final:
                self.last_segment_at = ts
            return self.view(ALLOWED_ROLE, now=ts)
        self.segments.append(cleaned)
        if not is_final:
            self.pause_count += 1
        self.draft_text = merge_dictation_segments(self.segments)
        self.char_count = count_dictation_chars(self.draft_text)
        self.last_segment_at = ts
        return self.view(ALLOWED_ROLE, now=ts)

    def set_draft(self, text: str) -> dict:
        """Replace current draft text explicitly (e.g. from UI edit) and update char count."""
        cleaned = str(text or '').strip()
        self.segments = [cleaned] if cleaned else []
        self.draft_text = cleaned
        self.char_count = count_dictation_chars(cleaned)
        return self.view(ALLOWED_ROLE)

    def begin_commit(self) -> None:
        """Mark session as flushing the trailing audio segment before submission."""
        if self.active:
            self.status = 'committing'

    def commit(self) -> str:
        """Finalize and return the assembled text, resetting active state and releasing locks."""
        final_text = self.draft_text.strip()
        self._clear_session()
        return final_text

    def cancel(self) -> dict:
        """Abort current dictation, clear draft, and release recording lock cleanly."""
        self._clear_session()
        return self.view(ALLOWED_ROLE)

    def on_role_changed(self, role: str | None) -> bool:
        """Auto-disable and reset state machine when switching away from Dad mode."""
        if self.is_allowed(role):
            return False
        changed = self.enabled or self.active or self.recording_lock or bool(self.draft_text)
        self.enabled = False
        self._clear_session()
        return changed

    def _clear_session(self) -> None:
        self.status = 'idle'
        self.segments = []
        self.draft_text = ''
        self.char_count = 0
        self.started_at = None
        self.last_segment_at = None
        self.pause_count = 0
        self.recording_lock = False

    def view(self, role: str | None = ALLOWED_ROLE, now: float | None = None) -> dict:
        """Return a JSON-serializable snapshot for SSE state events and HTTP APIs."""
        allowed = self.is_allowed(role)
        cur = time.monotonic() if now is None else float(now)
        elapsed = 0.0
        if self.started_at is not None:
            elapsed = round(max(0.0, cur - self.started_at), 1)
        return {
            'allowed': allowed,
            'enabled': bool(self.enabled and allowed),
            'active': self.active,
            'status': self.status,
            'draft': self.draft_text,
            'char_count': self.char_count,
            'segment_count': len(self.segments),
            'segments': list(self.segments),
            'pause_count': self.pause_count,
            'elapsed_seconds': elapsed,
            'recording_lock': self.recording_lock,
        }
