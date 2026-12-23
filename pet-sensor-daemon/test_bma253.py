# -*- coding: utf-8 -*-
"""
单元测试与断言套件: Bosch BMA253 三轴加速度计重力感应与摇晃识别 (Ticket 32)
兼容 pytest 与 unittest (支持 coverage / crapper 客观门禁)
覆盖 IIO sysfs 采集、重力倾斜滤波与防抖、剧烈摇晃蚊香眼触发与 2.5s 复位
"""

import os
import sys
import time
import unittest
from typing import Dict, List, Optional

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)

from bma253 import (
    BMA253,
    BMA253Adapter,
    MockIIOAdapter,
    MotionState,
    TILT_LEFT,
    TILT_NONE,
    TILT_RIGHT,
)


class TestBMA253AdapterAndReading(unittest.TestCase):
    """阶段 1: 适配器抽象与原始 IIO 属性采集测试"""

    def test_mock_adapter_reading(self):
        """断言: MockIIOAdapter 能够准确返回模拟的 sysfs 读数"""
        adapter = MockIIOAdapter(
            raw_values={"x": 2, "y": -499, "z": 15, "scale": 0.019154}
        )
        self.assertEqual(adapter.read_raw("in_accel_x_raw"), 2)
        self.assertEqual(adapter.read_raw("in_accel_y_raw"), -499)
        self.assertEqual(adapter.read_raw("in_accel_z_raw"), 15)
        self.assertAlmostEqual(adapter.read_scale(), 0.019154, places=6)

    def test_bma253_g_conversion(self):
        """断言: 原始数值结合 scale 转换为物理 g 值与 m/s^2 准确无误"""
        # ThinkSmart View 实测: Y=-499, scale=0.019154 -> 499 * 0.019154 = 9.5578 m/s^2 ≈ -0.975g
        adapter = MockIIOAdapter(
            raw_values={"x": 0, "y": -499, "z": 0, "scale": 0.019154}
        )
        sensor = BMA253(adapter=adapter)
        reading = sensor.read_accel()
        self.assertAlmostEqual(reading.gx, 0.0, places=2)
        self.assertAlmostEqual(reading.gy, -0.975, places=2)
        self.assertAlmostEqual(reading.gz, 0.0, places=2)


