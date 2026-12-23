# -*- coding: utf-8 -*-
"""
单元测试与断言套件: VCNL4200 I2C 接近传感器与抗噪滤波驱动
兼容 pytest 与 unittest (支持 coverage / crapper 客观门禁探针)
覆盖芯片 ID 握手、滑动平均滤波、手势接近阈值跳变以及 20Hz 轮询基准性能
"""

import sys
import os
import time
import unittest

# 确保可导入本目录模块
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)

from vcnl4200 import VCNL4200, MockI2CAdapter, VCNL4200_EXPECTED_ID


class TestVCNL4200DeviceHandshake(unittest.TestCase):
    """阶段 1: 芯片物理握手与 ID 校验测试"""

    def test_device_id_verification_success(self):
        """断言: 正常读取 0x0E 返回 0x1058 时握手成功"""
        adapter = MockI2CAdapter(initial_registers={0x0E: VCNL4200_EXPECTED_ID})
        sensor = VCNL4200(i2c_adapter=adapter)
        device_id = sensor.read_device_id()
        self.assertEqual(device_id, 0x1058)
        self.assertTrue(sensor.init_sensor())

    def test_device_id_verification_failure(self):
        """断言: 读取 0x0E 返回异常 ID (如 0xFFFF) 时抛出 ValueError 阻断"""
        adapter = MockI2CAdapter(initial_registers={0x0E: 0xFFFF})
        sensor = VCNL4200(i2c_adapter=adapter)
        with self.assertRaises(ValueError) as ctx:
            sensor.init_sensor()
        self.assertIn("0x1058", str(ctx.exception))

    def test_register_initialization_written(self):
        """断言: 初始化配置 0x00 与 0x03 寄存器正确写入"""
        adapter = MockI2CAdapter(initial_registers={0x0E: 0x1058})
        sensor = VCNL4200(i2c_adapter=adapter)
        sensor.init_sensor(conf1_2=0x08AA, conf3_ms=0x07CA)
        self.assertEqual(adapter.written_registers.get(0x00), 0x08AA)
        self.assertEqual(adapter.written_registers.get(0x03), 0x07CA)


class TestVCNL4200RawReadingAndBaseline(unittest.TestCase):
    """阶段 2: 原始数据采集与基线校准测试"""

    def test_read_raw_proximity(self):
        """断言: 读取 0x08 返回 16-bit 原始数据"""
        adapter = MockI2CAdapter(initial_registers={0x0E: 0x1058, 0x08: 250})
        sensor = VCNL4200(i2c_adapter=adapter)
        self.assertEqual(sensor.read_proximity_raw(), 250)

    def test_baseline_calibration_five_samples(self):
        """断言: 采集 5 组基准静态读数建立自适应底噪基线"""
        raw_sequence = [12, 14, 10, 16, 13]
        adapter = MockI2CAdapter(initial_registers={0x0E: 0x1058})
        adapter.set_read_sequence(0x08, raw_sequence)
        sensor = VCNL4200(i2c_adapter=adapter)
        baseline = sensor.calibrate_baseline(samples=5)
        expected_baseline = sum(raw_sequence) / 5.0
        self.assertAlmostEqual(baseline, expected_baseline, places=3)
        self.assertAlmostEqual(sensor.baseline, expected_baseline, places=3)


