"""Install the operating system's USB access for the EFA Linker."""

import ctypes
from pathlib import Path
from shlex import join
import subprocess
import sys

from efa import BOOT_ID
from efa_i18n import tr
from efa_usb import FirmwareEnumerationError, MANAGER_IDS, UsbAccessError

PKEXEC = Path("/usr/bin/pkexec")
WINUSB_HELPER = Path(__file__).with_name("efa-winusb.exe")


def available():
    if sys.platform == "linux":
        return PKEXEC.is_file()
    return sys.platform == "win32" and WINUSB_HELPER.is_file()


def can_install(error):
    if not available():
        return False
    if isinstance(error, FirmwareEnumerationError):
        return windows_cartridge_present(initialized_only=True)
    return isinstance(error, UsbAccessError) and error.code in (
        (-3,) if sys.platform == "linux" else (-3, -5, -12)
    )


def install_linux():
    rules = []
    triggers = []
    for vid, pid, revision in sorted((BOOT_ID, *MANAGER_IDS)):
        rules.append(
            'SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", '
            f'ATTR{{idVendor}}=="{vid:04x}", ATTR{{idProduct}}=="{pid:04x}", '
            f'ATTR{{bcdDevice}}=="{revision:04x}", TAG+="uaccess"\n'
        )
        triggers.append(join([
            "udevadm", "trigger", "--action=add", "--settle", "--subsystem-match=usb",
            f"--attr-match=idVendor={vid:04x}", f"--attr-match=idProduct={pid:04x}",
            f"--attr-match=bcdDevice={revision:04x}",
        ]))

    script = '''
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
umask 077
cd /etc/udev/rules.d
rule=$(mktemp .efa-linker.XXXXXX)
trap 'rm -f -- "$rule"' EXIT
cat > "$rule"
chmod 0644 "$rule"
mv -fT -- "$rule" 70-efa-linker.rules
udevadm control --reload-rules
''' + "\n".join(triggers)

    result = subprocess.run(
        [str(PKEXEC), "--disable-internal-agent", "/bin/sh", "-eu", "-c", script],
        input="".join(rules), capture_output=True, text=True,
    )
    if result.returncode == 126:
        return False
    if result.returncode:
        raise OSError(result.stderr.strip() or tr("USB setup exited with status {0}.", result.returncode))
    return True


def windows_cartridge_present(*, initialized_only=False):
    if sys.platform != "win32":
        return False
    from ctypes import wintypes as win

    config = ctypes.WinDLL("cfgmgr32")
    size = win.ULONG()
    filter_present_usb = 0x101  # CM_GETIDLIST_FILTER_PRESENT | CM_GETIDLIST_FILTER_ENUMERATOR
    get_size = config.CM_Get_Device_ID_List_SizeW
    get_size.argtypes = (ctypes.POINTER(win.ULONG), win.LPCWSTR, win.ULONG)
    get_list = config.CM_Get_Device_ID_ListW
    get_list.argtypes = (win.LPCWSTR, win.LPWSTR, win.ULONG, win.ULONG)
    for _ in range(2):
        if get_size(ctypes.byref(size), "USB", filter_present_usb):
            return False
        devices = ctypes.create_unicode_buffer(size.value)
        status = get_list("USB", devices, size.value, filter_present_usb)
        if status != 0x1a:  # CR_BUFFER_SMALL if another USB device appeared after the size query.
            break
    if status:
        return False
    identities = MANAGER_IDS if initialized_only else (BOOT_ID, *MANAGER_IDS)
    ids = tuple(f"USB\\VID_{vid:04X}&PID_{pid:04X}\\" for vid, pid, _ in identities)
    return any(device.upper().startswith(ids) for device in devices[:].split("\0"))


def install_windows():
    from ctypes import wintypes as win

    class ShellExecuteInfo(ctypes.Structure):
        _fields_ = [
            ("size", win.DWORD), ("mask", win.ULONG), ("window", win.HWND),
            ("verb", win.LPCWSTR), ("file", win.LPCWSTR), ("parameters", win.LPCWSTR),
            ("directory", win.LPCWSTR), ("show", ctypes.c_int), ("instance", win.HINSTANCE),
            ("id_list", win.LPVOID), ("class_name", win.LPCWSTR), ("class_key", win.HKEY),
            ("hot_key", win.DWORD), ("icon_or_monitor", win.HANDLE), ("process", win.HANDLE),
        ]

    shell = ctypes.WinDLL("shell32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    shell.ShellExecuteExW.argtypes = (ctypes.POINTER(ShellExecuteInfo),)
    shell.ShellExecuteExW.restype = win.BOOL
    kernel.WaitForSingleObject.argtypes = (win.HANDLE, win.DWORD)
    kernel.WaitForSingleObject.restype = win.DWORD
    kernel.GetExitCodeProcess.argtypes = (win.HANDLE, ctypes.POINTER(win.DWORD))
    kernel.GetExitCodeProcess.restype = win.BOOL
    kernel.CloseHandle.argtypes = (win.HANDLE,)
    kernel.CloseHandle.restype = win.BOOL

    launch = ShellExecuteInfo()
    launch.size = ctypes.sizeof(launch)
    launch.mask = 0x140  # SEE_MASK_NOCLOSEPROCESS | SEE_MASK_NOASYNC
    launch.verb = "runas"
    launch.file = str(WINUSB_HELPER)
    launch.directory = str(WINUSB_HELPER.parent)
    if not shell.ShellExecuteExW(ctypes.byref(launch)):
        error = ctypes.get_last_error()
        if error == 1223:  # ERROR_CANCELLED
            return False
        raise ctypes.WinError(error)

    try:
        result = win.DWORD()
        if kernel.WaitForSingleObject(launch.process, 0xffffffff) or not kernel.GetExitCodeProcess(
                launch.process, ctypes.byref(result)):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.CloseHandle(launch.process)
    status = ctypes.c_int32(result.value).value
    if status == -14:  # WDI_ERROR_USER_CANCEL
        return False
    if status:
        raise OSError(tr("WinUSB setup exited with status {0}.", status))
    return True


def install():
    if sys.platform == "linux":
        return install_linux()
    return install_windows()
