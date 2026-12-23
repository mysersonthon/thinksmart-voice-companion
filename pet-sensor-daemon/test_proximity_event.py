# -*- coding: utf-8 -*-
"""
单元测试与断言套件: VCNL4200 接近事件广播与静默好奇探头联动 (Ticket 20)
严格遵循 Matt TDD 规范，验证轻量本地通道广播、SSE/API 响应、状态持久化与静默原则
"""

import json
import os
import sys
import tempfile
import time
import unittest
import urllib.request
from unittest.mock import MagicMock, patch

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)

from proximity_broadcaster import ProximityBroadcaster, ProximityState
from main import SensorDaemonApp
from vcnl4200 import VCNL4200


class TestProximityBroadcasterStateAndPublish(unittest.TestCase):
    """阶段 1: 接近事件状态机、订阅回调与文件持久化测试"""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.state_file = os.path.join(self.temp_dir.name, "proximity.json")
        self.broadcaster = ProximityBroadcaster(
            port=0,
            state_file_path=self.state_file,
            enable_http=False,
        )

    def tearDown(self):
        self.broadcaster.stop()
        self.temp_dir.cleanup()

    def test_initial_state_is_far_and_silent(self):
        """断言: 初始状态为远离 (is_near=False) 且标记 silent=True"""
        state = self.broadcaster.get_state()
        self.assertFalse(state["is_near"])
        self.assertEqual(state["distance"], 0.0)
        self.assertTrue(state["silent"], "红线约束: 接近感知必须保持静默")

    def test_publish_near_triggers_subscribers(self):
        """断言: 接近事件触发时所有订阅者接收到最新状态"""
        received = []
        unsubscribe = self.broadcaster.subscribe(lambda s: received.append(s))

        new_state = self.broadcaster.publish(is_near=True, distance=480.0)
        self.assertTrue(new_state["is_near"])
        self.assertEqual(new_state["distance"], 480.0)
        self.assertTrue(new_state["silent"])
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0]["distance"], 480.0)

        # 取消订阅后不再接收更新
        unsubscribe()
        self.broadcaster.publish(is_near=False, distance=50.0)
        self.assertEqual(len(received), 1)

    def test_publish_writes_state_file_atomically(self):
        """断言: 接近状态原子写入磁盘状态文件，供本地进程零延迟读取"""
        self.broadcaster.publish(is_near=True, distance=520.0)
        self.assertTrue(os.path.exists(self.state_file))

        with open(self.state_file, "r", encoding="utf-8") as f:
            saved_data = json.load(f)

        self.assertTrue(saved_data["is_near"])
        self.assertEqual(saved_data["distance"], 520.0)
        self.assertTrue(saved_data["silent"])


class TestProximityBroadcasterHttpAndSSE(unittest.TestCase):
    """阶段 2: 嵌入式轻量 HTTP/SSE 状态通道网络测试"""

    def setUp(self):
        # 绑定随机空闲端口 (port=0) 避免端口冲突
        self.broadcaster = ProximityBroadcaster(port=0, enable_http=True)
        self.broadcaster.start()
        self.port = self.broadcaster.server_port
        self.base_url = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        self.broadcaster.stop()

    def test_get_proximity_api_json_and_cors(self):
        """断言: GET /api/proximity 返回合规 JSON 状态并携带 CORS 跨域响应头"""
        self.broadcaster.publish(is_near=True, distance=380.0)

        url = f"{self.base_url}/api/proximity"
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers.get("Access-Control-Allow-Origin"), "*")
            body = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(body["is_near"])
            self.assertEqual(body["distance"], 380.0)
            self.assertTrue(body["silent"])

    def test_post_proximity_api_injection(self):
        """断言: POST /api/proximity 支持单测/前端模拟注入接近事件"""
        url = f"{self.base_url}/api/proximity"
        payload = json.dumps({"is_near": True, "distance": 410.0}).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            self.assertEqual(resp.status, 200)

        current = self.broadcaster.get_state()
        self.assertTrue(current["is_near"])
        self.assertEqual(current["distance"], 410.0)

    def test_sse_events_stream_broadcast(self):
        """断言: GET /events 提供 SSE 流式推送，客户端即时捕获接近事件"""
        url = f"{self.base_url}/events"
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("text/event-stream", resp.headers.get("Content-Type"))

            # 初始帧校验
            initial_line = resp.readline().decode("utf-8").strip()
            self.assertTrue(initial_line.startswith("data:"))
            init_json = json.loads(initial_line[5:].strip())
            self.assertFalse(init_json["is_near"])

            # 触发广播更新
            self.broadcaster.publish(is_near=True, distance=490.0)

            # 读取第二帧更新
            # 跳过可能的空行
            line = resp.readline().decode("utf-8").strip()
            if not line:
                line = resp.readline().decode("utf-8").strip()
            self.assertTrue(line.startswith("data:"))
            event_json = json.loads(line[5:].strip())
            self.assertTrue(event_json["is_near"])
            self.assertEqual(event_json["distance"], 490.0)