class TestVCNL4200NoiseFilterAndDetection(unittest.TestCase):
    """阶段 3: 滑动平均滤波与接近事件检测测试"""

    def test_moving_average_smooths_spikes(self):
        """断言: 滑动平均消除荧光灯与微弱噪点抖动"""
        adapter = MockI2CAdapter(initial_registers={0x0E: 0x1058})
        sensor = VCNL4200(i2c_adapter=adapter, window_size=5)
        sensor.init_sensor()

        # 连续推入有单点抖动的噪点序列: [10, 12, 40, 11, 12]
        noisy_inputs = [10, 12, 40, 11, 12]
        filtered = 0.0
        for val in noisy_inputs:
            filtered, _ = sensor.update(raw_value=val)

        # 滤波后值应为 5 点平均值 (10+12+40+11+12)/5 = 17.0，消除尖峰 40
        self.assertAlmostEqual(filtered, 17.0, places=2)

    def test_proximity_threshold_event_trigger(self):
        """断言: 测距值跃升至 300 以上触发 on_proximity_detected 回调"""
        detected_distances = []

        def on_near(dist: int):
            detected_distances.append(dist)

        adapter = MockI2CAdapter(initial_registers={0x0E: 0x1058})
        sensor = VCNL4200(
            i2c_adapter=adapter,
            window_size=3,
            proximity_threshold=300,
            on_proximity_detected=on_near,
        )
        sensor.init_sensor()

        # 正常底噪读数 (<30)
        for val in [15, 18, 16]:
            filtered, is_near = sensor.update(raw_value=val)
            self.assertFalse(is_near)
        self.assertEqual(len(detected_distances), 0)

        # 手掌靠近，读数跳变至 >300
        sensor.update(raw_value=350)
        sensor.update(raw_value=420)
        filtered, is_near = sensor.update(raw_value=460)

        self.assertTrue(is_near)
        self.assertGreater(filtered, 300)
        self.assertEqual(len(detected_distances), 1)
        self.assertEqual(detected_distances[0], int(filtered))

    def test_edge_triggered_avoids_repeated_flooding(self):
        """断言: 持续处于近距离时不会重复轰炸触发回调 (防抖去重)"""
        trigger_count = 0

        def on_near(dist: int):
            nonlocal trigger_count
            trigger_count += 1

        adapter = MockI2CAdapter(initial_registers={0x0E: 0x1058})
        sensor = VCNL4200(
            i2c_adapter=adapter,
            window_size=3,
            proximity_threshold=300,
            on_proximity_detected=on_near,
        )
        sensor.init_sensor()

        # 连续 5 次高读数
        for val in [400, 420, 410, 430, 450]:
            sensor.update(raw_value=val)

        # 仅在上升沿触发 1 次
        self.assertEqual(trigger_count, 1)

        # 移开手掌，读数回到底噪
        for val in [10, 12, 11]:
            sensor.update(raw_value=val)
        self.assertFalse(sensor.is_near)

        # 再次靠近，应当再次触发
        for val in [380, 400, 420]:
            sensor.update(raw_value=val)
        self.assertEqual(trigger_count, 2)

    def test_read_proximity_filtered_contract_alias(self):
        """断言: read_proximity_filtered 契约别名正确执行真实滤波更新与判定"""
        adapter = MockI2CAdapter(initial_registers={0x0E: 0x1058, 0x08: 450})
        sensor = VCNL4200(
            i2c_adapter=adapter,
            window_size=3,
            proximity_threshold=300,
        )
        sensor.init_sensor()

        # 触发契约别名读取高强度反射 (手势接近)
        filtered_val, is_detected = sensor.read_proximity_filtered()
        self.assertAlmostEqual(filtered_val, 450.0)
        self.assertTrue(is_detected)

        # 硬件寄存器更新为微弱读数 (手势移开)
        adapter.registers[0x08] = 50
        filtered_val2, is_detected2 = sensor.read_proximity_filtered()
        # window 包含 [450, 50], 平均值 250.0 < 300
        self.assertAlmostEqual(filtered_val2, 250.0)
        self.assertFalse(is_detected2)


class TestVCNL4200PerformanceAndLifecycle(unittest.TestCase):
    """阶段 4: 性能基准与生命周期管理"""

    def test_cpu_polling_benchmark_20hz(self):
        """断言: 20Hz 轮询下单步运算耗时微秒级，满足 CPU 占用率 < 0.8%"""
        adapter = MockI2CAdapter(initial_registers={0x0E: 0x1058, 0x08: 20})
        sensor = VCNL4200(i2c_adapter=adapter)
        sensor.init_sensor()

        iterations = 500
        start_time = time.perf_counter()
        for _ in range(iterations):
            sensor.update()
        total_duration = time.perf_counter() - start_time

        avg_step_duration_ms = (total_duration / iterations) * 1000.0
        # 50ms (20Hz) 的时间片内，纯算法逻辑消耗 < 0.5ms (< 1% 的时间片占用)
        self.assertLess(avg_step_duration_ms, 0.5)

    def test_context_manager_lifecycle(self):
        """断言: 上下文管理器安全自动释放底层 I2C 资源"""
        adapter = MockI2CAdapter(initial_registers={0x0E: 0x1058})
        with VCNL4200(i2c_adapter=adapter) as sensor:
            self.assertFalse(sensor.is_closed)
            self.assertEqual(sensor.poll_once()[0], 0.0)
        self.assertTrue(sensor.is_closed)
        self.assertTrue(adapter.closed)


if __name__ == "__main__":
    unittest.main()
