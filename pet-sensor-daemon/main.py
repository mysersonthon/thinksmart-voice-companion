# -*- coding: utf-8 -*-
"""
ThinkSmart View 桌面萌宠传感器与休眠守护进程服务入口 (Main Entrypoint)
连接 VCNL4200 接近感应、输入设备监听与背光自愈控制
"""

import logging
import os
import signal
import sys
import threading
import time
import urllib.request
from typing import Any, Optional

from backlight import BacklightController
from daemon import SleepDaemon
from input_watcher import InputWatcher
from proximity_broadcaster import ProximityBroadcaster
from vcnl4200 import SMBusAdapter, VCNL4200
from bma253 import BMA253, SysfsIIOAdapter

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("pet-sensor-daemon")

WAKE_URL = "http://127.0.0.1:8090/api/wake"


def send_local_wake_event(url: str = WAKE_URL) -> bool:
    """向本地语音前台服务发送唤醒心跳"""
    try:
        req = urllib.request.Request(
            url,
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=1.0) as resp:
            return resp.status == 200
    except Exception:
        return False


class SensorDaemonApp:
    """整机传感器守护主程序"""

    def __init__(
        self,
        idle_timeout: float = 300.0,
        backlight: Optional[BacklightController] = None,
        watcher: Optional[InputWatcher] = None,
        sensor: Optional[VCNL4200] = None,
        bma253: Optional[BMA253] = None,
        max_consecutive_errors: int = 3,
        broadcaster: Optional[ProximityBroadcaster] = None,
        poll_interval: float = 0.05,
    ) -> None:
        self.idle_timeout = idle_timeout
        self.poll_interval = poll_interval
        self.stop_event = threading.Event()
        self.backlight = backlight or BacklightController()
        self.watcher = watcher or InputWatcher()
        self.sensor: Optional[VCNL4200] = sensor or self._init_sensor()
        self.bma253: Optional[BMA253] = bma253 or self._init_bma253()
        self.max_consecutive_errors = max_consecutive_errors
        self.consecutive_sensor_errors: int = 0
        self.broadcaster = broadcaster if broadcaster is not None else ProximityBroadcaster()
        if self.broadcaster is not None and self.bma253 is not None:
            self.broadcaster.on_orientation_changed = self.bma253.set_orientation

        self.daemon = SleepDaemon(
            backlight=self.backlight,
            input_watcher=self.watcher,
            idle_timeout_seconds=self.idle_timeout,
            on_ui_event=self._on_ui_event,
        )
        self.proximity_thread: Optional[threading.Thread] = None

    def _init_bma253(self) -> Optional[BMA253]:
        """尝试初始化 BMA253 加速度计"""
        iio_path = "/sys/bus/iio/devices/iio:device0"
        if not os.path.exists(iio_path):
            logger.debug("未发现 BMA253 IIO 设备路径 (%s)，进入纯单测/降级模式", iio_path)
            return None
        try:
            adapter = SysfsIIOAdapter(device_path=iio_path)
            sensor = BMA253(adapter=adapter)
            logger.info("BMA253 加速度计初始化成功 (%s)", iio_path)
            return sensor
        except Exception as err:
            logger.warning("BMA253 初始化降级: %s", err)
            return None

    def _init_sensor(self) -> Optional[VCNL4200]:
        """尝试初始化 VCNL4200 接近传感器"""
        try:
            adapter = SMBusAdapter(bus_number=0)
            sensor = VCNL4200(bus_number=0, i2c_adapter=adapter, proximity_threshold=150)
            logger.info("VCNL4200 硬件传感器初始化成功 (i2c-0: 0x51, 阈值 150)")
            return sensor
        except Exception as err:
            logger.warning("VCNL4200 初始化降级: %s", err)
            return None

    def _on_ui_event(self, event: dict) -> None:
        """处理守护进程分发的 UI / 状态通知事件（严格遵循静默原则，不触发任何语音唤醒）"""
        event_type = event.get("type")
        if event_type == "proximity_wake":
            logger.info("捕获手势接近事件，执行静默背光唤醒与动效触发（严格静默原则，严禁乱出声）")
        elif event_type == "state_change":
            logger.debug("守护进程状态变更通知: %s", event.get("state"))

    def _poll_step(self) -> None:
        """单次接近传感器与重力感应采样判定"""
        self._poll_proximity()
        self._poll_motion()

    def _poll_proximity(self) -> None:
        """接近传感器采样"""
        if not self.sensor:
            return
        try:
            raw_val, is_detected = self.sensor.read_proximity_filtered()
            self.consecutive_sensor_errors = 0
            if self.broadcaster is not None:
                self.broadcaster.publish(is_near=is_detected, distance=raw_val)
            if is_detected:
                self.daemon.notify_activity("proximity", {"distance": raw_val})
        except Exception as err:
            self.consecutive_sensor_errors += 1
            if self.consecutive_sensor_errors >= self.max_consecutive_errors:
                logger.warning(
                    "接近传感器连续读取异常 (已连续失败 %d 次): %s",
                    self.consecutive_sensor_errors,
                    err,
                )
            else:
                logger.debug("接近传感器读数跳动: %s", err)

    def _poll_motion(self) -> None:
        """BMA253 加速度计重力感应与摇晃采样"""
        if not self.bma253:
            return
        try:
            state = self.bma253.update()
            self._dispatch_motion(state)
        except Exception as err:
            logger.debug("BMA253 采样异常: %s", err)

    def _dispatch_motion(self, state: Any) -> None:
        """分发重力与摇晃事件（严格遵循静默与防误触原则）"""
        if self.broadcaster is not None:
            self.broadcaster.publish_motion(
                tilt=state.tilt,
                is_shaking=state.is_shaking,
                gx=state.gx,
                gy=state.gy,
                gz=state.gz,
            )
        # 🛡️ 消除桌面震动误亮屏痛点：
        # 仅当背光处于激活态 (ACTIVE) 时，重力倾斜与晃动才延长活跃倒计时；
        # 处于休眠熄屏态 (BLANKED_SLEEP) 时，严禁被桌面轻微震动点亮屏幕！
        # 熄屏唤醒唯二法定合法来源：VCNL4200 手势接近 (proximity) 或 物理触摸/按键 (touch/key)
        if self.daemon.state.value == "active":
            if state.is_shaking or state.tilt != "none":
                self.daemon.notify_activity("motion", state.to_dict())

    def _proximity_loop(self) -> None:
        """接近传感器高频低延迟轮询线程 (20Hz, <=50ms 响应)"""
        while not self.stop_event.is_set():
            if self.stop_event.wait(self.poll_interval):
                break
            self._poll_step()

    def start(self) -> None:
        """启动守护进程核心主循环"""
        logger.info("启动桌面萌宠传感器与休眠守护服务...")
        self.daemon.start()
        if self.broadcaster is not None:
            self.broadcaster.start()

        if self.sensor or self.bma253:
            self.proximity_thread = threading.Thread(
                target=self._proximity_loop,
                daemon=True,
                name="SensorPoller",
            )
            self.proximity_thread.start()

    def _stop_thread(self) -> None:
        """终止接近传感器轮询线程"""
        if self.proximity_thread and self.proximity_thread.is_alive():
            self.proximity_thread.join(timeout=1.0)
            self.proximity_thread = None

    def _close_sensor(self) -> None:
        """安全释放传感器句柄"""
        if self.sensor is not None:
            try:
                self.sensor.close()
            finally:
                self.sensor = None

    def stop(self) -> None:
        """停止守护进程"""
        logger.info("正在停止传感器守护进程...")
        self.stop_event.set()
        self._stop_thread()
        self.daemon.stop()
        if self.broadcaster is not None:
            self.broadcaster.stop()
        self._close_sensor()
        logger.info("守护进程已安全退出")

    def run_forever(self) -> None:
        """常驻执行等待系统信号"""
        self.start()

        def _handle_exit(signum, frame):
            logger.info("收到退出信号 (%s)，准备终止", signum)
            self.stop()
            sys.exit(0)

        signal.signal(signal.SIGINT, _handle_exit)
        signal.signal(signal.SIGTERM, _handle_exit)

        while not self.stop_event.wait(1.0):
            pass


def main() -> None:
    app = SensorDaemonApp()
    app.run_forever()


if __name__ == "__main__":
    main()