class TestSensorDaemonBroadcasterIntegration(unittest.TestCase):
    """阶段 3: SensorDaemonApp 与广播器的全链路协同测试"""

    def setUp(self):
        self.mock_backlight = MagicMock()
        self.mock_watcher = MagicMock()
        self.mock_sensor = MagicMock(spec=VCNL4200)
        self.broadcaster = ProximityBroadcaster(port=0, enable_http=False)

    def tearDown(self):
        self.broadcaster.stop()

    def test_poll_step_publishes_near_and_far(self):
        """断言: 传感器读数跃升与回落时广播器同步广播接近与离开状态"""
        app = SensorDaemonApp(
            idle_timeout=10.0,
            backlight=self.mock_backlight,
            watcher=self.mock_watcher,
            sensor=self.mock_sensor,
            broadcaster=self.broadcaster,
        )

        # 1. 模拟手掌靠近 (550 > 300, is_detected=True)
        self.mock_sensor.read_proximity_filtered.return_value = (550, True)
        app._poll_step()
        state1 = self.broadcaster.get_state()
        self.assertTrue(state1["is_near"])
        self.assertEqual(state1["distance"], 550)
        self.assertTrue(state1["silent"])

        # 2. 模拟手掌离开 (30 < 300, is_detected=False)
        self.mock_sensor.read_proximity_filtered.return_value = (30, False)
        app._poll_step()
        state2 = self.broadcaster.get_state()
        self.assertFalse(state2["is_near"])
        self.assertEqual(state2["distance"], 30)

    def test_proximity_interaction_strictly_silent(self):
        """断言: 接近感应不调用任何非静默语音唤醒服务，严格执行静默原则"""
        app = SensorDaemonApp(
            idle_timeout=10.0,
            backlight=self.mock_backlight,
            watcher=self.mock_watcher,
            sensor=self.mock_sensor,
            broadcaster=self.broadcaster,
        )

        with patch("main.send_local_wake_event") as mock_wake:
            self.mock_sensor.read_proximity_filtered.return_value = (600, True)
            app._poll_step()
            # 正常感知广播不应触发语音 wake 接口
            mock_wake.assert_not_called()

    def test_motion_publish_and_api_endpoint(self):
        """断言: 广播器发布 motion 状态并通过 GET /api/motion 获取 (Ticket 32)"""
        broadcaster = ProximityBroadcaster(host="127.0.0.1", port=0, enable_http=True)
        broadcaster.start()
        port = broadcaster.server_port
        try:
            broadcaster.publish_motion(tilt="left", is_shaking=True, gx=-0.65, gy=-0.88, gz=0.1)
            url = f"http://127.0.0.1:{port}/api/motion"
            req = urllib.request.Request(url, method="GET")
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                self.assertEqual(resp.status, 200)
                data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(data["type"], "motion")
                self.assertEqual(data["tilt"], "left")
                self.assertTrue(data["is_shaking"])
                self.assertAlmostEqual(data["gx"], -0.65)
        finally:
            broadcaster.stop()


if __name__ == "__main__":
    unittest.main()
