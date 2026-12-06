"""libusb transport for the EFA-Linker Simple on Linux and Windows."""

from contextlib import contextmanager
import ctypes as c
from ctypes.util import find_library
from dataclasses import dataclass
from pathlib import Path
import sys
import time

from efa import BOOT_ID, BUNDLED_FIRMWARE, BUNDLED_ID, CPUCS, SIMPLE_ID, SimpleCart, firmware_chunks
from efa_i18n import tr


# The revision distinguishes this RAM image from the stock Windows firmware
# and the experimental Linux CLI images that use the same VID/PID.
LEGACY_MANAGER_ID = (*SIMPLE_ID[:2], 0x0101)
MANAGER_IDS = (BUNDLED_ID, LEGACY_MANAGER_ID)
SUPPORTED_IDS = (BOOT_ID, *MANAGER_IDS, SIMPLE_ID)


class UsbError(OSError):
    def __init__(self, code, operation, detail):
        self.code = code
        super().__init__(f"{operation}. {detail}")


class UsbAccessError(UsbError):
    """Opening the device or claiming its interface failed."""


class FirmwareEnumerationError(ValueError):
    """The USB device could not be found after loading the firmware."""


@dataclass(frozen=True)
class Device:
    bus: int
    ports: tuple[int, ...]
    identity: tuple[int, int, int]

    @property
    def location(self):
        return self.bus, self.ports

    @property
    def port_name(self):
        return f"{self.bus}-" + ".".join(map(str, self.ports))


class Descriptor(c.Structure):
    _fields_ = [
        ("length", c.c_uint8), ("kind", c.c_uint8), ("usb", c.c_uint16),
        ("device_class", c.c_uint8), ("subclass", c.c_uint8),
        ("protocol", c.c_uint8), ("packet_size", c.c_uint8),
        ("vendor", c.c_uint16), ("product", c.c_uint16), ("revision", c.c_uint16),
        ("manufacturer", c.c_uint8), ("name", c.c_uint8),
        ("serial", c.c_uint8), ("config_count", c.c_uint8),
    ]


def load_libusb():
    windows = sys.platform == "win32"
    filename = "libusb-1.0.dll" if windows else "libusb-1.0.so.0"
    bundled = Path(__file__).with_name(filename)
    if getattr(sys, "frozen", False):
        names = (str(bundled),)
    else:
        names = (str(bundled), filename) if windows else (find_library("usb-1.0"), filename)
    load = c.WinDLL if windows else c.CDLL
    for name in filter(None, names):
        try:
            return load(name)
        except OSError:
            pass
    if getattr(sys, "frozen", False):
        detail = tr("Download a fresh copy of the application.")
    else:
        detail = (tr("Place libusb-1.0.dll next to efa_manager.py.")
                  if windows else tr("Install libusb 1.0 using your package manager."))
    raise UsbError(-12, tr("libusb 1.0 is unavailable"), detail)


class Usb:
    def __init__(self):
        self.library = load_libusb()
        handle, u8, u16 = c.c_void_p, c.c_uint8, c.c_uint16
        pointer = c.POINTER
        signatures = {
            "init": (c.c_int, [pointer(handle)]),
            "exit": (None, [handle]),
            "get_device_list": (c.c_ssize_t, [handle, pointer(pointer(handle))]),
            "free_device_list": (None, [pointer(handle), c.c_int]),
            "get_device_descriptor": (c.c_int, [handle, pointer(Descriptor)]),
            "get_bus_number": (u8, [handle]),
            "get_port_numbers": (c.c_int, [handle, pointer(u8), c.c_int]),
            "open": (c.c_int, [handle, pointer(handle)]),
            "close": (None, [handle]),
            "claim_interface": (c.c_int, [handle, c.c_int]),
            "release_interface": (c.c_int, [handle, c.c_int]),
            "control_transfer": (c.c_int, [handle, u8, u8, u16, u16, pointer(u8), u16, c.c_uint]),
            "bulk_transfer": (c.c_int, [handle, u8, pointer(u8), c.c_int, pointer(c.c_int), c.c_uint]),
            "error_name": (c.c_char_p, [c.c_int]),
        }
        for name, (result, arguments) in signatures.items():
            function = getattr(self.library, f"libusb_{name}")
            function.restype = result
            function.argtypes = arguments
            setattr(self, name, function)

    def check(self, result, operation, error_type=UsbError):
        if result >= 0:
            return result
        detail = self.error_name(result).decode("ascii")
        if sys.platform == "win32" and result in (-3, -5, -12):
            detail += tr(". Check the WinUSB driver for both EFA device IDs")
        elif sys.platform == "linux" and result == -3:
            detail += tr(". Check the udev rule and reconnect the cartridge")
        raise error_type(result, operation, detail)

    @contextmanager
    def context(self):
        context = c.c_void_p()
        self.check(self.init(c.byref(context)), tr("Could not initialize libusb"))
        try:
            yield context
        finally:
            self.exit(context)

    @contextmanager
    def device_list(self, context):
        devices = c.POINTER(c.c_void_p)()
        count = self.check(self.get_device_list(context, c.byref(devices)), tr("Could not list USB devices"))
        try:
            yield (devices[i] for i in range(count))
        finally:
            self.free_device_list(devices, 1)

    def identify(self, raw):
        descriptor = Descriptor()
        if self.get_device_descriptor(raw, c.byref(descriptor)) != 0:
            return None
        identity = descriptor.vendor, descriptor.product, descriptor.revision
        if identity not in SUPPORTED_IDS:
            return None
        ports = (c.c_uint8 * 8)()
        size = self.get_port_numbers(raw, ports, len(ports))
        if size <= 0:
            return None
        return Device(self.get_bus_number(raw), tuple(ports[:size]), identity)

    def scan(self, context):
        with self.device_list(context) as raw_devices:
            return [device for raw in raw_devices if (device := self.identify(raw))]

    @contextmanager
    def connect(self, context, device):
        handle = c.c_void_p()
        with self.device_list(context) as raw_devices:
            for raw in raw_devices:
                if self.identify(raw) == device:
                    self.check(self.open(raw, c.byref(handle)), tr("Could not open USB on port {0}", device.port_name),
                               UsbAccessError)
                    break
            else:
                raise UsbError(-4, tr("Cartridge disconnected"), tr("Reconnect the EFA and refresh the list"))
        transport = UsbTransport(self, handle)
        try:
            yield transport
        finally:
            if transport.claimed:
                self.release_interface(handle, 0)
            self.close(handle)