class TestBMA253TiltDetection(unittest.TestCase):
    """阶段 2: 屏幕向左/向右重力倾斜与防抖状态机测试 (Ticket 36 - 纯横屏物理坐标)"""

    def setUp(self):
        # ThinkSmart View 正常横放底座: X 轴承受垂直重力 (~+0.93g, raw ~480), Y 轴水平接近 0 (raw 0)
        self.adapter = MockIIOAdapter(
            raw_values={"x": 480, "y": 0, "z": 170, "scale": 0.019154}
        )
        self.sensor = BMA253(adapter=self.adapter, tilt_threshold_g=0.40, debounce_ms=300)

    def test_flat_orientation_returns_tilt_none(self):
        """断言: 水平静止横放放置时 (gy=0.0g) 判定为 TILT_NONE，绝不误判倾斜"""
        self.sensor.update(timestamp=100.0)
        self.assertEqual(self.sensor.get_state().tilt, TILT_NONE)

    def test_tilt_left_requires_debounce_time(self):
        """断言: 物理向左倾斜 (ThinkSmart View 物理横屏坐标 gy >= +0.4g) 持续超过 300ms 触发 TILT_LEFT"""
        # gy = +0.6g: +0.6 * 9.80665 / 0.019154 ≈ +307 raw
        self.adapter.set_raw_xyz(x=400, y=310, z=100)
        
        # 初始检测 (0ms): 仍应为 TILT_NONE
        self.sensor.update(timestamp=100.0)
        self.assertEqual(self.sensor.get_state().tilt, TILT_NONE)

        # 持续 150ms (< 300ms): 仍处于防抖确认中
        self.sensor.update(timestamp=100.15)
        self.assertEqual(self.sensor.get_state().tilt, TILT_NONE)

        # 持续 350ms (> 300ms): 成功锁定 TILT_LEFT
        self.sensor.update(timestamp=100.35)
        self.assertEqual(self.sensor.get_state().tilt, TILT_LEFT)

    def test_tilt_right_detection(self):
        """断言: 物理向右倾斜 (ThinkSmart View 物理横屏坐标 gy <= -0.4g) 持续 300ms 成功锁定 TILT_RIGHT"""
        self.adapter.set_raw_xyz(x=400, y=-310, z=100)
        self.sensor.update(timestamp=200.0)
        self.sensor.update(timestamp=200.35)
        self.assertEqual(self.sensor.get_state().tilt, TILT_RIGHT)

    def test_return_to_center_smoothly(self):
        """断言: 倾斜后屏幕回平 (|gy| <= 0.20g)，平滑脱离倾斜状态切回 TILT_NONE"""
        self.adapter.set_raw_xyz(x=400, y=310, z=100)
        self.sensor.update(timestamp=300.0)
        self.sensor.update(timestamp=300.35)
        self.assertEqual(self.sensor.get_state().tilt, TILT_LEFT)

        # 回平 (y = 0) 持续 > 500ms
        self.adapter.set_raw_xyz(x=480, y=0, z=170)
        self.sensor.update(timestamp=300.40)
        self.assertEqual(self.sensor.get_state().tilt, TILT_LEFT)  # 仍在滞回保持
        self.sensor.update(timestamp=301.00)
        self.assertEqual(self.sensor.get_state().tilt, TILT_NONE)  # 超过 500ms 确认平稳回中

    def test_tap_knock_desk_does_not_trigger_tilt(self):
        """断言: 敲击桌面产生的瞬态冲击 (持续 <100ms) 绝不误触发倾斜信号 (Ticket 42)"""
        # 平稳放置
        self.adapter.set_raw_xyz(x=480, y=0, z=170)
        self.sensor.update(timestamp=400.0)
        self.assertEqual(self.sensor.get_state().tilt, TILT_NONE)

        # 敲击桌面瞬间产生极短尖峰 (gy raw=350 ≈ +0.68g) 持续 40ms
        self.adapter.set_raw_xyz(x=480, y=350, z=170)
        self.sensor.update(timestamp=400.04)
        self.assertEqual(self.sensor.get_state().tilt, TILT_NONE, "瞬态尖峰防抖确认中，绝不误触倾斜")

        # 40ms 后立即平息恢复正常横放 (gy raw=0)
        self.adapter.set_raw_xyz(x=480, y=0, z=170)
        self.sensor.update(timestamp=400.08)
        self.sensor.update(timestamp=400.40)
        self.assertEqual(self.sensor.get_state().tilt, TILT_NONE, "敲桌平息后保持 TILT_NONE")

    def test_landscape_locked_orientation(self):
        """断言: 硬件纯横屏模式固定 (landscape)，锁定横屏逻辑"""
        self.sensor.set_orientation("portrait")
        self.assertEqual(self.sensor.orientation, "landscape")


