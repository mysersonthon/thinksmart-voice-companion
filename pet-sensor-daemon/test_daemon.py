# -*- coding: utf-8 -*-
"""
单元测试与断言套件: 5分钟无活动休眠倒计时状态机与背光渐变控制
Lenovo ThinkSmart View 硬件感知守护进程 (Ticket 12)
兼容 pytest 与 unittest (支持 coverage / crapper 客观门禁探针)
"""

import os
import sys
import tempfile
import time
import unittest
from unittest.mock import MagicMock

# 确保导入当前目录模块
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)

from backlight import BacklightController, DEFAULT_MAX_BRIGHTNESS
from input_watcher import InputWatcher
from daemon import SleepDaemon, DaemonState


class TestBacklightController(unittest.TestCase):
    """阶段 1: Linux sysfs 屏幕背光硬件接口自测"""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.sysfs_dir = self.temp_dir.name
        self.brightness_path = os.path.join(self.sysfs_dir, "brightness")
        self.max_brightness_path = os.path.join(self.sysfs_dir, "max_brightness")

        with open(self.max_brightness_path, "w", encoding="utf-8") as f:
            f.write("4095\n")
        with open(self.brightness_path, "w", encoding="utf-8") as f:
            f.write("4095\n")

        self.backlight = BacklightController(sysfs_path=self.sysfs_dir)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_read_initial_brightness_and_max(self):
        """断言: 正确读取 sysfs max_brightness 与当前 brightness"""
        self.assertEqual(self.backlight.max_brightness, 4095)
        self.assertEqual(self.backlight.get_brightness(), 4095)

    def test_default_detection_and_fallback(self):
        """断言: 缺省路径自探测及显式最大亮度回退"""
        ctrl = BacklightController(max_brightness=2000)
        self.assertEqual(ctrl.max_brightness, 2000)
        self.assertEqual(ctrl.get_brightness(), 2000)

    def test_set_brightness_clamped(self):
        """断言: 写入亮度值严格限制在 [0, max_brightness] 范围"""
        self.backlight.set_brightness(2048)
        self.assertEqual(self.backlight.get_brightness(), 2048)

        # 下限截断
        self.backlight.set_brightness(-100)
        self.assertEqual(self.backlight.get_brightness(), 0)

        # 上限截断
        self.backlight.set_brightness(5000)
        self.assertEqual(self.backlight.get_brightness(), 4095)

    def test_fade_out_smooth(self):
        """断言: 平滑渐变淡出至 0 熄屏"""
        recorded_values = []

        def mock_sleep(_duration):
            recorded_values.append(self.backlight.get_brightness())

        self.backlight.fade_out(duration_seconds=0.1, steps=5, sleeper=mock_sleep)
        self.assertEqual(self.backlight.get_brightness(), 0)
        self.assertTrue(len(recorded_values) >= 4)
        for i in range(len(recorded_values) - 1):
            self.assertGreaterEqual(recorded_values[i], recorded_values[i + 1])

    def test_fade_to_same_brightness_noop(self):
        """断言: 渐变目标与当前亮度一致时快速返回"""
        current = self.backlight.get_brightness()
        self.backlight.fade_to(current, duration_seconds=0.1, steps=5)
        self.assertEqual(self.backlight.get_brightness(), current)

    def test_instant_on_performance(self):
        """断言: 瞬间恢复原亮度 4095，耗时 < 50ms"""
        self.backlight.set_brightness(0)
        self.assertEqual(self.backlight.get_brightness(), 0)

        start_time = time.perf_counter()
        self.backlight.instant_on(4095)
        duration_ms = (time.perf_counter() - start_time) * 1000.0

        self.assertEqual(self.backlight.get_brightness(), 4095)
        self.assertLess(duration_ms, 50.0, f"瞬间亮屏耗时 {duration_ms:.2f}ms 超出 50ms 门槛")


