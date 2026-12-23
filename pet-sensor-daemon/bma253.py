# -*- coding: utf-8 -*-
"""
Bosch BMA253 三轴加速度计驱动与重力感应/摇晃判别器 (Ticket 32)
挂载于 Linux IIO 子系统: /sys/bus/iio/devices/iio:device0/
提供物理 g 值解算、300ms 左右倾斜防抖、剧烈晃动识别与 2.5s 温存保持
"""

import collections
import json
import logging
import math
import os
import time
from typing import Any, Deque, Dict, List, Optional, Protocol, Tuple, runtime_checkable

logger = logging.getLogger("pet-bma253")

STANDARD_G = 9.80665  # m/s^2

TILT_NONE = "none"
TILT_LEFT = "left"
TILT_RIGHT = "right"


class AccelReading:
    """加速度物理读数数据模型 (单位: g 与 m/s^2)"""

    def __init__(self, gx: float = 0.0, gy: float = 0.0, gz: float = 0.0) -> None:
        self.gx = float(gx)
        self.gy = float(gy)
        self.gz = float(gz)

    @property
    def magnitude(self) -> float:
        """加速度矢量模长 (以 g 为单位)"""
        return math.sqrt(self.gx * self.gx + self.gy * self.gy + self.gz * self.gz)


class MotionState:
    """重力感应与晃动不可变状态模型"""

    def __init__(
        self,
        tilt: str = TILT_NONE,
        is_shaking: bool = False,
        gx: float = 0.0,
        gy: float = 0.0,
        gz: float = 0.0,
        timestamp: Optional[float] = None,
    ) -> None:
        self.tilt = str(tilt)
        self.is_shaking = bool(is_shaking)
        self.gx = float(gx)
        self.gy = float(gy)
        self.gz = float(gz)
        self.timestamp = time.time() if timestamp is None else float(timestamp)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": "motion",
            "tilt": self.tilt,
            "is_shaking": self.is_shaking,
            "gx": round(self.gx, 3),
            "gy": round(self.gy, 3),
            "gz": round(self.gz, 3),
            "timestamp": self.timestamp,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)


@runtime_checkable
class BMA253Adapter(Protocol):
    """IIO sysfs 文件系统适配器协议，解耦 Linux 物理设备与单元测试"""

    def read_raw(self, attr_name: str) -> int:
        ...

    def read_scale(self) -> float:
        ...


class SysfsIIOAdapter:
    """Linux 原生 IIO sysfs 硬件适配器"""

    def __init__(self, device_path: str = "/sys/bus/iio/devices/iio:device0") -> None:
        self.device_path = device_path

    def read_raw(self, attr_name: str) -> int:
        full_path = os.path.join(self.device_path, attr_name)
        with open(full_path, "r", encoding="utf-8") as f:
            return int(f.read().strip())

    def read_scale(self) -> float:
        full_path = os.path.join(self.device_path, "in_accel_scale")
        with open(full_path, "r", encoding="utf-8") as f:
            return float(f.read().strip())


class MockIIOAdapter:
    """单元测试专用内存 Mock 适配器"""

    def __init__(self, raw_values: Optional[Dict[str, Any]] = None) -> None:
        vals = raw_values or {}
        self.x = int(vals.get("x", 0))
        self.y = int(vals.get("y", -499))
        self.z = int(vals.get("z", 0))
        self.scale = float(vals.get("scale", 0.019154))

    def set_raw_xyz(self, x: int, y: int, z: int) -> None:
        self.x = int(x)
        self.y = int(y)
        self.z = int(z)

    def read_raw(self, attr_name: str) -> int:
        if "x_raw" in attr_name:
            return self.x
        if "y_raw" in attr_name:
            return self.y
        if "z_raw" in attr_name:
            return self.z
        return 0

    def read_scale(self) -> float:
        return self.scale


def _calc_variance(values: List[float]) -> float:
    """计算单轴加速度方差 (Ticket 42)"""
    if not values:
        return 0.0
    mean_val = sum(values) / len(values)
    return sum((v - mean_val) ** 2 for v in values) / len(values)