class UsbTransport:
    def __init__(self, usb, handle):
        self.usb = usb
        self.handle = handle
        self.claimed = False

    def claim(self):
        self.usb.check(self.usb.claim_interface(self.handle, 0), tr("Could not claim the USB interface"),
                       UsbAccessError)
        self.claimed = True

    def control(self, direction, address, data):
        buffer = (c.c_uint8 * len(data)).from_buffer_copy(data)
        count = self.usb.check(
            self.usb.control_transfer(self.handle, direction, 0xa0, address, 0, buffer, len(data), 1000),
            tr("Could not access RAM at 0x{0:04x}", address),
        )
        if count != len(data):
            raise ValueError(tr("Incomplete RAM transfer at 0x{0:04x}.", address))
        return bytes(buffer)

    def bulk(self, endpoint, data):
        buffer = (c.c_uint8 * len(data)).from_buffer_copy(data)
        count = c.c_int()
        self.usb.check(
            self.usb.bulk_transfer(self.handle, endpoint, buffer, len(data), c.byref(count), 3000),
            tr("Transfer failed on endpoint 0x{0:02x}", endpoint),
        )
        if endpoint < 0x80 and count.value != len(data):
            raise ValueError(tr("Incomplete USB transfer on endpoint 0x{0:02x}.", endpoint))
        return bytes(buffer[:count.value])


def manager_firmware(firmware):
    chunks = firmware_chunks(firmware.read_bytes(), fix_bulk_in=True)
    # bcdDevice in the USB device descriptor embedded in efasinit.sys.
    address = 0x0c68
    for start, data in chunks:
        index = address - start
        if 0 <= index <= len(data) - 2 and data[index:index + 2] == b"\x00\x00":
            data[index:index + 2] = LEGACY_MANAGER_ID[2].to_bytes(2, "little")
            return chunks
    raise ValueError(tr("Unexpected EFA Simple firmware descriptor."))


def discover():
    usb = Usb()
    with usb.context() as context:
        return sorted(usb.scan(context), key=lambda device: device.location)


def initialize(device, firmware=None):
    if device.identity != BOOT_ID:
        raise ValueError(tr("Reconnect the cartridge to load the application's firmware."))
    if firmware is None:
        chunks = firmware_chunks(BUNDLED_FIRMWARE.read_bytes())
        expected_id = BUNDLED_ID
    else:
        chunks = manager_firmware(firmware)
        expected_id = LEGACY_MANAGER_ID
    usb = Usb()
    with usb.context() as context:
        with usb.connect(context, device) as transport:
            transport.control(0x40, CPUCS, b"\x01")
            try:
                for address, data in chunks:
                    transport.control(0x40, address, data)
                    if transport.control(0xc0, address, bytes(len(data))) != data:
                        raise ValueError(tr("RAM readback mismatch at 0x{0:04x}.", address))
            except (OSError, ValueError) as error:
                raise ValueError(tr("{0} Reconnect the cartridge before trying again.", error)) from error
            try:
                transport.control(0x40, CPUCS, b"\x00")
            except UsbError as error:
                if error.code not in (-1, -4):
                    raise
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            for current in usb.scan(context):
                if current.location == device.location and current.identity == expected_id:
                    return current
            time.sleep(0.2)
    raise FirmwareEnumerationError(tr("The EFA did not reappear with the application's firmware. Check the USB driver."))


@dataclass(frozen=True)
class Cartridge:
    device: Device

    @property
    def label(self):
        return f"EFA-Linker Simple 512 · USB {self.device.port_name}"

    @property
    def has_sram(self):
        return True

    @contextmanager
    def open(self):
        if self.device.identity not in MANAGER_IDS:
            raise ValueError(tr("Load the application's firmware onto the EFA."))
        usb = Usb()
        with usb.context() as context, usb.connect(context, self.device) as transport:
            with SimpleCart(transport=transport, bundled=self.device.identity == BUNDLED_ID).activity() as cart:
                yield cart