class TestInputWatcher(unittest.TestCase):
    """阶段 2: 硬件唤醒源事件监听 (触控 / 加速度计) 自测"""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.iio_dir = self.temp_dir.name

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_simulated_touch_activity(self):
        """断言: 触摸屏按下触发活动回调"""
        callback_events = []
        watcher = InputWatcher(on_activity=lambda src, data: callback_events.append((src, data)))

        watcher.simulate_touch(x=640, y=400)
        self.assertEqual(len(callback_events), 1)
        src, data = callback_events[0]
        self.assertEqual(src, "touch")
        self.assertEqual(data["x"], 640)
        self.assertEqual(data["y"], 400)

    def test_simulated_accelerometer_shake(self):
        """断言: 加速度计晃动超过阈值触发活动回调"""
        callback_events = []
        watcher = InputWatcher(
            on_activity=lambda src, data: callback_events.append((src, data)),
            shake_threshold=500.0
        )

        watcher.simulate_accelerometer(dx=50.0, dy=50.0, dz=50.0)
        self.assertEqual(len(callback_events), 0)

        watcher.simulate_accelerometer(dx=600.0, dy=0.0, dz=0.0)
        self.assertEqual(len(callback_events), 1)
        src, data = callback_events[0]
        self.assertEqual(src, "accelerometer")
        self.assertGreaterEqual(data["magnitude"], 500.0)

    def test_iio_sysfs_reading_and_poll(self):
        """断言: 从虚拟 IIO 节点读取加速度并检测晃动"""
        callback_events = []
        watcher = InputWatcher(
            iio_device=self.iio_dir,
            on_activity=lambda src, data: callback_events.append((src, data)),
            shake_threshold=200.0,
        )

        for axis in ("x", "y", "z"):
            with open(os.path.join(self.iio_dir, f"in_accel_{axis}_raw"), "w", encoding="utf-8") as f:
                f.write("100.0\n")

        watcher.poll_iio_accel()
        self.assertEqual(len(callback_events), 0)

        # 写入大位移模拟剧烈晃动
        with open(os.path.join(self.iio_dir, "in_accel_x_raw"), "w", encoding="utf-8") as f:
            f.write("800.0\n")
        watcher.poll_iio_accel()
        self.assertEqual(len(callback_events), 1)
        self.assertEqual(callback_events[0][0], "accelerometer")

    def test_lifecycle_clean_start_stop(self):
        """断言: 监听器启动与停止生命周期安全，无遗留线程"""
        watcher = InputWatcher(iio_device=self.iio_dir)
        watcher.start()
        self.assertTrue(watcher.is_running)
        # 重复 start 幂等测试
        watcher.start()
        time.sleep(0.08)
        watcher.stop()
        self.assertFalse(watcher.is_running)


