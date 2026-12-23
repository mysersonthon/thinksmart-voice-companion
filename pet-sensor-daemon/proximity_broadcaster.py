# -*- coding: utf-8 -*-
"""
VCNL4200 接近事件广播器与轻量本地 HTTP/SSE 服务 (Ticket 20)
支持单播/多播订阅、原子状态落盘、SSE 流式推送与 REST 查询，严格遵循静默原则
"""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
import queue
import socket
import tempfile
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Union

from bma253 import MotionState
from voiceprint import VoiceprintState

logger = logging.getLogger("proximity-broadcaster")


class ProximityState:
    """接近事件不可变数据模型"""

    def __init__(
        self,
        is_near: bool = False,
        distance: float = 0.0,
        timestamp: Optional[float] = None,
        silent: bool = True,
    ) -> None:
        self.is_near = bool(is_near)
        self.distance = float(distance)
        self.timestamp = time.time() if timestamp is None else float(timestamp)
        self.silent = bool(silent)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": "proximity",
            "is_near": self.is_near,
            "distance": self.distance,
            "timestamp": self.timestamp,
            "silent": self.silent,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)


class _ProximityHTTPHandler(BaseHTTPRequestHandler):
    """轻量 HTTP/SSE 请求处理器"""

    def log_message(self, format_str: str, *args: Any) -> None:
        logger.debug(format_str, *args)

    def _send_cors_headers(self, status: int = 200, content_type: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def do_OPTIONS(self) -> None:
        self._send_cors_headers(204)
        self.end_headers()

    def do_GET(self) -> None:
        broadcaster: ProximityBroadcaster = getattr(self.server, "broadcaster", None)
        if not broadcaster:
            self._send_cors_headers(500)
            self.end_headers()
            self.wfile.write(b'{"error": "Server not initialized"}')
            return

        if self.path.startswith("/api/proximity"):
            self._handle_get_proximity(broadcaster)
        elif self.path.startswith("/api/motion"):
            self._handle_get_motion(broadcaster)
        elif self.path.startswith("/api/voiceprint"):
            self._handle_get_voiceprint(broadcaster)
        elif self.path.startswith("/api/orientation"):
            self._handle_get_orientation(broadcaster)
        elif self.path.startswith("/events"):
            self._handle_sse(broadcaster)
        else:
            self._send_cors_headers(404)
            self.end_headers()
            self.wfile.write(b'{"error": "Not Found"}')

    def _handle_get_proximity(self, broadcaster: "ProximityBroadcaster") -> None:
        state_dict = broadcaster.get_state()
        data = json.dumps(state_dict).encode("utf-8")
        self._send_cors_headers(200, "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle_get_motion(self, broadcaster: "ProximityBroadcaster") -> None:
        motion_dict = broadcaster.get_motion_state()
        data = json.dumps(motion_dict).encode("utf-8")
        self._send_cors_headers(200, "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle_get_voiceprint(self, broadcaster: "ProximityBroadcaster") -> None:
        vp_dict = broadcaster.get_voiceprint_state()
        data = json.dumps(vp_dict).encode("utf-8")
        self._send_cors_headers(200, "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle_get_orientation(self, broadcaster: "ProximityBroadcaster") -> None:
        data = json.dumps({"orientation": broadcaster.get_orientation()}).encode("utf-8")
        self._send_cors_headers(200, "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle_sse(self, broadcaster: "ProximityBroadcaster") -> None:
        self._send_cors_headers(200, "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()

        client_queue: queue.Queue = queue.Queue(maxsize=32)
        unsub = broadcaster.register_sse_queue(client_queue)

        try:
            # 发送首帧当前状态
            init_json = json.dumps(broadcaster.get_state())
            self.wfile.write(f"data: {init_json}\n\n".encode("utf-8"))
            self.wfile.flush()

            while not getattr(self.server, "_shutting_down", False):
                try:
                    event = client_queue.get(timeout=1.0)
                    msg = f"data: {json.dumps(event)}\n\n".encode("utf-8")
                    self.wfile.write(msg)
                    self.wfile.flush()
                except queue.Empty:
                    # 心跳保持
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            unsub()

    def do_POST(self) -> None:
        broadcaster: ProximityBroadcaster = getattr(self.server, "broadcaster", None)
        if not broadcaster:
            self._send_cors_headers(500)
            self.end_headers()
            return

        if self.path.startswith("/api/proximity"):
            self._handle_post_proximity(broadcaster)
        elif self.path.startswith("/api/voiceprint"):
            self._handle_post_voiceprint(broadcaster)
        elif self.path.startswith("/api/orientation"):
            self._handle_post_orientation(broadcaster)
        else:
            self._send_cors_headers(404)
            self.end_headers()

    def _handle_post_orientation(self, broadcaster: "ProximityBroadcaster") -> None:
        try:
            content_length = int(self.headers.get("Content-Length", 0))
            raw_body = self.rfile.read(content_length)
            payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
            orient = str(payload.get("orientation", "landscape"))
            broadcaster.set_orientation(orient)

            resp_data = json.dumps({"status": "ok", "orientation": broadcaster.get_orientation()}).encode("utf-8")
            self._send_cors_headers(200, "application/json")
            self.send_header("Content-Length", str(len(resp_data)))
            self.end_headers()
            self.wfile.write(resp_data)
        except Exception as err:
            logger.error("POST /api/orientation 解析异常: %s", err)
            self._send_cors_headers(400)
            self.end_headers()
            self.wfile.write(b'{"error": "Invalid Payload"}')

    def _handle_post_proximity(self, broadcaster: "ProximityBroadcaster") -> None:
        try:
            content_length = int(self.headers.get("Content-Length", 0))
            raw_body = self.rfile.read(content_length)
            payload = json.loads(raw_body.decode("utf-8"))
            is_near = bool(payload.get("is_near", False))
            distance = float(payload.get("distance", 0.0))
            broadcaster.publish(is_near=is_near, distance=distance)

            resp_data = b'{"status": "ok"}'
            self._send_cors_headers(200, "application/json")
            self.send_header("Content-Length", str(len(resp_data)))
            self.end_headers()
            self.wfile.write(resp_data)
        except Exception as err:
            logger.error("POST /api/proximity 解析异常: %s", err)
            self._send_cors_headers(400)
            self.end_headers()
            self.wfile.write(b'{"error": "Invalid Payload"}')

    def _handle_post_voiceprint(self, broadcaster: "ProximityBroadcaster") -> None:
        try:
            content_length = int(self.headers.get("Content-Length", 0))
            raw_body = self.rfile.read(content_length)
            payload = json.loads(raw_body.decode("utf-8"))
            vp = broadcaster.publish_voiceprint(payload)

            resp_data = json.dumps({"status": "ok", "voiceprint": vp}).encode("utf-8")
            self._send_cors_headers(200, "application/json")
            self.send_header("Content-Length", str(len(resp_data)))
            self.end_headers()
            self.wfile.write(resp_data)
        except Exception as err:
            logger.error("POST /api/voiceprint 解析异常: %s", err)
            self._send_cors_headers(400)
            self.end_headers()
            self.wfile.write(b'{"error": "Invalid Payload"}')


class ProximityBroadcaster:
    """
    VCNL4200 接近事件核心广播器
    提供内存发布订阅、原子状态文件落盘与嵌入式 HTTP/SSE 双工通道
    """

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 8765,
        state_file_path: Optional[str] = None,
        enable_http: bool = True,
    ) -> None:
        self.host = host
        self.port = port
        self.state_file_path = state_file_path
        self.enable_http = enable_http

        self._lock = threading.Lock()
        self._current_state = ProximityState()
        self._current_motion = MotionState()
        self._current_voiceprint = VoiceprintState()
        self._orientation = "landscape"
        self.on_orientation_changed: Optional[Callable[[str], None]] = None
        self._subscribers: List[Callable[[Dict[str, Any]], None]] = []
        self._sse_queues: List[queue.Queue] = []

        self._http_server: Optional[ThreadingHTTPServer] = None
        self._server_thread: Optional[threading.Thread] = None
        self.server_port: int = port

    def get_orientation(self) -> str:
        with self._lock:
            return self._orientation

    def set_orientation(self, orient: str) -> None:
        valid = "portrait" if str(orient).lower() == "portrait" else "landscape"
        with self._lock:
            self._orientation = valid
        if self.on_orientation_changed is not None:
            try:
                self.on_orientation_changed(valid)
            except Exception as e:
                logger.error("on_orientation_changed 回调异常: %s", e)

    def get_state(self, category: str = "proximity") -> Dict[str, Any]:
        """获取指定类别 (proximity / motion / voiceprint) 的当前状态字典副本"""
        with self._lock:
            if category == "motion":
                return self._current_motion.to_dict()
            if category == "voiceprint":
                return self._current_voiceprint.to_dict()
            return self._current_state.to_dict()

    def get_motion_state(self) -> Dict[str, Any]:
        """获取当前重力感应与晃动状态字典副本"""
        return self.get_state(category="motion")

    def get_voiceprint_state(self) -> Dict[str, Any]:
        """获取当前声纹角色识别状态字典副本"""
        return self.get_state(category="voiceprint")

    def subscribe(self, callback: Callable[[Dict[str, Any]], None]) -> Callable[[], None]:
        """注册内存状态回调并返回反注册闭包"""
        with self._lock:
            self._subscribers.append(callback)

        def unsubscribe() -> None:
            with self._lock:
                if callback in self._subscribers:
                    self._subscribers.remove(callback)

        return unsubscribe

    def register_sse_queue(self, q: queue.Queue) -> Callable[[], None]:
        """注册 SSE 客户端队列"""
        with self._lock:
            self._sse_queues.append(q)

        def unregister() -> None:
            with self._lock:
                if q in self._sse_queues:
                    self._sse_queues.remove(q)

        return unregister

    def _dispatch_dict(self, event_dict: Dict[str, Any]) -> None:
        """统一分发事件至本地回调与 SSE 客户端队列"""
        with self._lock:
            subscribers_snapshot = list(self._subscribers)
            queues_snapshot = list(self._sse_queues)

        for sub in subscribers_snapshot:
            try:
                sub(event_dict)
            except Exception as err:
                logger.warning("广播器回调执行异常: %s", err)

        for q in queues_snapshot:
            try:
                q.put_nowait(event_dict)
            except queue.Full:
                pass

    def publish_motion(
        self,
        tilt: str = "none",
        is_shaking: bool = False,
        gx: float = 0.0,
        gy: float = 0.0,
        gz: float = 0.0,
        timestamp: Optional[float] = None,
    ) -> Dict[str, Any]:
        """发布最新重力与晃动状态并通知全量通道"""
        motion = MotionState(
            tilt=tilt,
            is_shaking=is_shaking,
            gx=gx,
            gy=gy,
            gz=gz,
            timestamp=timestamp,
        )
        motion_dict = motion.to_dict()
        with self._lock:
            self._current_motion = motion
        self._dispatch_dict(motion_dict)
        return motion_dict

    def publish_voiceprint(self, voiceprint: Union[VoiceprintState, Dict[str, Any]]) -> Dict[str, Any]:
        """发布最新麦克风声纹角色识别状态并通知全量通道"""
        if isinstance(voiceprint, VoiceprintState):
            vp = voiceprint
        else:
            vp = VoiceprintState(
                role=str(voiceprint.get("role", "unknown")),
                f0=float(voiceprint.get("f0", 0.0)),
                confidence=float(voiceprint.get("confidence", 0.0)),
                energy=float(voiceprint.get("energy", -100.0)),
                prompt_inject=str(voiceprint.get("prompt_inject", "")),
                timestamp=voiceprint.get("timestamp"),
            )
        vp_dict = vp.to_dict()
        with self._lock:
            self._current_voiceprint = vp
        self._dispatch_dict(vp_dict)
        return vp_dict

    def publish(
        self,
        is_near: bool,
        distance: float,
        timestamp: Optional[float] = None,
    ) -> Dict[str, Any]:
        """发布最新接近状态并通知全量通道"""
        state = ProximityState(is_near=is_near, distance=distance, timestamp=timestamp, silent=True)
        state_dict = state.to_dict()

        with self._lock:
            self._current_state = state
        self._dispatch_dict(state_dict)

        # 2. 原子落盘状态文件
        if self.state_file_path:
            self._write_state_file_atomic(state_dict)

        return state_dict

    def _write_state_file_atomic(self, state_dict: Dict[str, Any]) -> None:
        """原子写入状态文件，消除并发读取冲突"""
        dir_name = os.path.dirname(os.path.abspath(self.state_file_path))
        os.makedirs(dir_name, exist_ok=True)

        tmp_fd, tmp_path = tempfile.mkstemp(dir=dir_name, prefix="prox_", suffix=".tmp")
        try:
            with os.fdopen(tmp_fd, "w", encoding="utf-8") as f:
                json.dump(state_dict, f, ensure_ascii=False)
            os.replace(tmp_path, self.state_file_path)
        except Exception as err:
            logger.warning("状态文件原子落盘失败: %s", err)
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    def start(self) -> None:
        """启动 HTTP/SSE 广播服务"""
        if not self.enable_http or self._http_server is not None:
            return

        server = ThreadingHTTPServer((self.host, self.port), _ProximityHTTPHandler)
        server.broadcaster = self  # type: ignore
        server._shutting_down = False  # type: ignore
        self._http_server = server
        self.server_port = server.server_address[1]

        self._server_thread = threading.Thread(
            target=server.serve_forever,
            daemon=True,
            name="ProximityHTTPServer",
        )
        self._server_thread.start()
        logger.info("接近事件 HTTP/SSE 服务已就绪: http://%s:%d", self.host, self.server_port)

    def stop(self) -> None:
        """安全停止 HTTP/SSE 服务与连接释放"""
        if self._http_server:
            self._http_server._shutting_down = True  # type: ignore
            self._http_server.shutdown()
            self._http_server.server_close()
            self._http_server = None

        if self._server_thread and self._server_thread.is_alive():
            self._server_thread.join(timeout=1.0)
            self._server_thread = None

        with self._lock:
            self._subscribers.clear()
            self._sse_queues.clear()
        logger.info("接近事件广播器已安全停止")