def _is_sustained_oscillation(
    items: List[Tuple[float, float]],
    p2p: float,
    min_duration: float = 0.15,
    min_disturbed_points: int = 3,
) -> bool:
    """
    判断振荡是否为持续性晃动，过滤敲击桌面的孤立单脉冲瞬态冲击 (Ticket 42)
    items: [(timestamp, axis_value), ...]
    """
    if len(items) < min_disturbed_points or p2p <= 0.0:
        return False

    vals = [val for _, val in items]
    mean_val = sum(vals) / len(vals)
    threshold = 0.35 * p2p

    disturbed_times = [t for t, val in items if abs(val - mean_val) >= threshold]
    if len(disturbed_times) < min_disturbed_points:
        return False

    duration = max(disturbed_times) - min(disturbed_times)
    return duration >= min_duration


class BMA253:
    """
    Bosch BMA253 加速度计状态判别引擎 (Ticket 42 - 横屏物理坐标校准与抗震去抖)
    负责重力倾斜防抖 (Tilt Left/Right/None) 与持续摇晃检测 (Shake Detection)
    硬件平台: Lenovo ThinkSmart View (横屏放置模式，扬声器在左，屏幕在右)
    物理实测坐标系:
      - X 轴 (gx ≈ +0.93g): 设备正常横放时垂直地面承受重力
      - Z 轴 (gz ≈ +0.33g): 屏幕后仰倾角分量
      - Y 轴 (gy ≈ 0.0g): 机身左右物理倾斜轴 (gy >= +0.40g 为左倾, gy <= -0.40g 为右倾)
    """

    def __init__(
        self,
        adapter: Optional[BMA253Adapter] = None,
        tilt_threshold_g: float = 0.40,
        tilt_reset_g: float = 0.20,
        debounce_ms: float = 300.0,
        reset_debounce_ms: float = 500.0,
        shake_threshold_g: float = 1.35,
        shake_hold_duration_s: float = 2.50,
        variance_threshold_g2: float = 0.15,
        min_oscillation_duration_s: float = 0.15,
        orientation: str = "landscape",
    ) -> None:
        self.adapter: BMA253Adapter = adapter or SysfsIIOAdapter()
        self.tilt_threshold_g = float(tilt_threshold_g)
        self.tilt_reset_g = float(tilt_reset_g)
        self.debounce_seconds = float(debounce_ms) / 1000.0
        self.reset_debounce_seconds = float(reset_debounce_ms) / 1000.0
        self.shake_threshold_g = float(shake_threshold_g)
        self.shake_hold_duration_s = float(shake_hold_duration_s)
        self.variance_threshold_g2 = float(variance_threshold_g2)
        self.min_oscillation_duration_s = float(min_oscillation_duration_s)
        self.orientation = "landscape"

        # 倾斜状态机
        self._current_tilt = TILT_NONE
        self._candidate_tilt = TILT_NONE
        self._candidate_since = 0.0

        # 晃动检测状态机与采样历史
        self._is_shaking = False
        self._last_shake_time = 0.0
        self._recent_magnitudes: Deque[Tuple[float, float, float, float]] = collections.deque(maxlen=30)

        # 最新读数
        self._latest_reading = AccelReading()
        self._latest_state = MotionState()

    def set_orientation(self, orientation: str) -> None:
        """ThinkSmart View 硬件锁定纯横屏模式 (landscape)"""
        self.orientation = "landscape"

    def read_accel(self) -> AccelReading:
        """从适配器采集原始值并解算为 g 值"""
        try:
            x_raw = self.adapter.read_raw("in_accel_x_raw")
            y_raw = self.adapter.read_raw("in_accel_y_raw")
            z_raw = self.adapter.read_raw("in_accel_z_raw")
            scale = self.adapter.read_scale()

            gx = (x_raw * scale) / STANDARD_G
            gy = (y_raw * scale) / STANDARD_G
            gz = (z_raw * scale) / STANDARD_G
            self._latest_reading = AccelReading(gx, gy, gz)
        except Exception as err:
            logger.debug("读取 BMA253 异常: %s", err)
        return self._latest_reading

    def update(self, timestamp: Optional[float] = None) -> MotionState:
        """执行单次状态更新循环与特征判定"""
        now = time.time() if timestamp is None else float(timestamp)
        reading = self.read_accel()

        self._update_tilt_state(reading, now)
        self._update_shake_state(reading, now)

        self._latest_state = MotionState(
            tilt=self._current_tilt,
            is_shaking=self._is_shaking,
            gx=reading.gx,
            gy=reading.gy,
            gz=reading.gz,
            timestamp=now,
        )
        return self._latest_state

    def _update_tilt_state(self, reading: AccelReading, now: float) -> None:
        """
        ThinkSmart View 横屏物理倾斜解算 (Ticket 36)
        根据真实设备传感器朝向:
        - 正常横放时: gx ≈ +0.93g (垂直地面重力主轴), gz ≈ +0.33g (仰角), gy ≈ 0.0g (水平轴)
        - 抬起右侧屏幕 (物理向左倒): gy >= +0.40g 为 TILT_LEFT
        - 抬起左侧音箱 (物理向右倒): gy <= -0.40g 为 TILT_RIGHT
        - 回平状态: |gy| <= 0.20g 时触发回中滞回防抖
        """
        axis_val = reading.gy
        if axis_val >= self.tilt_threshold_g:
            instant_tilt = TILT_LEFT
        elif axis_val <= -self.tilt_threshold_g:
            instant_tilt = TILT_RIGHT
        elif abs(axis_val) <= self.tilt_reset_g:
            instant_tilt = TILT_NONE
        else:
            instant_tilt = self._current_tilt

        if instant_tilt != self._candidate_tilt:
            self._candidate_tilt = instant_tilt
            self._candidate_since = now

        # 防抖确认：回中状态需要更长的平稳确认时间 (reset_debounce_seconds)，防止闪回
        elapsed = now - self._candidate_since
        required_time = self.reset_debounce_seconds if self._candidate_tilt == TILT_NONE else self.debounce_seconds
        if elapsed >= required_time:
            self._current_tilt = self._candidate_tilt

    def _update_shake_state(self, reading: AccelReading, now: float) -> None:
        """
        摇晃与蚊香眼持续时间判定 (Ticket 42: 方差滤波与瞬态冲击过滤)
        真实手摇设备: 持续剧烈振荡 (多点偏离、方差超标且时间跨度 >= 150ms)
        敲击桌面瞬态冲击: 单点瞬态尖峰或短促脉冲，被直接过滤，绝不误触蚊香眼与唤醒
        """
        self._recent_magnitudes.append((now, reading.gx, reading.gy, reading.gz))

        # 清除超过 0.8s 前的历史
        cutoff = now - 0.8
        while self._recent_magnitudes and self._recent_magnitudes[0][0] < cutoff:
            self._recent_magnitudes.popleft()

        # 计算窗口内各轴跨度 (Peak-to-Peak) 与瞬时加速度差
        if len(self._recent_magnitudes) >= 3:
            xs = [item[1] for item in self._recent_magnitudes]
            ys = [item[2] for item in self._recent_magnitudes]
            zs = [item[3] for item in self._recent_magnitudes]

            p2p_x = max(xs) - min(xs)
            p2p_y = max(ys) - min(ys)
            p2p_z = max(zs) - min(zs)
            max_p2p = max(p2p_x, p2p_y, p2p_z)

            if max_p2p >= self.shake_threshold_g:
                axis_items, axis_vals = self._extract_dominant_axis_samples(max_p2p, p2p_x, p2p_y, xs, ys, zs)
                axis_var = _calc_variance(axis_vals)
                is_sustained = _is_sustained_oscillation(
                    axis_items,
                    max_p2p,
                    min_duration=self.min_oscillation_duration_s,
                )

                if axis_var >= self.variance_threshold_g2 and is_sustained:
                    self._is_shaking = True
                    self._last_shake_time = now

        # 检查是否平稳已达温存时间 (2.5s)
        if self._is_shaking and (now - self._last_shake_time >= self.shake_hold_duration_s):
            self._is_shaking = False

    def _extract_dominant_axis_samples(
        self,
        max_p2p: float,
        p2p_x: float,
        p2p_y: float,
        xs: List[float],
        ys: List[float],
        zs: List[float],
    ) -> Tuple[List[Tuple[float, float]], List[float]]:
        """提取主要振荡轴的样本队列与数值 (保持低圈复杂度)"""
        if max_p2p == p2p_x:
            return [(item[0], item[1]) for item in self._recent_magnitudes], xs
        if max_p2p == p2p_y:
            return [(item[0], item[2]) for item in self._recent_magnitudes], ys
        return [(item[0], item[3]) for item in self._recent_magnitudes], zs

    def get_state(self) -> MotionState:
        """获取当前最新状态快照"""
        return self._latest_state
