"""The xiaozhi WebSocket protocol, as spoken by xiaozhi-hub-server.

Client → hub: hello (features mcp, Opus 16 kHz mono), listen start/stop, abort, mcp
replies, binary Opus frames. Hub → client: hello (session_id, its audio parameters), stt,
llm, tts start/sentence_start/stop, mcp requests, server, binary Opus frames.
"""
import asyncio
import json
import logging

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, ConnectionClosedOK

log = logging.getLogger(__name__)


class Hub:
    def __init__(self, url, device_id, client_id, token, on_json, on_audio, on_closed):
        self.url = url
        self.headers = {'Authorization': f'Bearer {token}', 'Protocol-Version': '1',
                        'Device-Id': device_id, 'Client-Id': client_id}
        self.on_json, self.on_audio, self.on_closed = on_json, on_audio, on_closed
        self.ws = None
        self.session_id = None
        self.audio_params = {'sample_rate': 24000, 'frame_duration': 60}
        self._reader = None
        self.features = {}
        self.close_reason = None

    @property
    def connected(self):
        return self.ws is not None

    @staticmethod
    def _build_hello_payload(speaker):
        hello = {
            'type': 'hello', 'version': 1, 'transport': 'websocket',
            'features': {'mcp': True, 'vad_end': True, 'ready_on_tts_start': True, 'long_dictation': True},
            'audio_params': {'format': 'opus', 'sample_rate': 16000, 'channels': 1, 'frame_duration': 20},
        }
        if speaker:
            hello['speaker'] = speaker
        return hello

    @staticmethod
    async def _await_hello(ws):
        try:
            while True:
                msg = await asyncio.wait_for(ws.recv(), timeout=10)
                if isinstance(msg, str):
                    data = json.loads(msg)
                    if data.get('type') == 'hello':
                        return data
        except Exception:
            await ws.close()
            raise

    async def connect(self, speaker=None):
        """Open the channel and exchange hellos; raises on failure."""
        ws = await connect(self.url, additional_headers=self.headers, open_timeout=5,
                           ping_interval=20, ping_timeout=20, close_timeout=3,
                           max_size=10 * 1024 * 1024, compression=None)
        self.session_id = None
        self.close_reason = None
        await ws.send(json.dumps(self._build_hello_payload(speaker), ensure_ascii=False))
        data = await self._await_hello(ws)
        self.session_id = data.get('session_id')
        self.audio_params.update(data.get('audio_params') or {})
        self.features = data.get('features') or {}   # vad_end: the hub tells when it recognised nothing
        self.ws = ws
        self._reader = asyncio.create_task(self._read(ws))
        log.info('connected to hub, session %s, audio %s', self.session_id, self.audio_params)

    def _mark_close_reason(self, reason):
        if self.close_reason is None:
            self.close_reason = reason

    async def _dispatch_ws_message(self, msg):
        if isinstance(msg, bytes):
            self.on_audio(msg)
            return
        try:
            data = json.loads(msg)
        except ValueError:
            return
        await self.on_json(data)

    async def _finalize_read(self, ws):
        if self.ws is ws:
            self.ws = None
            log.info('hub connection closed')
            await self.on_closed()
        await ws.close()   # after a handler error it is still open: don't leave the hub's session hanging

    async def _read(self, ws):
        try:
            async for msg in ws:
                await self._dispatch_ws_message(msg)
            self._mark_close_reason('server_close')
        except ConnectionClosedOK:
            self._mark_close_reason('server_close')
        except ConnectionClosed:
            self._mark_close_reason('error')
        except Exception:
            self._mark_close_reason('error')
            log.exception('hub reader failed')
        finally:
            await self._finalize_read(ws)

    async def send(self, msg):
        if self.ws is None:
            return False
        msg.setdefault('session_id', self.session_id)
        try:
            await self.ws.send(json.dumps(msg, ensure_ascii=False))
            return True
        except ConnectionClosed:
            return False

    async def send_audio(self, packet):
        if self.ws is not None:
            try:
                await self.ws.send(packet)
            except ConnectionClosed:
                pass

    async def close(self):
        self.close_reason = 'client_close'
        ws = self.ws
        if ws is not None:
            await ws.close()

    async def drop(self):
        """Close the channel quietly without firing on_closed()."""
        self.close_reason = 'client_drop'
        ws = self.ws
        if ws is not None:
            self.ws = None
            try:
                await ws.close()
            except (OSError, ConnectionClosed):
                log.debug('ignored ws close error on drop', exc_info=True)
