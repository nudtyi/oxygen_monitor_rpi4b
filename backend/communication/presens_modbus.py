"""
PreSens OXYBase WR-RS485M 真实 Modbus RTU 硬件驱动模块 (backend/communication/presens_modbus.py)
严格依据工作区官方手册及真机 (SAFT0001002503 / FW AAL 1.3.0.23) 实测结果实现：
1. 物理层通过 PySerial (RS485 帧间 3.5T 静默定时、自动重连与超时保护) 收发完整 Modbus RTU 帧。
2. 32 位 Float / Integer 采用真机实测 CDAB 字序（单字大端、低字在低地址寄存器）。
3. 16 位 ASCII 字符串采用真机实测低字节在前顺序（精确解析 "AAL 1.3.0.23" / "SAFT0001002503"）。
4. 写操作遵循官方强制 300 ms 保护延时，且初始化采用 Read-Before-Write 策略保护 10,000 次 Flash 寿命。
5. 严格遵守不虚构缺失通道原则：OXYBase WR-RS485M 仅内置单个水体 NTC 温度通道 (Reg 4903)，
   不具备独立设备电子仓温度寄存器，因此 device_temp_c 严格返回 None（前端显示“不可用”）。
"""

from __future__ import annotations

import logging
import struct
import threading
import time
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import serial

from backend.communication.comm_manager import (
    BaseDeviceDriver,
    CommunicationManager,
    RawDeviceSample,
)
from backend.services.do_converter import calculate_do_saturation_mg_l
from config import PreSensProtocolConfig, SerialConfig

logger = logging.getLogger(__name__)

# PreSens 官方 Tab.12 氧单位代码
UNIT_O2_VOL_PCT = 0x10
UNIT_O2_AIR_SAT = 0x20
UNIT_O2_PPB_UG_L = 0x40
UNIT_O2_PPM_MG_L = 0x80
UNIT_O2_UMOL_L = 0x04000000

# PreSens 官方 Tab.5 温度单位代码
UNIT_TEMP_K = 0x02
UNIT_TEMP_C = 0x04
UNIT_TEMP_F = 0x08

# PreSens 官方 Tab.11 错误寄存器位定义
PRESENS_ERROR_BITS: Dict[int, str] = {
    0: "参考通道溢出",
    1: "温度过高停止测量",
    2: "参考光电检测器溢出A",
    3: "信号通道溢出",
    6: "信号幅值过低/未装OEC荧光帽",
    7: "脉冲计数达到上限",
    8: "参考幅值超范围",
    9: "信号光电检测器溢出",
    10: "参考光电检测器溢出B",
    11: "内部存储写错误",
    12: "内部PME超时",
}


class PreSensModbusError(Exception):
    """PreSens Modbus RTU 通信异常。"""


