"""Front camera capture and vision upload for ThinkSmart View (s5kc505a / qcom-camss).

Pipeline verified on Linux 6.19.5 (CD-18781Y):
  s5kc505a 3-0037 -> msm_csiphy0 -> msm_csid0 -> msm_ispif0 -> msm_vfe0_rdi0 -> /dev/video0
Sensor outputs MIPI packed 10-bit Bayer GRBG (SGRBG10_1X10 / V4L2 'pgAA') at 1304x980
with hardware rotation=180 and black-level pedestal ~64.
"""
import asyncio
import logging
import os
import re
import tempfile
from pathlib import Path

import aiohttp
import numpy as np

log = logging.getLogger(__name__)

MEDIA_DEV = '/dev/media0'
VIDEO_DEV = '/dev/video0'
SENSOR_ENTITY = 's5kc505a 3-0037'
PIPELINE_ENTITIES = (
    SENSOR_ENTITY,
    'msm_csiphy0',
    'msm_csid0',
    'msm_ispif0',
    'msm_vfe0_rdi0',
)
WIDTH = 1304
HEIGHT = 980
PIXEL_FORMAT = 'pgAA'
MBUS_FORMAT = 'SGRBG10_1X10'
BLACK_LEVEL = 64.0
CAPTURE_SKIP_FRAMES = 4
DARK_SIGNAL_THRESHOLD = 5.0
NORMALIZE_FLOOR = 256.0
DEFAULT_CAPTURE_TIMEOUT = 12.0
DEFAULT_UPLOAD_TIMEOUT = 30.0
MAX_PHOTO_BYTES = 5 * 1024 * 1024


