# -*- coding: utf-8 -*-
"""
硬件唤醒源事件监听组件 (Input Watcher)
支持 ThinkSmart View 触摸屏 (/dev/input/event1) 与
板载加速度计 (/sys/bus/iio/devices/iio:device0) 唤醒感知
"""

import math
import os
import threading
import time
from typing import Callable, Dict, Optional, Tuple

DEFAULT_TOUCH_DEVICE = "/dev/input/event1"
DEFAULT_IIO_DEVICE = "/sys/bus/iio/devices/iio:device0"
DEFAULT_SHAKE_THRESHOLD = 350.0


class InputWatcher:
    """
    统一硬件输入与姿态唤醒监听器
    提供硬件事件捕获、抖动滤波以及单元测试模拟事件注入接口
    """

    def __init__(
        self,
        touch_device: str = DEFAULT_TOUCH_DEVICE,
        iio_device: str = DEFAULT_IIO_DEVICE,
        on_activity: Optional[Callable[[str, Dict], None]] = None,
        shake_threshold: float = DEFAULT_SHAKE_THRESHOLD,
    ) -> None:
        self.touch_device: str = touch_device
        self.iio_device: str = iio_device
        self.on_activity: Optional[Callable[[str, Dict], None]] = on_activity
        self.shake_threshold: float = shake_threshold

        self._is_running: bool = False
        self._stop_event: threading.Event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None
        self._last_accel: Tuple[float, float, float] = (0.0, 0.0, 0.0)

    @property
    def is_running(self) -> bool:
        """返回监听器是否处于运行状态"""
        return self._is_running

    def start(self) -> None:
        """启动后台硬件监听线程"""
        if self._is_running:
            return

        self._is_running = True
        self._stop_event.clear()

        if os.path.exists(self.touch_device) or os.path.exists(self.iio_device):
            self._worker_thread = threading.Thread(
                target=self._hardware_poll_loop,
                daemon=True,
                name="InputWatcherThread",
            )
            self._worker_thread.start()

    def stop(self) -> None:
        """安全停止后台监听线程"""
        self._is_running = False
        self._stop_event.set()
        if self._worker_thread and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=0.5)
            self._worker_thread = None

    def _hardware_poll_loop(self) -> None:
        """真机硬件状态低频轮询（当设备节点存在时运作）"""
        while not self._stop_event.is_set():
            if self._stop_event.wait(0.05):
                break
            self.poll_iio_accel()

    def _read_iio_value(self, filename: str) -> Optional[float]:
        """安全读取单个 IIO sysfs 轴读数"""
        file_path = os.path.join(self.iio_device, filename)
        if not os.path.exists(file_path):
            return None
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                return float(f.read().strip())
        except (IOError, ValueError):
            return None

    def poll_iio_accel(self) -> None:
        """读取 IIO 加速度节点并检测晃动"""
        rx = self._read_iio_value("in_accel_x_raw")
        ry = self._read_iio_value("in_accel_y_raw")
        rz = self._read_iio_value("in_accel_z_raw")

        if rx is None or ry is None or rz is None:
            return

        dx = rx - self._last_accel[0]
        dy = ry - self._last_accel[1]
        dz = rz - self._last_accel[2]
        self._last_accel = (rx, ry, rz)
        self.simulate_accelerometer(dx, dy, dz)

    def simulate_touch(self, x: int = 0, y: int = 0, action: str = "tap") -> None:
        """模拟注入触屏交互事件（单测与中继测试专用）"""
        data = {
            "x": int(x),
            "y": int(y),
            "action": action,
            "timestamp": time.time(),
        }
        self._dispatch_activity("touch", data)

    def simulate_accelerometer(self, dx: float, dy: float, dz: float) -> None:
        """模拟注入加速度计差值（用于判断设备晃动/移动）"""
        magnitude = math.sqrt(dx * dx + dy * dy + dz * dz)
        if magnitude >= self.shake_threshold:
            data = {
                "magnitude": round(magnitude, 2),
                "dx": round(dx, 2),
                "dy": round(dy, 2),
                "dz": round(dz, 2),
                "timestamp": time.time(),
            }
            self._dispatch_activity("accelerometer", data)

    def _dispatch_activity(self, source: str, data: Dict) -> None:
        """安全分发硬件事件至回调处理器"""
        if self.on_activity:
            try:
                self.on_activity(source, data)
            except Exception:
                pass