def compute_crc16(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if (crc & 1) else (crc >> 1)
    return crc & 0xFFFF


def append_crc16(frame_without_crc: bytes) -> bytes:
    crc = compute_crc16(frame_without_crc)
    return frame_without_crc + bytes([crc & 0xFF, (crc >> 8) & 0xFF])


def verify_crc16(frame: bytes) -> bool:
    if len(frame) < 4:
        return False
    return compute_crc16(frame[:-2]) == (frame[-2] | (frame[-1] << 8))


def decode_cdab_float32(regs: Sequence[int]) -> float:
    """将 2 个 16-bit 寄存器按 PreSens 官方 CDAB 字序解码为 IEEE-754 float32。"""
    low_word = regs[0] & 0xFFFF
    high_word = regs[1] & 0xFFFF
    raw = struct.pack(">HH", high_word, low_word)
    return float(struct.unpack(">f", raw)[0])


def encode_cdab_float32(value: float) -> List[int]:
    high_word, low_word = struct.unpack(">HH", struct.pack(">f", float(value)))
    return [low_word, high_word]


def decode_cdab_uint32(regs: Sequence[int]) -> int:
    low_word = regs[0] & 0xFFFF
    high_word = regs[1] & 0xFFFF
    return (high_word << 16) | low_word


def encode_cdab_uint32(value: int) -> List[int]:
    v = int(value) & 0xFFFFFFFF
    return [v & 0xFFFF, (v >> 16) & 0xFFFF]


def decode_presens_ascii(regs: Sequence[int]) -> str:
    """经真机 (FW AAL 1.3.0.23 / SN SAFT0001002503) 验证的字符串解码：低字节为第1字符，高字节为第2字符。"""
    buf = bytearray()
    for r in regs:
        lo = r & 0xFF
        hi = (r >> 8) & 0xFF
        if lo:
            buf.append(lo)
        if hi:
            buf.append(hi)
    return buf.decode("iso-8859-1", errors="replace").strip()


def decode_error_bits(error_code: int) -> List[str]:
    if error_code == 0:
        return []
    out = [f"Bit{b}:{desc}" for b, desc in PRESENS_ERROR_BITS.items() if error_code & (1 << b)]
    return out or [f"未知故障码 0x{error_code:X}"]


class PreSensModbusRTUClient:
    """底层 PreSens Modbus RTU 帧收发客户端（支持真实 PySerial 或虚拟帧测试回调）。"""

    def __init__(
        self,
        serial_cfg: SerialConfig,
        protocol_cfg: PreSensProtocolConfig,
        virtual_exchange: Optional[Callable[[bytes], bytes]] = None,
    ) -> None:
        self.serial_cfg = serial_cfg
        self.protocol_cfg = protocol_cfg
        self._virtual_exchange = virtual_exchange
        self._serial: Optional[serial.Serial] = None
        self._lock = threading.RLock()
        self._last_io_mono = 0.0

    @property
    def is_open(self) -> bool:
        if self._virtual_exchange is not None:
            return True
        return bool(self._serial is not None and self._serial.is_open)

    def open(self) -> None:
        with self._lock:
            if self._virtual_exchange is not None:
                return
            if self._serial is not None and self._serial.is_open:
                return
            self._serial = CommunicationManager.open_pyserial_instance(self.serial_cfg)
            self._serial.reset_input_buffer()
            self._serial.reset_output_buffer()

    def close(self) -> None:
        with self._lock:
            if self._serial is not None:
                try:
                    if self._serial.is_open:
                        self._serial.close()
                except Exception:
                    pass
                finally:
                    self._serial = None

    def _read_exact(self, size: int) -> bytes:
        assert self._serial is not None
        buf = bytearray()
        deadline = time.monotonic() + self.serial_cfg.timeout_sec
        while len(buf) < size:
            chunk = self._serial.read(size - len(buf))
            if chunk:
                buf.extend(chunk)
            elif time.monotonic() >= deadline:
                break
        if len(buf) < size:
            raise PreSensModbusError(f"串口响应超时（期望 {size}B，收到 {len(buf)}B）")
        return bytes(buf)

    def _transceive(self, req: bytes) -> bytes:
        with self._lock:
            if not self.is_open:
                self.open()

            # 保持 >= 4ms 帧间静默间隙
            gap = 0.004
            elapsed = time.monotonic() - self._last_io_mono
            if elapsed < gap:
                time.sleep(gap - elapsed)

            if self._virtual_exchange is not None:
                resp = self._virtual_exchange(req)
                self._last_io_mono = time.monotonic()
                if not resp:
                    raise PreSensModbusError("虚拟从站无响应（超时）")
                return resp

            assert self._serial is not None
            try:
                self._serial.reset_input_buffer()
                self._serial.write(req)
                self._serial.flush()

                header = self._read_exact(3)
                fc = header[1]
                if fc & 0x80:
                    tail = self._read_exact(2)
                elif fc in (0x03, 0x04):
                    tail = self._read_exact(header[2] + 2)
                elif fc == 0x10:
                    tail = self._read_exact(5)
                else:
                    tail = self._read_exact(2)
                self._last_io_mono = time.monotonic()
                return header + tail
            except PreSensModbusError:
                raise
            except (serial.SerialException, OSError) as exc:
                self.close()
                raise PreSensModbusError(f"串口物理读写异常: {exc}") from exc

    def read_holding_registers(self, start_addr: int, count: int) -> Tuple[List[int], str, str]:
        slave_id = int(self.serial_cfg.slave_id or 1)
        req = append_crc16(struct.pack(">BBHH", slave_id, 0x03, start_addr, count))
        last_err: Optional[Exception] = None

        for attempt in range(1, max(1, self.protocol_cfg.max_retries) + 1):
            try:
                resp = self._transceive(req)
                if not verify_crc16(resp):
                    raise PreSensModbusError(f"CRC 校验失败 (reg={start_addr}, rx={resp.hex()})")
                if resp[1] == 0x83:
                    raise PreSensModbusError(f"Modbus 异常响应码 0x{resp[2]:02X} (reg={start_addr})")
                if resp[0] != slave_id or resp[1] != 0x03 or resp[2] != count * 2:
                    raise PreSensModbusError(f"读响应帧格式不匹配: {resp.hex()}")
                regs = list(struct.unpack(f">{count}H", resp[3:-2]))
                return regs, req.hex(" ").upper(), resp.hex(" ").upper()
            except Exception as exc:
                last_err = exc
                if attempt < self.protocol_cfg.max_retries:
                    self.close()
                    time.sleep(0.15)
        assert last_err is not None
        raise PreSensModbusError(str(last_err))

    def write_multiple_registers(self, start_addr: int, values: Sequence[int]) -> Tuple[str, str]:
        slave_id = int(self.serial_cfg.slave_id or 1)
        cnt = len(values)
        hdr = struct.pack(">BBHHB", slave_id, 0x10, start_addr, cnt, cnt * 2)
        body = b"".join(struct.pack(">H", v & 0xFFFF) for v in values)
        req = append_crc16(hdr + body)

        resp = self._transceive(req)
        if not verify_crc16(resp):
            raise PreSensModbusError(f"写响应 CRC 校验失败 (reg={start_addr})")
        if resp[1] == 0x90:
            raise PreSensModbusError(f"写操作被从站拒绝，异常码 0x{resp[2]:02X} (reg={start_addr})")
        if len(resp) != 8 or resp[0] != slave_id or resp[1] != 0x10:
            raise PreSensModbusError(f"写响应帧格式不匹配: {resp.hex()}")

        # 严格遵守官方协议 1.1 节：写操作后必须静默等待 300ms
        delay_sec = max(0.0, self.protocol_cfg.post_write_delay_ms / 1000.0)
        if delay_sec > 0:
            time.sleep(delay_sec)
        return req.hex(" ").upper(), resp.hex(" ").upper()


class PreSensModbusDeviceDriver(BaseDeviceDriver):
    """
    真实 PreSens OXYBase WR-RS485M Modbus RTU 设备驱动。
    支持：
    - 连接时读取固件版本 (1031)、固件日期 (1023)、序列号 (1063) 与盐度 (3115)。
    - Read-Before-Write 自动配置测量模式 (Humid)、单位 (mg/L)、温度单位 (℃) 与连续采样间隔，避免损耗 Flash。
    - 原子读取 4895~4908 综合测量块，返回标准化 RawDeviceSample。
    """

    def __init__(
        self,
        comm_manager: CommunicationManager,
        protocol_cfg: Optional[PreSensProtocolConfig] = None,
        virtual_exchange: Optional[Callable[[bytes], bytes]] = None,
    ) -> None:
        self._comm = comm_manager
        self._proto = protocol_cfg or PreSensProtocolConfig()
        self._virtual_exchange = virtual_exchange
        self._client: Optional[PreSensModbusRTUClient] = None
        self._connected = False
        self._lock = threading.RLock()

        self.firmware_version: str = ""
        self.firmware_date: str = ""
        self.serial_number: str = ""
        self.active_o2_unit: int = UNIT_O2_PPM_MG_L
        self.active_temp_unit: int = UNIT_TEMP_C
        self.salinity_psu: float = 0.0
        self.flash_writes: int = 0
        self.last_diagnostics: Dict[str, Any] = {}

    def connect(self) -> bool:
        with self._lock:
            cfg = self._comm.serial_config
            ok, msg = self._comm.validate_serial_params(cfg)
            if not ok:
                self._connected = False
                self._comm.append_log("ERROR", f"连接 PreSens 探头失败（参数未就绪）: {msg}")
                return False

            try:
                self.disconnect()
                client = PreSensModbusRTUClient(
                    serial_cfg=cfg,
                    protocol_cfg=self._proto,
                    virtual_exchange=self._virtual_exchange,
                )
                client.open()

                # 1. 只读握手：读取固件日期、固件版本、序列号与当前盐度
                regs_date, _, _ = client.read_holding_registers(self._proto.reg_firmware_date, 8)
                regs_fw, _, _ = client.read_holding_registers(self._proto.reg_firmware_version, 8)
                regs_sn, _, _ = client.read_holding_registers(self._proto.reg_serial_number, 8)
                self.firmware_date = decode_presens_ascii(regs_date)
                self.firmware_version = decode_presens_ascii(regs_fw)
                self.serial_number = decode_presens_ascii(regs_sn)

                regs_sal, _, _ = client.read_holding_registers(self._proto.reg_salinity, 2)
                self.salinity_psu = round(max(0.0, decode_cdab_float32(regs_sal)), 3)

                # 2. Read-Before-Write 检查测量模式、氧单位、温度单位与连续采样间隔（保护 10,000 次 Flash）
                self._ensure_probe_ready(client)

                self._client = client
                self._connected = True
                self._comm.append_log(
                    "INFO",
                    f"PreSens OXYBase 连接成功! 端口={cfg.port}, 固件={self.firmware_version}, "
                    f"序列号={self.serial_number}, 盐度={self.salinity_psu} PSU, Flash写入={self.flash_writes}次",
                )
                return True
            except Exception as exc:
                self._connected = False
                self._client = None
                self._comm.append_log("ERROR", f"PreSens Modbus 连接握手失败 ({cfg.port}): {exc}")
                return False

    def _read_before_write_u32(
        self, client: PreSensModbusRTUClient, reg_addr: int, target_val: int, label: str, volatile: bool = False
    ) -> int:
        cur_regs, _, _ = client.read_holding_registers(reg_addr, 2)
        cur_val = decode_cdab_uint32(cur_regs)
        if not self._proto.auto_configure_on_connect:
            return cur_val
        if cur_val == target_val and not volatile:
            return cur_val
        client.write_multiple_registers(reg_addr, encode_cdab_uint32(target_val))
        if not volatile:
            self.flash_writes += 1
            self._comm.append_log("INFO", f"已自动配置探头 {label} (Reg {reg_addr}) = {target_val} (原值 {cur_val})")
        return target_val

    def _ensure_probe_ready(self, client: PreSensModbusRTUClient) -> None:
        # (a) 水体模式 Humid = 0 (Reg 5703)
        self._read_before_write_u32(client, self._proto.reg_measurement_mode, 0, "测量模式Humid")
        # (b) 温度单位 °C = 0x04 (Reg 2409)
        self.active_temp_unit = self._read_before_write_u32(
            client, self._proto.reg_temp_unit, UNIT_TEMP_C, "温度单位℃"
        )
        # (c) 启用内置 NTC 自动温度补偿 = 1 (Reg 5611，易失性不伤 Flash)
        if self._proto.auto_configure_on_connect:
            client.write_multiple_registers(self._proto.reg_auto_temp_comp, encode_cdab_uint32(1))
        # (d) 氧单位 mg/L = 0x80 (Reg 2089)
        self.active_o2_unit = self._read_before_write_u32(
            client, self._proto.reg_oxygen_unit, UNIT_O2_PPM_MG_L, "氧单位mg/L"
        )
        # (e) 激活连续采样间隔 (Reg 3499，出厂为 0 关闭，设为 target_interval_sec)
        self._read_before_write_u32(
            client,
            self._proto.reg_interval_rate,
            max(1, int(self._proto.target_interval_sec)),
            "连续采样周期",
        )

    def disconnect(self) -> None:
        with self._lock:
            self._connected = False
            if self._client is not None:
                self._client.close()
                self._client = None

    def is_connected(self) -> bool:
        return bool(self._connected and self._client is not None and self._client.is_open)

    @staticmethod
    def _convert_raw_temp_to_c(raw_temp: float, unit_code: int) -> float:
        if unit_code == UNIT_TEMP_K:
            return raw_temp - 273.15
        if unit_code == UNIT_TEMP_F:
            return (raw_temp - 32.0) * 5.0 / 9.0
        return raw_temp

    @staticmethod
    def _convert_raw_do_to_mg_l(
        raw_do: float, unit_code: int, water_temp_c: float, pressure_hpa: float, salinity_psu: float
    ) -> Optional[float]:
        if raw_do < 0:
            return None  # 如 PreSens 未校准特征值 -5
        if unit_code == UNIT_O2_PPM_MG_L:
            return raw_do
        if unit_code == UNIT_O2_PPB_UG_L:
            return raw_do / 1000.0
        if unit_code == UNIT_O2_UMOL_L:
            return raw_do * 0.0319988
        if unit_code in (UNIT_O2_AIR_SAT, UNIT_O2_VOL_PCT):
            c_star = calculate_do_saturation_mg_l(water_temp_c, pressure_hpa, salinity_psu)
            if c_star is None:
                return None
            ratio = (raw_do / 100.0) if unit_code == UNIT_O2_AIR_SAT else (raw_do / 20.95)
            return ratio * c_star
        return raw_do

    def read_sample(self) -> RawDeviceSample:
        now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
        with self._lock:
            if not self.is_connected():
                if not self.connect():
                    return RawDeviceSample(
                        timestamp=now_iso,
                        do_mg_l=None,
                        water_temp_c=None,
                        device_temp_c=None,
                        ambient_pressure_hpa=None,
                        salinity_psu=None,
                        device_connected=False,
                        comm_ok=False,
                        device_status="DISCONNECTED",
                        data_source="REAL_DEVICE",
                        error_message="真实探头串口未连接或握手失败",
                    )

            assert self._client is not None
            try:
                regs, _, rx_hex = self._client.read_holding_registers(
                    self._proto.reg_measurement_block, 14
                )
                pressure_hpa = decode_cdab_float32(regs[0:2])
                ref_amp_uv = decode_cdab_float32(regs[2:4])
                sig_amp_uv = decode_cdab_float32(regs[4:6])
                phase_deg = decode_cdab_float32(regs[6:8])
                raw_temp = decode_cdab_float32(regs[8:10])
                raw_o2 = decode_cdab_float32(regs[10:12])
                err_code = decode_cdab_uint32(regs[12:14])
                err_descs = decode_error_bits(err_code)

                water_temp_c = round(self._convert_raw_temp_to_c(raw_temp, self.active_temp_unit), 2)
                pressure_clean = round(pressure_hpa, 2) if (500.0 <= pressure_hpa <= 1500.0) else None
                do_mg_l = self._convert_raw_do_to_mg_l(
                    raw_do=raw_o2,
                    unit_code=self.active_o2_unit,
                    water_temp_c=water_temp_c,
                    pressure_hpa=pressure_clean if pressure_clean is not None else 1013.25,
                    salinity_psu=self.salinity_psu,
                )

                self.last_diagnostics = {
                    "firmware_version": self.firmware_version,
                    "serial_number": self.serial_number,
                    "pressure_hpa": pressure_clean,
                    "ref_amplitude_uv": round(ref_amp_uv, 1),
                    "signal_amplitude_uv": round(sig_amp_uv, 1),
                    "phase_deg": round(phase_deg, 3),
                    "error_code": f"0x{err_code:X}",
                    "error_descriptions": err_descs,
                    "rx_hex": rx_hex,
                }

                return RawDeviceSample(
                    timestamp=now_iso,
                    do_mg_l=round(do_mg_l, 4) if (do_mg_l is not None and err_code == 0) else None,
                    water_temp_c=water_temp_c,
                    # OXYBase WR-RS485M 无独立电子仓设备温度寄存器，严格返回 None（前端显示“不可用”）
                    device_temp_c=None,
                    ambient_pressure_hpa=pressure_clean,
                    salinity_psu=self.salinity_psu,
                    device_connected=True,
                    comm_ok=True,
                    device_status="ONLINE" if err_code == 0 else "PROBE_ERROR",
                    data_source="REAL_DEVICE",
                    error_message="; ".join(err_descs),
                )
            except Exception as exc:
                self._connected = False
                self._comm.append_log("ERROR", f"读取 PreSens 测量块 (4895) 失败: {exc}")
                return RawDeviceSample(
                    timestamp=now_iso,
                    do_mg_l=None,
                    water_temp_c=None,
                    device_temp_c=None,
                    ambient_pressure_hpa=None,
                    salinity_psu=None,
                    device_connected=False,
                    comm_ok=False,
                    device_status="COMM_ERROR",
                    data_source="REAL_DEVICE",
                    error_message=str(exc),
                )


def probe_presens_handshake_readonly(
    serial_cfg: SerialConfig,
    protocol_cfg: Optional[PreSensProtocolConfig] = None,
    virtual_exchange: Optional[Callable[[bytes], bytes]] = None,
) -> Dict[str, Any]:
    """
    只读 Modbus RTU 真机握手测试（用于【设备通信 -> 连接测试】按钮）：
    发送 0x03 读固件版本 (1031)、序列号 (1063) 及测量块 (4895..4908)，绝不写入探头 Flash。
    """
    proto = protocol_cfg or PreSensProtocolConfig()
    client = PreSensModbusRTUClient(serial_cfg, proto, virtual_exchange=virtual_exchange)
    try:
        client.open()
        regs_fw, tx_fw, rx_fw = client.read_holding_registers(proto.reg_firmware_version, 8)
        regs_sn, _, _ = client.read_holding_registers(proto.reg_serial_number, 8)
        regs_iv, _, _ = client.read_holding_registers(proto.reg_interval_rate, 2)
        regs_u, _, _ = client.read_holding_registers(proto.reg_oxygen_unit, 2)
        regs_blk, _, _ = client.read_holding_registers(proto.reg_measurement_block, 14)

        fw = decode_presens_ascii(regs_fw)
        sn = decode_presens_ascii(regs_sn)
        iv = decode_cdab_uint32(regs_iv)
        unit_code = decode_cdab_uint32(regs_u)
        temp_c = round(decode_cdab_float32(regs_blk[8:10]), 2)
        raw_o2 = round(decode_cdab_float32(regs_blk[10:12]), 4)
        phase = round(decode_cdab_float32(regs_blk[6:8]), 2)
        sig_amp = round(decode_cdab_float32(regs_blk[4:6]), 1)
        err_code = decode_cdab_uint32(regs_blk[12:14])

        return {
            "success": True,
            "firmware_version": fw,
            "serial_number": sn,
            "interval_sec": iv,
            "oxygen_unit_hex": f"0x{unit_code:X}",
            "water_temp_c": temp_c,
            "raw_oxygen": raw_o2,
            "phase_deg": phase,
            "signal_amplitude_uv": sig_amp,
            "error_code": err_code,
            "tx_fw_hex": tx_fw,
            "rx_fw_hex": rx_fw,
        }
    finally:
        client.close()
