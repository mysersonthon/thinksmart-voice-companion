# -*- coding: utf-8 -*-
"""
单元测试与断言套件: 桌面萌宠主守护服务入口 (main.py)
覆盖 SensorDaemonApp 启停、信号响应、接近轮询步进与唤醒 HTTP 发送
"""

import os
import signal
import sys
import unittest
from unittest.mock import MagicMock, patch

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)

from main import SensorDaemonApp, main, send_local_wake_event
from vcnl4200 import VCNL4200


class TestMainApp(unittest.TestCase):
    """测试 SensorDaemonApp 入口服务逻辑"""

    def setUp(self):
        self.mock_backlight = MagicMock()
        self.mock_watcher = MagicMock()
        self.mock_sensor = MagicMock(spec=VCNL4200)

    def test_send_local_wake_event_success(self):
        """断言: 唤醒 HTTP POST 请求响应 200 返回 True"""
        mock_resp = MagicMock()
        mock_resp.status = 200
        with patch("urllib.request.urlopen") as mock_open:
            mock_open.return_value.__enter__.return_value = mock_resp
            result = send_local_wake_event("http://mock/wake")
            self.assertTrue(result)

    def test_send_local_wake_event_error(self):
        """断言: 唤醒 HTTP 请求异常优雅返回 False"""
        with patch("urllib.request.urlopen", side_effect=Exception("network down")):
            result = send_local_wake_event("http://mock/wake")
            self.assertFalse(result)

    def test_app_init_with_sensor(self):
        """断言: 传入 sensor 时正常挂载并构建 SleepDaemon"""
        app = SensorDaemonApp(
            idle_timeout=60.0,
            backlight=self.mock_backlight,
            watcher=self.mock_watcher,
            sensor=self.mock_sensor,
        )
        self.assertEqual(app.idle_timeout, 60.0)
        self.assertEqual(app.sensor, self.mock_sensor)
        self.assertIsNotNone(app.daemon)

    def test_app_init_sensor_fallback(self):
        """断言: SMBus 不可用时优雅降级 sensor 为 None"""
        with patch("main.SMBusAdapter", side_effect=ImportError("No SMBus")):
            app = SensorDaemonApp(
                idle_timeout=10.0,
                backlight=self.mock_backlight,
                watcher=self.mock_watcher,
            )
            self.assertIsNone(app.sensor)

    def test_on_ui_event_proximity_wake_must_be_strictly_silent(self):
        """断言: UI 事件为 proximity_wake 时必须严格静默，绝对严禁触发语音唤醒 (send_local_wake_event)"""
        app = SensorDaemonApp(
            idle_timeout=10.0,
            backlight=self.mock_backlight,
            watcher=self.mock_watcher,
            sensor=self.mock_sensor,
        )
        with patch("main.send_local_wake_event") as mock_wake:
            app._on_ui_event({"type": "proximity_wake"})
            # 严格静默红线：send_local_wake_event 调用次数必须为 0，严禁乱出声
            mock_wake.assert_not_called()

        with patch("main.send_local_wake_event") as mock_wake2:
            app._on_ui_event({"type": "other_event"})
            mock_wake2.assert_not_called()

    def test_poll_step_detected(self):
        """断言: 接近传感器检测到手势时通知 daemon"""
        self.mock_sensor.read_proximity_filtered.return_value = (550, True)
        app = SensorDaemonApp(
            idle_timeout=10.0,
            backlight=self.mock_backlight,
            watcher=self.mock_watcher,
            sensor=self.mock_sensor,
        )
        app.daemon.notify_activity = MagicMock()
        app._poll_step()
        app.daemon.notify_activity.assert_called_once_with("proximity", {"distance": 550})

    def test_poll_step_not_detected_or_exception(self):
        """断言: 未检出或发生单次异常时不阻断，并正确维护异常计数"""
        self.mock_sensor.read_proximity_filtered.return_value = (20, False)
        app = SensorDaemonApp(
            idle_timeout=10.0,
            backlight=self.mock_backlight,
            watcher=self.mock_watcher,
            sensor=self.mock_sensor,
        )
        app.daemon.notify_activity = MagicMock()
        app._poll_step()
        app.daemon.notify_activity.assert_not_called()
        self.assertEqual(app.consecutive_sensor_errors, 0)

        # 单次异常跳动分支 (debug 日志，计数加 1)
        self.mock_sensor.read_proximity_filtered.side_effect = IOError("Bus glitch")
        app._poll_step()
        self.assertEqual(app.consecutive_sensor_errors, 1)

    def test_poll_step_consecutive_exceptions_triggers_warning(self):
        """断言: 连续异常达到阈值时输出 warning 日志，成功后重置计数器"""
        self.mock_sensor.read_proximity_filtered.side_effect = IOError("Bus glitch")
        app = SensorDaemonApp(
            idle_timeout=10.0,
            backlight=self.mock_backlight,
            watcher=self.mock_watcher,
            sensor=self.mock_sensor,
            max_consecutive_errors=3,
        )
        with patch("main.logger.warning") as mock_warn, patch("main.logger.debug") as mock_debug:
            # 第 1 次异常: debug 日志
            app._poll_step()
            self.assertEqual(app.consecutive_sensor_errors, 1)
            mock_debug.assert_called_once()
            mock_warn.assert_not_called()

            # 第 2 次异常: debug 日志
            app._poll_step()
            self.assertEqual(app.consecutive_sensor_errors, 2)
            mock_warn.assert_not_called()

            # 第 3 次异常: 达到阈值，输出 warning 日志
            app._poll_step()
            self.assertEqual(app.consecutive_sensor_errors, 3)
            mock_warn.assert_called_once()

            # 恢复正常后重置计数器为 0
            self.mock_sensor.read_proximity_filtered.side_effect = None
            self.mock_sensor.read_proximity_filtered.return_value = (100, False)
            app._poll_step()
            self.assertEqual(app.consecutive_sensor_errors, 0)

    def test_poll_motion_branches_and_dispatch(self):
        """断言: _poll_motion 与 _dispatch_motion 分发广播与休眠守护通知 (Ticket 32)"""
        mock_bma253 = MagicMock()
        mock_broadcaster = MagicMock()
        mock_motion_state = MagicMock()
        mock_motion_state.tilt = "left"
        mock_motion_state.is_shaking = True
        mock_motion_state.gx = -0.5
        mock_motion_state.gy = -0.8
        mock_motion_state.gz = 0.1
        mock_motion_state.to_dict.return_value = {"type": "motion", "tilt": "left"}
        mock_bma253.update.return_value = mock_motion_state

        app = SensorDaemonApp(
            idle_timeout=10.0,
            backlight=self.mock_backlight,
            watcher=self.mock_watcher,
            sensor=None,
            bma253=mock_bma253,
            broadcaster=mock_broadcaster,
        )

        # 1. 正常采样与分发
        app._poll_motion()
        mock_broadcaster.publish_motion.assert_called_once_with(
            tilt="left",
            is_shaking=True,
            gx=-0.5,
            gy=-0.8,
            gz=0.1,
        )

        # 2. bma253 为 None 时的短路分支
        app.bma253 = None
        app._poll_motion()

        # 3. 异常分支捕获
        app.bma253 = mock_bma253
        mock_bma253.update.side_effect = RuntimeError("sensor bus busy")
        app._poll_motion()  # 应当安全捕获，不抛出异常

    def test_start_and_stop_lifecycle(self):
        """断言: start 启动后台线程与 daemon，stop 正常关闭并释放资源"""
        app = SensorDaemonApp(
            idle_timeout=10.0,
            backlight=self.mock_backlight,
            watcher=self.mock_watcher,
            sensor=self.mock_sensor,
        )
        app.start()
        self.assertIsNotNone(app.proximity_thread)
        self.assertTrue(app.proximity_thread.is_alive())

        app.stop()
        self.assertTrue(app.stop_event.is_set())
        self.assertIsNone(app.proximity_thread)
        self.mock_sensor.close.assert_called_once()

    def test_main_function(self):
        """断言: main() 正确实例化并调用 run_forever"""
        with patch.object(SensorDaemonApp, "run_forever") as mock_run:
            main()
            mock_run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
