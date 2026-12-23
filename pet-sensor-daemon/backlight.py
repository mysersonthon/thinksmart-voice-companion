# -*- coding: utf-8 -*-
"""
Linux sysfs 屏幕背光硬件驱动接口
ThinkSmart View 8寸触摸屏 (1280x800) 背光控制核心
支持原生 sysfs 读写、瞬间恢复与平滑渐变
"""

import os
import time
from typing import Callable, Optional

# ThinkSmart View 默认高通 SDM/APQ8053 背光 sysfs 节点
DEFAULT_SYSFS_PATH = "/sys/class/backlight/sdm-backlight"
DEFAULT_MAX_BRIGHTNESS = 4095


class BacklightController:
    """
    Linux 屏幕背光控制器
    支持通过 sysfs 读写当前亮度与最大亮度，支持依赖注入解耦单元测试
    """

    def __init__(
        self,
        sysfs_path: Optional[str] = None,
        max_brightness: Optional[int] = None,
    ) -> None:
        self.sysfs_path: Optional[str] = sysfs_path or self._detect_sysfs_path()
        self._brightness_file: Optional[str] = None
        self._max_brightness_file: Optional[str] = None

        if self.sysfs_path and os.path.exists(self.sysfs_path):
            self._brightness_file = os.path.join(self.sysfs_path, "brightness")
            self._max_brightness_file = os.path.join(self.sysfs_path, "max_brightness")

        self.max_brightness: int = self._resolve_max_brightness(max_brightness)
        self._current_brightness: int = self.max_brightness
        self._current_brightness = self.get_brightness()

    def _detect_sysfs_path(self) -> Optional[str]:
        """探测宿主机可用的背光 sysfs 路径"""
        candidates = [
            DEFAULT_SYSFS_PATH,
            "/sys/class/backlight/backlight",
            "/sys/class/backlight/panel0-backlight",
        ]
        for path in candidates:
            if os.path.exists(path):
                return path
        return None

    def _resolve_max_brightness(self, explicit_max: Optional[int]) -> int:
        """解析硬件支持的最大亮度值"""
        if explicit_max is not None:
            return max(1, explicit_max)

        if self._max_brightness_file and os.path.exists(self._max_brightness_file):
            try:
                with open(self._max_brightness_file, "r", encoding="utf-8") as f:
                    return max(1, int(f.read().strip()))
            except (IOError, ValueError):
                pass
        return DEFAULT_MAX_BRIGHTNESS

    def get_brightness(self) -> int:
        """从 sysfs 读取当前背光亮度值 (失败则回退至内存记录)"""
        if self._brightness_file and os.path.exists(self._brightness_file):
            try:
                with open(self._brightness_file, "r", encoding="utf-8") as f:
                    self._current_brightness = int(f.read().strip())
                    return self._current_brightness
            except (IOError, ValueError):
                pass
        return self._current_brightness

    def set_brightness(self, value: int) -> None:
        """设置背光亮度，严格限制在 [0, max_brightness] 范围"""
        clamped_value = max(0, min(self.max_brightness, int(value)))
        self._current_brightness = clamped_value

        if self._brightness_file and os.path.exists(self._brightness_file):
            try:
                with open(self._brightness_file, "w", encoding="utf-8") as f:
                    f.write(f"{clamped_value}\n")
            except IOError as err:
                # 记录写入异常但不阻断程序继续
                pass

    def instant_on(self, value: Optional[int] = None) -> None:
        """
        瞬间点亮/恢复屏幕亮度
        单次 I/O 写入，保证唤醒延时 < 50ms
        """
        target = self.max_brightness if value is None else value
        self.set_brightness(target)

    def fade_out(
        self,
        duration_seconds: float = 0.5,
        steps: int = 10,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        """平滑淡出至 0 熄屏"""
        self.fade_to(0, duration_seconds=duration_seconds, steps=steps, sleeper=sleeper)

    def fade_to(
        self,
        target: int,
        duration_seconds: float = 0.5,
        steps: int = 10,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        """
        平滑渐变到指定亮度
        按步进阶段逐级写入 sysfs，提供柔和的视觉过渡
        """
        start = self.get_brightness()
        clamped_target = max(0, min(self.max_brightness, int(target)))
        if start == clamped_target:
            return

        total_steps = max(1, steps)
        step_interval = duration_seconds / total_steps if duration_seconds > 0 else 0.0

        for i in range(1, total_steps + 1):
            ratio = i / total_steps
            new_val = round(start + (clamped_target - start) * ratio)
            self.set_brightness(new_val)
            if i < total_steps and step_interval > 0:
                sleeper(step_interval)