class TestBMA253ShakeDetection(unittest.TestCase):
    """阶段 3: 剧烈晃动判定与 2.5s 蚊香眼持续状态测试"""

    def setUp(self):
        self.adapter = MockIIOAdapter(
            raw_values={"x": 0, "y": -499, "z": 0, "scale": 0.019154}
        )
        self.sensor = BMA253(
            adapter=self.adapter,
            shake_threshold_g=1.2,
            shake_hold_duration_s=2.5,
        )

    def test_no_shake_under_static_or_slow_movement(self):
        """断言: 缓慢移动与静止状态绝不误判为摇晃"""
        self.sensor.update(timestamp=1.0)
        self.sensor.update(timestamp=1.1)
        self.assertFalse(self.sensor.get_state().is_shaking)

    def test_intense_oscillation_triggers_shake(self):
        """断言: 加速度短时间内剧烈震荡 (|delta a| > 1.2g 且频次达标) 触发 is_shaking=True"""
        # 模拟 3Hz 剧烈来回晃动
        timestamps = [10.0, 10.1, 10.2, 10.3, 10.4]
        # x 轴剧烈反向振荡
        x_raws = [0, 800, -800, 750, -780]
        for t, x in zip(timestamps, x_raws):
            self.adapter.set_raw_xyz(x=x, y=-499, z=0)
            self.sensor.update(timestamp=t)

        self.assertTrue(self.sensor.get_state().is_shaking)

    def test_y_and_z_axis_oscillation_triggers_shake(self):
        """断言: Y 轴与 Z 轴发生剧烈振荡时均能正确触发摇晃状态 (Ticket 42)"""
        # 测试 Y 轴剧烈晃动
        y_sensor = BMA253(adapter=self.adapter, shake_threshold_g=1.2)
        timestamps = [15.0, 15.1, 15.2, 15.3, 15.4]
        for t, y in zip(timestamps, [0, 800, -800, 750, -780]):
            self.adapter.set_raw_xyz(x=0, y=y, z=0)
            y_sensor.update(timestamp=t)
        self.assertTrue(y_sensor.get_state().is_shaking)

        # 测试 Z 轴剧烈晃动
        z_sensor = BMA253(adapter=self.adapter, shake_threshold_g=1.2)
        for t, z in zip(timestamps, [0, 800, -800, 750, -780]):
            self.adapter.set_raw_xyz(x=0, y=0, z=z)
            z_sensor.update(timestamp=t)
        self.assertTrue(z_sensor.get_state().is_shaking)

    def test_shake_lingers_for_2_5_seconds_after_stopping(self):
        """断言: 摇晃停止后必须保持 2.5 秒蚊香眼温存，时间走满才复位清醒"""
        # 触发摇晃
        for t, x in zip([20.0, 20.1, 20.2, 20.3], [0, 850, -850, 800]):
            self.adapter.set_raw_xyz(x=x, y=-499, z=0)
            self.sensor.update(timestamp=t)
        self.assertTrue(self.sensor.get_state().is_shaking)

        # 晃动停下，设备平稳 (t=20.5)
        self.adapter.set_raw_xyz(x=0, y=-499, z=0)
        self.sensor.update(timestamp=20.5)
        self.assertTrue(self.sensor.get_state().is_shaking)

        # 停下后 1.5s (t=22.0, < 2.5s): 仍处于蚊香眼状态
        self.sensor.update(timestamp=22.0)
        self.assertTrue(self.sensor.get_state().is_shaking)

        # 停下后 2.6s (t=23.1, > 2.5s): 晃头复位清醒，is_shaking 复位 False
        self.sensor.update(timestamp=23.1)
        self.assertFalse(self.sensor.get_state().is_shaking)

    def test_tap_knock_desk_does_not_trigger_shake(self):
        """断言: 敲击桌面产生的瞬态单点冲击峰值 (无多周期反向振荡) 绝不误触发摇晃 (Ticket 42)"""
        # 静止横放状态
        self.sensor.update(timestamp=30.0)
        self.assertFalse(self.sensor.get_state().is_shaking)

        # 敲击桌面: 产生单个瞬态高加速度脉冲 (x=800, 持续 30ms)
        self.adapter.set_raw_xyz(x=800, y=-499, z=0)
        self.sensor.update(timestamp=30.03)

        # 瞬间回落平静 (x=0)
        self.adapter.set_raw_xyz(x=0, y=-499, z=0)
        self.sensor.update(timestamp=30.06)
        self.sensor.update(timestamp=30.15)

        # 瞬态单脉冲冲击被瞬态/方差滤波器阻断，绝不误触发摇晃
        self.assertFalse(
            self.sensor.get_state().is_shaking,
            "敲击桌面产生的单脉冲冲击绝不能误触发摇晃 is_shaking"
        )

    def test_micro_vibration_does_not_trigger_shake(self):
        """断言: 桌面低幅微震与扬声器共振 (波动 <0.2g) 绝不误触发摇晃 (Ticket 42)"""
        timestamps = [40.0 + i * 0.05 for i in range(10)]
        for t, i in zip(timestamps, range(10)):
            # 在 ±60 raw (约 ±0.12g) 之间持续微震
            offset = 60 if i % 2 == 0 else -60
            self.adapter.set_raw_xyz(x=offset, y=-499 + offset, z=0)
            self.sensor.update(timestamp=t)
            self.assertFalse(self.sensor.get_state().is_shaking)


class TestBMA253MotionStateModel(unittest.TestCase):
    """阶段 4: MotionState 模型序列化与字典输出规范测试"""

    def test_motion_state_to_dict_and_json(self):
        """断言: MotionState 输出字典契约，包含 type='motion', tilt, is_shaking, gx, gy, gz"""
        state = MotionState(
            tilt=TILT_LEFT,
            is_shaking=True,
            gx=-0.65,
            gy=-0.88,
            gz=0.12,
            timestamp=12345.67,
        )
        data = state.to_dict()
        self.assertEqual(data["type"], "motion")
        self.assertEqual(data["tilt"], "left")
        self.assertTrue(data["is_shaking"])
        self.assertAlmostEqual(data["gx"], -0.65)
        self.assertAlmostEqual(data["gy"], -0.88)
        self.assertAlmostEqual(data["gz"], 0.12)
        self.assertEqual(data["timestamp"], 12345.67)
        self.assertIn('"type": "motion"', state.to_json())


if __name__ == "__main__":
    unittest.main()
