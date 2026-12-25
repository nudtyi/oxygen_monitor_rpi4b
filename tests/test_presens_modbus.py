"""
第二阶段真实 PreSens OXYBase WR-RS485M Modbus RTU 驱动单元测试 (tests/test_presens_modbus.py)
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path
from typing import Dict

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.communication.comm_manager import CommunicationManager
from backend.communication.presens_modbus import (
    UNIT_O2_PPM_MG_L,
    UNIT_O2_VOL_PCT,
    UNIT_TEMP_C,
    PreSensModbusDeviceDriver,
    append_crc16,
    decode_cdab_float32,
    decode_presens_ascii,
    encode_cdab_float32,
    encode_cdab_uint32,
    probe_presens_handshake_readonly,
    verify_crc16,
)
from config import PreSensProtocolConfig, SerialConfig


class VirtualOXYBaseProbe:
    """复刻真机 (FW AAL 1.3.0.23 / SN SAFT0001002503) 协议行为的内存 Modbus 从站。"""

    def __init__(self, slave_id: int = 1) -> None:
        self.slave_id = slave_id
        self.regs: Dict[int, int] = {}
        self.write_count = 0

        self._put_ascii(1023, "06.07.2020      ", 8)
        self._put_ascii(1031, "AAL 1.3.0.23    ", 8)
        self._put_ascii(1063, "SAFT0001002503  ", 8)
        self._put_u32(2089, UNIT_O2_VOL_PCT)
        self._put_u32(2409, UNIT_TEMP_C)
        self._put_f32(3115, 0.0)
        self._put_u32(3499, 0)
        self._put_u32(5611, 1)
        self._put_u32(5703, 0)
        self.set_live_values(do_val=8.12, water_temp_c=24.6, pressure_hpa=1008.5)

    def _put_ascii(self, start: int, text: str, count: int) -> None:
        raw = text.ljust(count * 2)[: count * 2].encode("iso-8859-1")
        for i in range(count):
            self.regs[start + i] = (raw[2 * i + 1] << 8) | raw[2 * i]

    def _put_u32(self, start: int, val: int) -> None:
        w0, w1 = encode_cdab_uint32(val)
        self.regs[start], self.regs[start + 1] = w0, w1

    def _put_f32(self, start: int, val: float) -> None:
        w0, w1 = encode_cdab_float32(val)
        self.regs[start], self.regs[start + 1] = w0, w1

    def set_live_values(self, do_val: float, water_temp_c: float, pressure_hpa: float, err: int = 0) -> None:
        self._put_f32(4895, pressure_hpa)
        self._put_f32(4897, 314000.0)
        self._put_f32(4899, 121000.0)
        self._put_f32(4901, 25.22)
        self._put_f32(4903, water_temp_c)
        self._put_f32(4905, do_val)
        self._put_u32(4907, err)

    def exchange(self, req: bytes) -> bytes:
        assert verify_crc16(req)
        sid, fc = req[0], req[1]
        if sid != self.slave_id:
            return b""
        if fc == 0x03:
            addr, cnt = struct.unpack(">HH", req[2:6])
            words = [self.regs.get(addr + i, 0) for i in range(cnt)]
            return append_crc16(bytes([sid, fc, cnt * 2]) + b"".join(struct.pack(">H", w) for w in words))
        if fc == 0x10:
            addr, cnt, bc = struct.unpack(">HHB", req[2:7])
            vals = struct.unpack(f">{cnt}H", req[7 : 7 + bc])
            for i, v in enumerate(vals):
                self.regs[addr + i] = v
            self.write_count += 1
            return append_crc16(struct.pack(">BBHH", sid, fc, addr, cnt))
        return append_crc16(bytes([sid, fc | 0x80, 0x01]))


def test_real_hardware_ascii_and_cdab_codecs() -> None:
    """比对真机 COM7 实测返回的固件版本号与温度寄存器字节。"""
    # 真机返回: 41 41 20 4C 2E 31 2E 33 2E 30 33 32 20 20 20 20 -> "AAL 1.3.0.23"
    fw_words = [0x4141, 0x204C, 0x2E31, 0x2E33, 0x2E30, 0x3332, 0x2020, 0x2020]
    assert decode_presens_ascii(fw_words) == "AAL 1.3.0.23"
    # 真机返回水温 ['0x9193', '0x41DA'] -> 27.321 °C
    assert decode_cdab_float32([0x9193, 0x41DA]) == pytest.approx(27.321, abs=1e-3)


def test_presens_driver_flash_protection_and_device_temp_not_fabricated() -> None:
    """验证 Read-Before-Write Flash 寿命保护、真实 DO/水温读取，以及无设备温度寄存器时严格返回 None。"""
    probe = VirtualOXYBaseProbe(slave_id=1)
    serial_cfg = SerialConfig(port="VIRTUAL", baudrate=19200, bytesize=8, parity="N", stopbits=2, slave_id=1)
    proto_cfg = PreSensProtocolConfig(post_write_delay_ms=1, target_interval_sec=3)
    comm = CommunicationManager(serial_cfg)

    # 1. 只读握手测试零写入
    hs = probe_presens_handshake_readonly(serial_cfg, proto_cfg, virtual_exchange=probe.exchange)
    assert hs["success"] is True
    assert hs["firmware_version"] == "AAL 1.3.0.23"
    assert hs["serial_number"] == "SAFT0001002503"
    assert probe.write_count == 0

    # 2. 首次连接自动切换单位为 mg/L (0x80) 与激活 3s 采样率 (共 2 次 Flash 写)
    drv = PreSensModbusDeviceDriver(comm, proto_cfg, virtual_exchange=probe.exchange)
    assert drv.connect() is True
    assert drv.flash_writes == 2
    assert drv.active_o2_unit == UNIT_O2_PPM_MG_L

    sample = drv.read_sample()
    assert sample.data_source == "REAL_DEVICE"
    assert sample.comm_ok is True
    assert sample.do_mg_l == pytest.approx(8.12, abs=1e-3)
    assert sample.water_temp_c == pytest.approx(24.6, abs=1e-2)
    assert sample.device_temp_c is None  # 严禁虚构设备电子仓温度！
    assert sample.ambient_pressure_hpa == pytest.approx(1008.5, abs=0.1)

    # 3. 二次连接同一探头：0 次 Flash 写入
    drv2 = PreSensModbusDeviceDriver(comm, proto_cfg, virtual_exchange=probe.exchange)
    assert drv2.connect() is True
    assert drv2.flash_writes == 0
