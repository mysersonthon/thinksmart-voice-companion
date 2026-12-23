# -*- coding: utf-8 -*-
"""
ThinkSmart View 桌面萌宠整机功耗与休眠守护进程 (Sleep & Backlight Daemon)
管理 300s 空闲倒计时状态机、背光平滑熄屏与纳秒级接近/触控唤醒
"""

from enum import Enum
import threading
import time
from typing import Callable, Dict, Optional

from backlight import BacklightController
from input_watcher import InputWatcher

DEFAULT_IDLE_TIMEOUT_SECONDS = 300.0  # 5 分钟无交互超时


class DaemonState(str, Enum):
    """守护进程全局运行状态枚举"""
    ACTIVE = "active"
    BLANKED_SLEEP = "blanked_sleep"


class SleepDaemon:
    """
    休眠与背光控制中枢守护进程
    统一汇总 VCNL4200 接近感应、触摸屏与加速度计事件，
    驱动状态机翻转、背光淡出熄灭与瞬间唤醒
    """

    def __init__(
        self,
        backlight: BacklightController,
        input_watcher: Optional[InputWatcher] = None,
        idle_timeout_seconds: float = DEFAULT_IDLE_TIMEOUT_SECONDS,
        on_ui_event: Optional[Callable[[Dict], None]] = None,
        clock: Callable[[], float] = time.monotonic,
        fade_sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self.backlight: BacklightController = backlight
        self.input_watcher: Optional[InputWatcher] = input_watcher
        self.idle_timeout_seconds: float = float(idle_timeout_seconds)
        self.on_ui_event: Optional[Callable[[Dict], None]] = on_ui_event
        self.clock: Callable[[], float] = clock
        self.fade_sleeper: Callable[[float], None] = fade_sleeper

        self.state: DaemonState = DaemonState.ACTIVE
        self.last_activity_time: float = self.clock()

        self._is_running: bool = False
        self._stop_event: threading.Event = threading.Event()
        self._loop_thread: Optional[threading.Thread] = None

        # 绑定 input_watcher 活动中继
        if self.input_watcher:
            self.input_watcher.on_activity = self._on_watcher_activity

    def _on_watcher_activity(self, source: str, data: Dict) -> None:
        """接收 input_watcher 转发的硬件事件"""
        self.notify_activity(source, data)

    def notify_activity(self, source: str, data: Optional[Dict] = None) -> None:
        """
        接收到任何硬件活动时调用 (接近感应 / 触屏 / 加速度晃动)
        若处于熄屏状态，立即执行 <50ms 瞬间点亮唤醒
        若处于活跃状态，刷新空闲倒计时
        """
        now = self.clock()

        if self.state == DaemonState.BLANKED_SLEEP:
            # 瞬间点亮背光至最大亮度 4095
            self.backlight.instant_on(4095)
            self.state = DaemonState.ACTIVE
            self.last_activity_time = now

            # 向前端 pet-ui 推送唤醒通知（萌宠睁眼探头）
            if source == "proximity":
                dist = data.get("distance", 0) if data else 0
                self._emit_ui({"type": "proximity_wake", "distance": dist, "timestamp": now})
            self._emit_ui({"type": "state_change", "state": "idle"})
        else:
            # 刷新活动时间戳
            self.last_activity_time = now

    def tick(self, now: Optional[float] = None) -> None:
        """
        状态机心跳评估
        检查空闲时长是否达到 idle_timeout_seconds，超时则触发熄屏休眠
        """
        current_time = self.clock() if now is None else now

        if self.state == DaemonState.ACTIVE:
            elapsed = current_time - self.last_activity_time
            if elapsed >= self.idle_timeout_seconds:
                self._trigger_sleep_sequence()

    def _trigger_sleep_sequence(self) -> None:
        """执行休眠序列：通知 UI 打瞌睡 -> 背光淡出为 0 -> 状态切至 BLANKED_SLEEP"""
        self._emit_ui({"type": "state_change", "state": "sleeping"})
        self._emit_ui({"type": "emotion", "emotion": "sleepy"})

        # 平滑淡出背光至 0 完全熄屏
        self.backlight.fade_out(duration_seconds=0.3, steps=6, sleeper=self.fade_sleeper)
        self.state = DaemonState.BLANKED_SLEEP

    def _emit_ui(self, event: Dict) -> None:
        """安全分发 UI 总线事件"""
        if self.on_ui_event:
            try:
                self.on_ui_event(event)
            except Exception:
                pass

    def start(self) -> None:
        """启动守护进程主循环与硬件监听器"""
        if self._is_running:
            return

        self._is_running = True
        self._stop_event.clear()

        if self.input_watcher:
            self.input_watcher.start()

        self._loop_thread = threading.Thread(
            target=self._run_loop,
            daemon=True,
            name="SleepDaemonLoop",
        )
        self._loop_thread.start()

    def stop(self) -> None:
        """安全停止守护进程与关联硬件监听器"""
        self._is_running = False
        self._stop_event.set()

        if self.input_watcher:
            self.input_watcher.stop()

        if self._loop_thread and self._loop_thread.is_alive():
            self._loop_thread.join(timeout=0.5)
            self._loop_thread = None

    def _run_loop(self) -> None:
        """常驻心跳检测循环"""
        while not self._stop_event.is_set():
            if self._stop_event.wait(0.1):
                break
            self.tick()