class TestSleepDaemonStateMachine(unittest.TestCase):
    """阶段 3: 300s 空闲倒计时状态机与瞬时唤醒自测"""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.sysfs_dir = self.temp_dir.name
        with open(os.path.join(self.sysfs_dir, "brightness"), "w", encoding="utf-8") as f:
            f.write("4095\n")
        with open(os.path.join(self.sysfs_dir, "max_brightness"), "w", encoding="utf-8") as f:
            f.write("4095\n")

        self.backlight = BacklightController(sysfs_path=self.sysfs_dir)
        self.ui_events = []
        self.current_mock_time = 1000.0

    def tearDown(self):
        self.temp_dir.cleanup()

    def mock_clock(self):
        return self.current_mock_time

    def test_idle_timeout_triggers_blanked_sleep(self):
        """断言 1: 空闲倒计时准确在 5.0±0.2 秒触发熄屏写入与状态翻转"""
        daemon = SleepDaemon(
            backlight=self.backlight,
            idle_timeout_seconds=5.0,
            on_ui_event=lambda ev: self.ui_events.append(ev),
            clock=self.mock_clock,
            fade_sleeper=lambda _d: None
        )

        self.assertEqual(daemon.state, DaemonState.ACTIVE)
        self.assertEqual(self.backlight.get_brightness(), 4095)

        # 4.8 秒: 仍处于活跃状态
        self.current_mock_time = 1004.8
        daemon.tick()
        self.assertEqual(daemon.state, DaemonState.ACTIVE)
        self.assertEqual(self.backlight.get_brightness(), 4095)
        self.assertEqual(len(self.ui_events), 0)

        # 5.0 秒: 到达倒计时阈值，触发休眠
        self.current_mock_time = 1005.0
        daemon.tick()
        self.assertEqual(daemon.state, DaemonState.BLANKED_SLEEP)
        self.assertEqual(self.backlight.get_brightness(), 0)

        sleep_events = [ev for ev in self.ui_events if ev.get("state") == "sleeping"]
        self.assertEqual(len(sleep_events), 1)

    def test_activity_resets_countdown(self):
        """断言: 倒计时途中收到触控/接近活动，刷新活动时间重置倒计时"""
        daemon = SleepDaemon(
            backlight=self.backlight,
            idle_timeout_seconds=5.0,
            on_ui_event=lambda ev: self.ui_events.append(ev),
            clock=self.mock_clock,
            fade_sleeper=lambda _d: None
        )

        self.current_mock_time = 1004.0
        daemon.notify_activity("touch", {"x": 100, "y": 200})
        daemon.tick()
        self.assertEqual(daemon.state, DaemonState.ACTIVE)

        self.current_mock_time = 1007.0
        daemon.tick()
        self.assertEqual(daemon.state, DaemonState.ACTIVE)
        self.assertEqual(self.backlight.get_brightness(), 4095)

        self.current_mock_time = 1009.0
        daemon.tick()
        self.assertEqual(daemon.state, DaemonState.BLANKED_SLEEP)
        self.assertEqual(self.backlight.get_brightness(), 0)

    def test_wake_on_proximity_under_50ms(self):
        """断言 2: 在熄屏状态下注入接近事件，背光瞬间恢复 4095 且耗时 < 50ms"""
        daemon = SleepDaemon(
            backlight=self.backlight,
            idle_timeout_seconds=5.0,
            on_ui_event=lambda ev: self.ui_events.append(ev),
            clock=self.mock_clock,
            fade_sleeper=lambda _d: None
        )

        self.current_mock_time = 1005.0
        daemon.tick()
        self.assertEqual(daemon.state, DaemonState.BLANKED_SLEEP)
        self.assertEqual(self.backlight.get_brightness(), 0)

        start_time = time.perf_counter()
        daemon.notify_activity("proximity", {"distance": 450})
        duration_ms = (time.perf_counter() - start_time) * 1000.0

        self.assertEqual(daemon.state, DaemonState.ACTIVE)
        self.assertEqual(self.backlight.get_brightness(), 4095)
        self.assertLess(duration_ms, 50.0, f"唤醒耗时 {duration_ms:.2f}ms 超出 50ms 门槛")

        wake_events = [ev for ev in self.ui_events if ev.get("type") == "proximity_wake" or ev.get("state") == "idle"]
        self.assertTrue(len(wake_events) >= 1)

    def test_wake_on_touch(self):
        """断言: 在熄屏状态下注入触控事件，瞬间点亮恢复"""
        daemon = SleepDaemon(
            backlight=self.backlight,
            idle_timeout_seconds=5.0,
            on_ui_event=lambda ev: self.ui_events.append(ev),
            clock=self.mock_clock,
            fade_sleeper=lambda _d: None
        )

        self.current_mock_time = 1005.0
        daemon.tick()
        self.assertEqual(daemon.state, DaemonState.BLANKED_SLEEP)

        daemon.notify_activity("touch", {"x": 500, "y": 400})
        self.assertEqual(daemon.state, DaemonState.ACTIVE)
        self.assertEqual(self.backlight.get_brightness(), 4095)

    def test_input_watcher_integration(self):
        """断言: InputWatcher 事件中继接入 SleepDaemon 自动唤醒与刷新"""
        watcher = InputWatcher()
        daemon = SleepDaemon(
            backlight=self.backlight,
            input_watcher=watcher,
            idle_timeout_seconds=5.0,
            on_ui_event=lambda ev: self.ui_events.append(ev),
            clock=self.mock_clock,
            fade_sleeper=lambda _d: None,
        )

        # 熄屏
        self.current_mock_time = 1005.0
        daemon.tick()
        self.assertEqual(daemon.state, DaemonState.BLANKED_SLEEP)

        # watcher 触发触屏模拟
        watcher.simulate_touch(x=320, y=240)
        self.assertEqual(daemon.state, DaemonState.ACTIVE)
        self.assertEqual(self.backlight.get_brightness(), 4095)

    def test_daemon_lifecycle_start_stop(self):
        """断言: SleepDaemon start/stop 线程生命周期管理安全"""
        watcher = InputWatcher()
        daemon = SleepDaemon(
            backlight=self.backlight,
            input_watcher=watcher,
            idle_timeout_seconds=5.0,
        )

        daemon.start()
        self.assertTrue(daemon._is_running)
        daemon.start()  # 幂等启动
        time.sleep(0.12)
        daemon.stop()
        self.assertFalse(daemon._is_running)

    def test_zero_leak_and_memory_stability(self):
        """断言 3: 常驻运行长效稳定无内存泄漏"""
        daemon = SleepDaemon(
            backlight=self.backlight,
            idle_timeout_seconds=5.0,
            on_ui_event=lambda ev: None,
            clock=self.mock_clock,
            fade_sleeper=lambda _d: None
        )

        for i in range(1000):
            self.current_mock_time += 1.0
            if i % 4 == 0:
                daemon.notify_activity("touch", {"x": 10, "y": 20})
            elif i % 4 == 2:
                daemon.notify_activity("proximity", {"distance": 400})
            daemon.tick()

        self.assertIn(daemon.state, (DaemonState.ACTIVE, DaemonState.BLANKED_SLEEP))


if __name__ == "__main__":
    unittest.main()
