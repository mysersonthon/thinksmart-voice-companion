# -*- coding: utf-8 -*-
"""
Vishay VCNL4200 I2C 接近传感器驱动与抗噪滤波模块
Lenovo ThinkSmart View 硬件感知守护进程核心组件
"""

import collections
from typing import Callable, Dict, List, Optional, Protocol, Tuple, runtime_checkable

# VCNL4200 硬件寄存器与关键常数定义
VCNL4200_DEFAULT_ADDR = 0x51
VCNL4200_EXPECTED_ID = 0x1058

REG_PS_CONF1_2 = 0x00
REG_PS_THDL = 0x01
REG_PS_THDH = 0x02
REG_PS_CONF3_MS = 0x03
REG_PS_DATA = 0x08
REG_DEVICE_ID = 0x0E


@runtime_checkable
class I2CAdapter(Protocol):
    """I2C 总线适配器协议，解耦 Linux smbus2 与单元测试 Mock"""

    def read_word_data(self, addr: int, register: int) -> int:
        """从指定从机地址与寄存器读取 16 位整数"""
        ...

    def write_word_data(self, addr: int, register: int, value: int) -> None:
        """向指定从机地址与寄存器写入 16 位整数"""
        ...

    def close(self) -> None:
        """释放 I2C 总线资源"""
        ...


class SMBusAdapter:
    """Linux 原生 smbus2 硬件适配器"""

    def __init__(self, bus_number: int = 0) -> None:
        try:
            import smbus2  # pylint: disable=import-outside-toplevel
            self._bus = smbus2.SMBus(bus_number)
        except ImportError as err:
            raise ImportError(
                "smbus2 未在宿主机安装。真机运行需已安装 python3-smbus2，单测环境请注入 MockI2CAdapter。"
            ) from err

    def read_word_data(self, addr: int, register: int) -> int:
        return self._bus.read_word_data(addr, register)

    def write_word_data(self, addr: int, register: int, value: int) -> None:
        self._bus.write_word_data(addr, register, value)

    def close(self) -> None:
        if self._bus:
            self._bus.close()
            self._bus = None


class MockI2CAdapter:
    """单元测试专用内存 Mock 适配器"""

    def __init__(self, initial_registers: Optional[Dict[int, int]] = None) -> None:
        self.registers: Dict[int, int] = dict(initial_registers or {})
        self.written_registers: Dict[int, int] = {}
        self.read_sequences: Dict[int, List[int]] = {}
        self.closed: bool = False

    def set_read_sequence(self, register: int, sequence: List[int]) -> None:
        self.read_sequences[register] = list(sequence)

    def read_word_data(self, addr: int, register: int) -> int:
        if register in self.read_sequences and self.read_sequences[register]:
            return self.read_sequences[register].pop(0)
        return self.registers.get(register, 0)

    def write_word_data(self, addr: int, register: int, value: int) -> None:
        self.written_registers[register] = value
        self.registers[register] = value

    def close(self) -> None:
        self.closed = True


class VCNL4200:
    """
    Vishay VCNL4200 接近传感器驱动类
    提供硬件初始化、16位测距读取、自适应底噪校准与滑动平均动态抗噪滤波
    """

    def __init__(
        self,
        bus_number: int = 0,
        address: int = VCNL4200_DEFAULT_ADDR,
        i2c_adapter: Optional[I2CAdapter] = None,
        window_size: int = 5,
        proximity_threshold: int = 150,  # 调优: 15~35cm 灵敏捕获 (原 300 门槛过高，30cm 难以触发; 150 显著高于底噪 ~15 且灵敏)
        on_proximity_detected: Optional[Callable[[int], None]] = None,
    ) -> None:
        self.bus_number = bus_number
        self.address = address
        self.window_size = max(1, window_size)
        self.proximity_threshold = proximity_threshold
        self.on_proximity_detected = on_proximity_detected

        self.adapter = i2c_adapter if i2c_adapter is not None else SMBusAdapter(bus_number)
        self.baseline: float = 0.0
        self.filtered_value: float = 0.0
        self.is_near: bool = False
        self.is_closed: bool = False

        self._window: collections.deque = collections.deque(maxlen=self.window_size)

    def read_device_id(self) -> int:
        """读取 0x0E 寄存器返回 16-bit 芯片 ID"""
        return self.adapter.read_word_data(self.address, REG_DEVICE_ID)

    def init_sensor(self, conf1_2: int = 0x08AA, conf3_ms: Optional[int] = 0x07CA) -> bool:
        """
        初始化传感器:
        1. 严格校验设备 ID 是否为 0x1058，防止误操作或硬件离线
        2. 写入 PS_CONF1/2 (0x00) 开启接近感应与采样率
        3. 写入 PS_CONF3/MS (0x03) 开启发射驱动与阳光抗噪
        """
        actual_id = self.read_device_id()
        if actual_id != VCNL4200_EXPECTED_ID:
            raise ValueError(
                f"Invalid VCNL4200 Device ID: expected 0x{VCNL4200_EXPECTED_ID:04X}, got 0x{actual_id:04X}"
            )

        self.adapter.write_word_data(self.address, REG_PS_CONF1_2, conf1_2)
        if conf3_ms is not None:
            self.adapter.write_word_data(self.address, REG_PS_CONF3_MS, conf3_ms)
        return True

    def read_proximity_raw(self) -> int:
        """读取 0x08 寄存器 16-bit 原始接近反射强度"""
        return self.adapter.read_word_data(self.address, REG_PS_DATA)

    def calibrate_baseline(self, samples: int = 5) -> float:
        """采集多组静态读数建立自适应底噪基线"""
        valid_samples = max(1, samples)
        readings = [self.read_proximity_raw() for _ in range(valid_samples)]
        self.baseline = float(sum(readings)) / float(valid_samples)
        return self.baseline

    def update(self, raw_value: Optional[int] = None) -> Tuple[float, bool]:
        """
        推入单步采样并执行滑动平均滤波与阈值判定
        :param raw_value: 若提供则使用给定数值 (测试/注入)，若为 None 则从 I2C 硬件读取
        :return: (filtered_distance, is_near)
        """
        if raw_value is None:
            raw_value = self.read_proximity_raw()

        self._window.append(raw_value)
        self.filtered_value = float(sum(self._window)) / float(len(self._window))

        was_near = self.is_near
        is_near_now = self.filtered_value >= self.proximity_threshold

        # 上升沿边缘触发: 从远离变为接近时触发一次事件回调
        if is_near_now and not was_near and self.on_proximity_detected:
            self.on_proximity_detected(int(self.filtered_value))

        self.is_near = is_near_now
        return self.filtered_value, self.is_near

    def poll_once(self) -> Tuple[float, bool]:
        """单次轮询更新 (20Hz 循环推荐调用)"""
        return self.update()

    def read_proximity_filtered(self) -> Tuple[float, bool]:
        """读取并返回滤波后的接近测距与判定状态 (契约别名)"""
        return self.poll_once()

    def close(self) -> None:
        """关闭并释放底座总线连接"""
        if not self.is_closed:
            self.adapter.close()
            self.is_closed = True

    def __enter__(self) -> "VCNL4200":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()