def unpack_raw10_grbg(raw_bytes, width=WIDTH, height=HEIGHT, stride=None):
    """Unpack MIPI CSI-2 RAW10 packed buffer into a uint16 (height, width) array."""
    row_packed = (width // 4) * 5
    if stride is None:
        if len(raw_bytes) < height * row_packed or len(raw_bytes) % height != 0:
            raise ValueError(f'unexpected RAW10 buffer size {len(raw_bytes)} for {width}x{height}')
        stride = len(raw_bytes) // height
    if stride < row_packed or len(raw_bytes) < height * stride:
        raise ValueError(f'RAW10 buffer too small: {len(raw_bytes)} < {height * stride}')

    data = np.frombuffer(raw_bytes, dtype=np.uint8, count=height * stride).reshape(height, stride)
    packed = data[:, :row_packed].reshape(height, width // 4, 5)
    out = np.empty((height, width), dtype=np.uint16)
    out[:, 0::4] = (packed[:, :, 0].astype(np.uint16) << 2) | (packed[:, :, 4] & 0x03)
    out[:, 1::4] = (packed[:, :, 1].astype(np.uint16) << 2) | ((packed[:, :, 4] >> 2) & 0x03)
    out[:, 2::4] = (packed[:, :, 2].astype(np.uint16) << 2) | ((packed[:, :, 4] >> 4) & 0x03)
    out[:, 3::4] = (packed[:, :, 3].astype(np.uint16) << 2) | ((packed[:, :, 4] >> 6) & 0x03)
    return out


def raw10_to_rgb24(raw_u16, black_level=BLACK_LEVEL, rotate_180=True):
    """Half-res GRBG Bayer demosaic -> RGB24 uint8 + basic frame brightness stats."""
    g1 = raw_u16[0::2, 0::2].astype(np.float32)
    r = raw_u16[0::2, 1::2].astype(np.float32)
    b = raw_u16[1::2, 0::2].astype(np.float32)
    g2 = raw_u16[1::2, 1::2].astype(np.float32)

    raw_mean = float(raw_u16.mean())
    raw_p95 = float(np.percentile(raw_u16, 95))
    raw_signal = max(0.0, raw_p95 - black_level)
    likely_dark = raw_signal < DARK_SIGNAL_THRESHOLD

    r_lin = np.maximum(r - black_level, 0.0)
    g_lin = np.maximum((g1 + g2) * 0.5 - black_level, 0.0)
    b_lin = np.maximum(b - black_level, 0.0)

    if not likely_dark:
        rm = max(float(r_lin.mean()), 1e-3)
        gm = max(float(g_lin.mean()), 1e-3)
        bm = max(float(b_lin.mean()), 1e-3)
        r_lin *= np.clip(gm / rm, 0.5, 2.0)
        b_lin *= np.clip(gm / bm, 0.5, 2.0)

    rgb = np.stack([r_lin, g_lin, b_lin], axis=-1)
    peak = max(float(np.percentile(rgb, 99.5)), NORMALIZE_FLOOR)
    rgb = np.clip(rgb / peak, 0.0, 1.0)
    rgb = np.power(rgb, 1.0 / 2.2)
    u8 = np.clip(rgb * 255.0 + 0.5, 0, 255).astype(np.uint8)
    if rotate_180:
        u8 = np.ascontiguousarray(u8[::-1, ::-1, :])
    stats = {
        'raw_mean': round(raw_mean, 2),
        'raw_p95': round(raw_p95, 2),
        'raw_signal': round(raw_signal, 2),
        'likely_dark': likely_dark,
        'jpeg_width': int(u8.shape[1]),
        'jpeg_height': int(u8.shape[0]),
    }
    return u8, stats


def parse_video_node(media_topology, entity_name='msm_vfe0_video0'):
    """Resolve a V4L2 video device path from `media-ctl -p` output."""
    pattern = re.compile(
        rf'entity\s+\d+:\s+{re.escape(entity_name)}\b.*?device node name\s+(\S+)',
        re.DOTALL,
    )
    match = pattern.search(media_topology or '')
    return match.group(1) if match else VIDEO_DEV


async def _default_runner(cmd, timeout=DEFAULT_CAPTURE_TIMEOUT):
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise TimeoutError(f'command timed out after {timeout:.1f}s: {cmd[0]}')
    return proc.returncode, stdout, stderr


async def _default_jpeg_encoder(rgb_u8, timeout=DEFAULT_CAPTURE_TIMEOUT):
    height, width, _ = rgb_u8.shape
    proc = await asyncio.create_subprocess_exec(
        'ffmpeg', '-y', '-loglevel', 'error',
        '-f', 'rawvideo', '-pix_fmt', 'rgb24',
        '-s', f'{width}x{height}',
        '-i', 'pipe:0',
        '-f', 'image2pipe', '-vcodec', 'mjpeg', '-q:v', '4',
        'pipe:1',
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(rgb_u8.tobytes()), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise TimeoutError(f'ffmpeg jpeg encode timed out after {timeout:.1f}s')
    if proc.returncode != 0 or not stdout.startswith(b'\xff\xd8'):
        detail = stderr.decode('utf-8', 'replace').strip()
        raise RuntimeError(f'JPEG encode failed (rc={proc.returncode}): {detail or "empty output"}')
    return stdout


async def _default_uploader(vision_url, token, device_id, client_id, question, jpeg_bytes, timeout):
    # VisionHandler.handle_post reads multipart fields positionally: question first, image second.
    form = aiohttp.FormData()
    form.add_field('question', question)
    form.add_field('file', jpeg_bytes, filename='photo.jpg', content_type='image/jpeg')
    headers = {
        'Authorization': f'Bearer {token}',
        'Device-Id': device_id,
        'Client-Id': client_id,
    }
    client_timeout = aiohttp.ClientTimeout(total=timeout)
    async with aiohttp.ClientSession(timeout=client_timeout) as session:
        async with session.post(vision_url, data=form, headers=headers) as resp:
            text = await resp.text()
            if resp.status != 200:
                raise RuntimeError(f'视觉接口返回 HTTP {resp.status}: {text[:160]}')
            import json
            return json.loads(text)


class Camera:
    """Serialized capture + JPEG encode + hub vision upload helper."""

    def __init__(
        self,
        device_id='',
        client_id='',
        *,
        media_dev=MEDIA_DEV,
        video_dev=VIDEO_DEV,
        runner=None,
        encoder=None,
        uploader=None,
        capture_timeout=DEFAULT_CAPTURE_TIMEOUT,
        upload_timeout=DEFAULT_UPLOAD_TIMEOUT,
    ):
        self.device_id = device_id
        self.client_id = client_id
        self.media_dev = media_dev
        self.video_dev = video_dev
        self._runner = runner or _default_runner
        self._encoder = encoder or _default_jpeg_encoder
        self._uploader = uploader or _default_uploader
        self.capture_timeout = capture_timeout
        self.upload_timeout = upload_timeout
        self._lock = asyncio.Lock()

    async def _run_checked(self, cmd, label):
        rc, stdout, stderr = await self._runner(cmd, self.capture_timeout)
        if rc != 0:
            detail = stderr.decode('utf-8', 'replace').strip() or stdout.decode('utf-8', 'replace').strip()
            raise RuntimeError(f'{label} failed (rc={rc}): {detail[:200]}')
        return stdout

    async def _configure_pipeline(self):
        fmt = f'{MBUS_FORMAT}/{WIDTH}x{HEIGHT}'
        for entity in PIPELINE_ENTITIES:
            await self._run_checked(
                ['media-ctl', '-d', self.media_dev, '-V', f'"{entity}":0 [fmt:{fmt} field:none]'],
                f'media-ctl format {entity}',
            )
        links = ','.join([
            '"msm_csiphy0":1->"msm_csid0":0[1]',
            '"msm_csid0":1->"msm_ispif0":0[1]',
            '"msm_ispif0":1->"msm_vfe0_rdi0":0[1]',
        ])
        await self._run_checked(['media-ctl', '-d', self.media_dev, '-l', links], 'media-ctl link')

    async def _resolve_video_dev(self):
        if self.video_dev:
            return self.video_dev
        out = await self._run_checked(['media-ctl', '-p', '-d', self.media_dev], 'media-ctl probe')
        return parse_video_node(out.decode('utf-8', 'replace'))

    async def capture_jpeg(self):
        """Capture one frame and return (jpeg_bytes, stats). Never leaves image files on disk."""
        async with self._lock:
            await self._configure_pipeline()
            video_dev = await self._resolve_video_dev()
            fd, tmp_path = tempfile.mkstemp(prefix='ts_cam_', suffix='.raw')
            os.close(fd)
            try:
                await self._run_checked(
                    [
                        'v4l2-ctl', '-d', video_dev,
                        f'--set-fmt-video=width={WIDTH},height={HEIGHT},pixelformat={PIXEL_FORMAT}',
                    ],
                    'v4l2-ctl set-fmt',
                )
                await self._run_checked(
                    [
                        'v4l2-ctl', '-d', video_dev,
                        '--stream-mmap=4',
                        f'--stream-skip={CAPTURE_SKIP_FRAMES}',
                        '--stream-count=1',
                        f'--stream-to={tmp_path}',
                    ],
                    'v4l2-ctl capture',
                )
                raw_bytes = Path(tmp_path).read_bytes()
            finally:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

            raw_u16 = unpack_raw10_grbg(raw_bytes, width=WIDTH, height=HEIGHT)
            rgb_u8, stats = raw10_to_rgb24(raw_u16)
            if stats['likely_dark']:
                log.warning(
                    'camera frame appears dark/covered: raw_mean=%.2f raw_p95=%.2f',
                    stats['raw_mean'], stats['raw_p95'],
                )
            jpeg_bytes = await self._encoder(rgb_u8, self.capture_timeout)
            if not jpeg_bytes or len(jpeg_bytes) > MAX_PHOTO_BYTES:
                raise RuntimeError(f'invalid JPEG size: {len(jpeg_bytes)} bytes')
            stats['jpeg_bytes'] = len(jpeg_bytes)
            log.info(
                'camera capture ok: %dx%d %d bytes raw_mean=%.2f dark=%s',
                stats['jpeg_width'], stats['jpeg_height'], stats['jpeg_bytes'],
                stats['raw_mean'], stats['likely_dark'],
            )
            return jpeg_bytes, stats

    async def take_photo(self, question, *, vision_url, token):
        """Capture a photo and ask the hub's /mcp/vision/explain endpoint to analyze it."""
        if not vision_url or not token:
            return {'success': False, 'message': '未收到网关下发的视觉识别地址或凭证，暂时无法看图'}
        try:
            jpeg_bytes, stats = await self.capture_jpeg()
        except Exception as exc:  # noqa: BLE001
            log.warning('camera capture failed: %s', exc)
            return {'success': False, 'message': f'摄像头拍照失败：{exc}'}

        try:
            result = await self._uploader(
                vision_url, token, self.device_id, self.client_id, question, jpeg_bytes, self.upload_timeout,
            )
        except Exception as exc:  # noqa: BLE001
            log.warning('vision upload failed: %s', exc)
            return {'success': False, 'message': f'上传图片识别失败：{exc}'}

        if isinstance(result, dict) and stats.get('likely_dark') and result.get('success'):
            result.setdefault('note', '画面光线很暗或镜头可能被挡住了')
        return result
