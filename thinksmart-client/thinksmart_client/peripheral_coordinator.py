"""Coordinator for peripheral orchestration: air monitor, Bluetooth speaker, and ambient greeting.

Keeps idle/sleep/mic/ring gating, alert speech cooldowns, SSE diff publishing,
Bluetooth ducking/ring-pause rules, and ambient greeting suppression behind a
small constructor-injectable interface with zero audio-driver dependencies.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

log = logging.getLogger(__name__)

DEFAULT_BACKGROUND_DUCKED = 0.2
DEFAULT_AIR_SPEECH_GAIN = 0.80
DEFAULT_AIR_SPEECH_MAX_SECONDS = 10.0
DEFAULT_BLUETOOTH_POLL_SECONDS = 0.1


class PeripheralCoordinator:
    """Deep module coordinating air alerts, Bluetooth ducking, and ambient greeting gating."""

    def __init__(
        self,
        *,
        get_state: Callable[[], str],
        is_hub_connected: Callable[[], bool],
        get_ring: Callable[[], Any],
        is_powering_off: Callable[[], bool],
        is_sleeping: Callable[[], bool],
        is_mic_on: Callable[[], bool],
        get_preview: Callable[[], Any] = lambda: None,
        get_player_buffered: Callable[[], float] = lambda: 0.0,
        set_background_target: Callable[[float], Any] | None = None,
        get_air: Callable[[], Any] = lambda: None,
        get_bt: Callable[[], Any] = lambda: None,
        get_speaker: Callable[[], Any] = lambda: None,
        get_speaker_role: Callable[[], str] = lambda: 'dad',
        publish_event: Callable[[str, Any], Any] | None = None,
        wake_screen_fn: Callable[[], Any] | None = None,
        play_sound_fn: Callable[[str], Any] | None = None,
        play_wav_fn: Callable[[bytes, float, float], Awaitable[Any]] | None = None,
        synth_fn: Callable[[str, str | None], Awaitable[bytes | None]] | None = None,
        save_config_fn: Callable[..., Any] | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], Awaitable[Any]] = asyncio.sleep,
        background_ducked: float = DEFAULT_BACKGROUND_DUCKED,
        alert_cooldown_seconds: float = 0.0,
    ) -> None:
        self._get_state = get_state
        self._is_hub_connected = is_hub_connected
        self._get_ring = get_ring
        self._is_powering_off = is_powering_off
        self._is_sleeping = is_sleeping
        self._is_mic_on = is_mic_on
        self._get_preview = get_preview
        self._get_player_buffered = get_player_buffered
        self._set_background_target = set_background_target
        self._get_air = get_air
        self._get_bt = get_bt
        self._get_speaker = get_speaker
        self._get_speaker_role = get_speaker_role
        self._publish_event = publish_event
        self._wake_screen = wake_screen_fn
        self._play_sound = play_sound_fn
        self._play_wav = play_wav_fn
        self._synth = synth_fn
        self._save_config = save_config_fn
        self._clock = clock
        self._sleep = sleep_fn
        self._background_ducked = float(background_ducked)
        self._alert_cooldown_seconds = max(0.0, float(alert_cooldown_seconds))

        self.ambient_suppressed_until: float = 0.0
        self._last_alert_spoken_at: dict[tuple[str, ...], float] = {}

    @staticmethod
    def air_core_view(view: Mapping[str, Any]) -> dict[str, Any]:
        """Strip volatile timestamp so SSE pushes only when air state/readings change."""
        return {k: v for k, v in view.items() if k != 'updated_at'}

    def is_speech_idle(self) -> bool:
        """Return True when the device is idle and free of conversation, ring, or shutdown."""
        return (
            self._get_state() == 'idle'
            and not self._is_hub_connected()
            and not self._get_ring()
            and not self._is_powering_off()
        )

    def can_play_ambient_greeting(self, wav: bytes | None) -> bool:
        return bool(wav) and self.is_speech_idle() and not self._is_sleeping()

    def is_ambient_ready(self) -> bool:
        if self._clock() < self.ambient_suppressed_until:
            return False
        speaker = self._get_speaker()
        if speaker is None:
            return False
        return bool(speaker.should_listen_ambient(
            is_idle=(self._get_state() == 'idle' and not self._is_hub_connected()),
            sleeping=self._is_sleeping(),
            mic_on=self._is_mic_on(),
            ringing=bool(self._get_ring()),
        ))

    def suppress_ambient(self, seconds: float) -> float:
        """Suppress ambient listening for `seconds`, reset activity/VAD if supported."""
        self.ambient_suppressed_until = self._clock() + max(0.0, float(seconds))
        speaker = self._get_speaker()
        if speaker is not None:
            if hasattr(speaker, 'mark_activity'):
                speaker.mark_activity()
            engine = getattr(speaker, 'engine', None)
            if engine is not None and hasattr(engine, 'reset_ambient_vad'):
                engine.reset_ambient_vad()
        return self.ambient_suppressed_until

    def _alert_in_cooldown(self, alert: Mapping[str, Any]) -> bool:
        if self._alert_cooldown_seconds <= 0.0:
            return False
        key = tuple(sorted(str(k) for k in alert.get('keys') or ()))
        last = self._last_alert_spoken_at.get(key)
        if last is None:
            return False
        return (self._clock() - last) < self._alert_cooldown_seconds

    def _mark_alert_spoken(self, alert: Mapping[str, Any]) -> None:
        if self._alert_cooldown_seconds <= 0.0:
            return
        key = tuple(sorted(str(k) for k in alert.get('keys') or ()))
        self._last_alert_spoken_at[key] = self._clock()

    async def play_air_speech(self, text: str, proactive: bool = True) -> bool:
        """Synthesise and play air report/alert speech safely over the local speaker."""
        wav = await self._synth(text, self._get_speaker_role()) if self._synth is not None else None
        if not self.is_speech_idle():
            return False
        if proactive and (self._is_sleeping() or not self._is_mic_on()):
            return False
        if wav:
            if self._play_wav is not None:
                await self._play_wav(wav, DEFAULT_AIR_SPEECH_GAIN, DEFAULT_AIR_SPEECH_MAX_SECONDS)
            return True
        if self._play_sound is not None:
            self._play_sound('report')
        return False

    async def deliver_air_alert(self, alert: Mapping[str, Any]) -> bool:
        """Publish screen highlight event and optionally speak the alert aloud."""
        if self._publish_event is not None:
            self._publish_event('air_alert', {
                'keys': alert['keys'],
                'level': alert['level'],
                'headline': alert['headline'],
                'advice': alert['advice'],
            })
        air = self._get_air()
        if air is None or not air.proactive_voice:
            return False
        if self._is_sleeping() or not self.is_speech_idle() or not self._is_mic_on():
            return False
        if self._alert_in_cooldown(alert):
            return False
        if self._wake_screen is not None:
            self._wake_screen()
        text = air.build_spoken_alert(alert, role=self._get_speaker_role())
        spoke = await self.play_air_speech(text, proactive=True)
        self._mark_alert_spoken(alert)
        return spoke

    async def air_step(self, prev_core: dict[str, Any]) -> dict[str, Any]:
        """Run one air-sensor poll step, pushing SSE diffs and delivering alerts."""
        try:
            air = self._get_air()
            if air is not None and air.enabled:
                await air.fetch_once()
                view = air.view()
                core = self.air_core_view(view)
                if core != prev_core:
                    prev_core = core
                    if self._publish_event is not None:
                        self._publish_event('air', view)
                alert = air.evaluate_alert()
                if alert:
                    await self.deliver_air_alert(alert)
        except Exception:
            log.exception('air monitor loop failed')
        return prev_core

    async def run_air_loop(self) -> None:
        air = self._get_air()
        prev_core = self.air_core_view(air.view()) if air is not None else {}
        while True:
            prev_core = await self.air_step(prev_core)
            air = self._get_air()
            poll_seconds = max(1.0, float(air.poll_seconds)) if air is not None else 5.0
            await self._sleep(poll_seconds)

    def set_air_settings(self, proactive_voice: bool | None = None, host: str | None = None) -> dict[str, Any]:
        """Update air sensor settings, persist to config, and push SSE update."""
        air = self._get_air()
        cfg_data = air.configure(proactive_voice=proactive_voice, host=host)
        if self._save_config is not None:
            self._save_config(air_sensor=cfg_data)
        view = air.view()
        if self._publish_event is not None:
            self._publish_event('air', view)
        return view

    async def speak_air_now(self) -> bool:
        """Speak the current air quality summary immediately if the device is idle."""
        if not self.is_speech_idle():
            return False
        if self._wake_screen is not None:
            self._wake_screen()
        text = self._get_air().build_spoken_report(self._get_speaker_role())
        return await self.play_air_speech(text, proactive=False)

    def background_target(self) -> float:
        """Phone Bluetooth music level: 0 when ringing/previewing, ducked when busy, else 1.0."""
        preview = self._get_preview()
        if self._get_ring() or (preview is not None and not preview.done()):
            return 0.0
        if self._get_state() != 'idle' or self._get_player_buffered() > 0:
            return self._background_ducked
        return 1.0

    async def bluetooth_step(self, paused_for: Any) -> Any:
        """Update background ducking level and pause streaming phone once per ring."""
        target = self.background_target()
        if self._set_background_target is not None:
            self._set_background_target(target)
        ring = self._get_ring()
        if ring and ring is not paused_for:
            paused_for = ring
            bt = self._get_bt()
            if bt is not None and bt.streaming():
                log.info('alarm: asking the phone to pause')
                await bt.pause()
        return paused_for

    async def run_bluetooth_loop(self) -> None:
        paused_for = None
        while True:
            await self._sleep(DEFAULT_BLUETOOTH_POLL_SECONDS)
            paused_for = await self.bluetooth_step(paused_for)

    async def bluetooth_control(
        self,
        enabled: bool | None = None,
        window: bool | None = None,
        remove: str | None = None,
        disconnect: str | None = None,
    ) -> bool:
        """Apply Bluetooth settings/commands from the page, persisting the enabled switch."""
        bt = self._get_bt()
        ok = True
        if enabled is not None:
            ok = await bt.set_enabled(bool(enabled))
            if self._save_config is not None:
                self._save_config(bluetooth=bool(enabled))
        if window is not None:
            ok = await bt.open_window(bool(window))
        if remove:
            ok = await bt.remove(remove)
        if disconnect:
            ok = await bt.disconnect(disconnect)
        return ok
