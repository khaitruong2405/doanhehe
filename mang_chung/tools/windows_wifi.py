##"Hàm	Nhiệm vụ
#get_adapter_guid()	Xác định card Wi-Fi vật lý
#create_profile_xml()	Tạo cấu hình WPA2-AES trong RAM
#get_status()	Đọc SSID và Wi-Fi Profile hiện tại
#prepare_profile()	Thêm Profile mới vào Windows
#connect_profile()	Yêu cầu Windows chuyển mạng
#wait_connected()	Chờ kết nối đúng SSID, Profile và IPv4
##
import argparse
from functools import lru_cache
import ctypes
import json
import os
import subprocess
import time
import uuid
import xml.etree.ElementTree as ET

from ctypes import wintypes

try:
    from .discover_devices import get_wifi_network
    from .wifi_https_client import validate_wifi
except ImportError:
    from discover_devices import get_wifi_network
    from wifi_https_client import validate_wifi


# ==========================================
# WINDOWS WLAN CONSTANTS
# ==========================================

WLAN_PROFILE_USER = 2

WLAN_CONNECTION_MODE_PROFILE = 0

WLAN_INTF_OPCODE_INTERFACE_STATE = 6

WLAN_INTF_OPCODE_CURRENT_CONNECTION = 7

WLAN_INTERFACE_STATE_CONNECTED = 1

DOT11_BSS_TYPE_INFRASTRUCTURE = 1

WLAN_NAMESPACE = (
    "http://www.microsoft.com/networking/WLAN/profile/v1"
)


# ==========================================
# WINDOWS DATA STRUCTURES
# ==========================================

class GUID(ctypes.Structure):

    _fields_ = [
        ("data", ctypes.c_ubyte * 16)
    ]


class DOT11_SSID(ctypes.Structure):

    _fields_ = [
        ("length", wintypes.ULONG),
        ("value", ctypes.c_ubyte * 32)
    ]


class CONNECTION_ATTRIBUTES(ctypes.Structure):

    _fields_ = [
        ("state", ctypes.c_int),
        ("mode", ctypes.c_int),
        ("profile", ctypes.c_wchar * 256),
        ("ssid", DOT11_SSID)
    ]


class CONNECTION_PARAMETERS(ctypes.Structure):

    _fields_ = [
        ("mode", ctypes.c_int),
        ("profile", wintypes.LPCWSTR),
        ("ssid", ctypes.c_void_p),
        ("bssid_list", ctypes.c_void_p),
        ("bss_type", ctypes.c_int),
        ("flags", wintypes.DWORD)
    ]


# ==========================================
# GET WINDOWS ADAPTER GUID
# ==========================================

@lru_cache(maxsize=4)
def get_adapter_guid(interface="Wi-Fi"):

    environment = os.environ.copy()

    environment["ADAS_WIFI_INTERFACE"] = interface

    command = r"""
    $ErrorActionPreference = 'Stop'

    $adapter = Get-NetAdapter -Name $env:ADAS_WIFI_INTERFACE

    [Console]::WriteLine($adapter.InterfaceGuid)
    """

    result = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            command
        ],
        capture_output=True,
        text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        env=environment,
        timeout=15,
        check=True
    )

    adapter_uuid = uuid.UUID(
        result.stdout.strip()
    )

    return GUID.from_buffer_copy(
        adapter_uuid.bytes_le
    )


# ==========================================
# CREATE WIFI PROFILE IN MEMORY
# ==========================================

def create_profile_xml(ssid, password):

    validate_wifi(ssid, password)

    profile_name = (
        "ADAS-" + uuid.uuid4().hex[:16]
    )

    ET.register_namespace("", WLAN_NAMESPACE)

    def tag(name):

        return f"{{{WLAN_NAMESPACE}}}{name}"

    def add(parent, name, value=None):

        element = ET.SubElement(
            parent,
            tag(name)
        )

        if value is not None:

            element.text = value

        return element

    root = ET.Element(tag("WLANProfile"))

    add(root, "name", profile_name)

    ssid_config = add(root, "SSIDConfig")

    ssid_element = add(ssid_config, "SSID")

    add(
        ssid_element,
        "hex",
        ssid.encode("utf-8").hex().upper()
    )

    add(root, "connectionType", "ESS")

    add(root, "connectionMode", "manual")

    msm = add(root, "MSM")

    security = add(msm, "security")

    auth = add(security, "authEncryption")

    add(auth, "authentication", "WPA2PSK")

    add(auth, "encryption", "AES")

    add(auth, "useOneX", "false")

    shared_key = add(security, "sharedKey")

    add(shared_key, "keyType", "passPhrase")

    add(shared_key, "protected", "false")

    add(shared_key, "keyMaterial", password)

    xml = ET.tostring(
        root,
        encoding="unicode"
    )

    return profile_name, xml


# ==========================================
# WINDOWS WIFI MANAGER
# ==========================================

class WindowsWiFi:

    def __init__(self, interface="Wi-Fi"):

        if os.name != "nt":

            raise RuntimeError(
                "Windows is required"
            )

        self.interface = interface

        self.guid = get_adapter_guid(interface)

        self.api = ctypes.WinDLL("wlanapi.dll")

        self.handle = wintypes.HANDLE()

        self.configure_api()

        version = wintypes.DWORD()

        result = self.api.WlanOpenHandle(
            2,
            None,
            ctypes.byref(version),
            ctypes.byref(self.handle)
        )

        self.check_result(
            result,
            "WlanOpenHandle"
        )


    # ======================================
    # CONFIGURE NATIVE API
    # ======================================

    def configure_api(self):

        pointer = ctypes.c_void_p

        dword = wintypes.DWORD

        handle = wintypes.HANDLE

        guid_pointer = ctypes.POINTER(GUID)

        dword_pointer = ctypes.POINTER(dword)

        self.api.WlanOpenHandle.argtypes = [
            dword,
            pointer,
            dword_pointer,
            ctypes.POINTER(handle)
        ]

        self.api.WlanCloseHandle.argtypes = [
            handle,
            pointer
        ]

        self.api.WlanQueryInterface.argtypes = [
            handle,
            guid_pointer,
            ctypes.c_int,
            pointer,
            dword_pointer,
            ctypes.POINTER(pointer),
            ctypes.POINTER(ctypes.c_int)
        ]

        self.api.WlanFreeMemory.argtypes = [
            pointer
        ]

        self.api.WlanFreeMemory.restype = None

        self.api.WlanSetProfile.argtypes = [
            handle,
            guid_pointer,
            dword,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.BOOL,
            pointer,
            dword_pointer
        ]

        self.api.WlanConnect.argtypes = [
            handle,
            guid_pointer,
            ctypes.POINTER(CONNECTION_PARAMETERS),
            pointer
        ]

        for name in (
            "WlanOpenHandle",
            "WlanCloseHandle",
            "WlanQueryInterface",
            "WlanSetProfile",
            "WlanConnect"
        ):

            getattr(self.api, name).restype = dword


    @staticmethod
    def check_result(result, operation):

        if result != 0:

            raise RuntimeError(
                f"{operation} failed: Windows error {result}"
            )


    # ======================================
    # RELEASE WLAN HANDLE
    # ======================================

    def close(self):

        if self.handle:

            self.api.WlanCloseHandle(
                self.handle,
                None
            )

            self.handle = wintypes.HANDLE()


    def __enter__(self):

        return self


    def __exit__(self, *args):

        self.close()


    # ======================================
    # READ INTERFACE DATA
    # ======================================

    def query(self, opcode, data_type):

        size = wintypes.DWORD()

        data = ctypes.c_void_p()

        opcode_type = ctypes.c_int()

        result = self.api.WlanQueryInterface(
            self.handle,
            ctypes.byref(self.guid),
            opcode,
            None,
            ctypes.byref(size),
            ctypes.byref(data),
            ctypes.byref(opcode_type)
        )

        self.check_result(
            result,
            "WlanQueryInterface"
        )

        try:

            if size.value < ctypes.sizeof(data_type):

                raise RuntimeError(
                    "Invalid WLAN response size"
                )

            raw = ctypes.string_at(
                data,
                ctypes.sizeof(data_type)
            )

            return data_type.from_buffer_copy(raw)

        finally:

            if data:

                self.api.WlanFreeMemory(data)


    # ======================================
    # GET CURRENT WIFI CONNECTION
    # ======================================

    def get_status(self):

        state = self.query(
            WLAN_INTF_OPCODE_INTERFACE_STATE,
            ctypes.c_int
        ).value

        if state != WLAN_INTERFACE_STATE_CONNECTED:

            return {
                "interface": self.interface,
                "connected": False
            }

        try:
            connection = self.query(
                WLAN_INTF_OPCODE_CURRENT_CONNECTION,
                CONNECTION_ATTRIBUTES
            )
        except RuntimeError as exc:
            if str(exc) != "WlanQueryInterface failed: Windows error 5023":
                raise

            return {
                "interface": self.interface,
                "connected": False
            }

        length = connection.ssid.length

        if not 1 <= length <= 32:

            raise RuntimeError(
                "Invalid SSID returned by Windows"
            )

        ssid_bytes = bytes(
            connection.ssid.value[:length]
        )

        return {
            "interface": self.interface,
            "connected": True,
            "ssid": ssid_bytes.decode(
                "utf-8",
                errors="replace"
            ),
            "ssid_hex": ssid_bytes.hex(),
            "profile": connection.profile
        }


    # ======================================
    # INSTALL NEW WIFI PROFILE
    # ======================================

    def prepare_profile(self, ssid, password):

        profile_name, xml = create_profile_xml(
            ssid,
            password
        )

        reason = wintypes.DWORD()

        result = self.api.WlanSetProfile(
            self.handle,
            ctypes.byref(self.guid),
            WLAN_PROFILE_USER,
            xml,
            None,
            False,
            None,
            ctypes.byref(reason)
        )

        if result != 0:

            raise RuntimeError(
                f"WlanSetProfile failed: "
                f"error={result}, reason={reason.value}"
            )

        return profile_name


    # ======================================
    # REQUEST WIFI CONNECTION
    # ======================================

    def connect_profile(self, profile_name):

        parameters = CONNECTION_PARAMETERS()

        parameters.mode = (
            WLAN_CONNECTION_MODE_PROFILE
        )

        parameters.profile = profile_name

        parameters.bss_type = (
            DOT11_BSS_TYPE_INFRASTRUCTURE
        )

        result = self.api.WlanConnect(
            self.handle,
            ctypes.byref(self.guid),
            ctypes.byref(parameters),
            None
        )

        self.check_result(
            result,
            "WlanConnect"
        )


    # ======================================
    # WAIT FOR CONNECTION AND DHCP
    # ======================================

    def wait_connected(
        self,
        expected_ssid,
        expected_profile,
        timeout=30
    ):

        deadline = time.monotonic() + timeout

        expected_hex = (
            expected_ssid.encode("utf-8").hex()
        )

        while time.monotonic() < deadline:

            status = self.get_status()

            if (
                status.get("connected")
                and status.get("ssid_hex") == expected_hex
                and status.get("profile") == expected_profile
            ):

                try:

                    network = get_wifi_network(
                        self.interface
                    )

                    if not network["ip"].startswith(
                        "169.254."
                    ):

                        return {
                            **status,
                            **network
                        }

                except (
                    OSError,
                    RuntimeError,
                    ValueError,
                    subprocess.SubprocessError
                ):

                    pass

            time.sleep(1)

        raise TimeoutError(
            "Wi-Fi connection or DHCP timed out"
        )


# ==========================================
# OFFLINE PROFILE TEST
# ==========================================

def test_profile():

    profile, xml = create_profile_xml(
        "ADAS_TEST",
        "TestPassword123"
    )

    root = ET.fromstring(xml)

    namespace = {"w": WLAN_NAMESPACE}

    ssid_hex = root.findtext(
        "w:SSIDConfig/w:SSID/w:hex",
        namespaces=namespace
    )

    assert bytes.fromhex(ssid_hex) == b"ADAS_TEST"

    assert root.findtext(
        "w:connectionMode",
        namespaces=namespace
    ) == "manual"

    print("Wi-Fi profile XML: OK")

    print("SSID encoding: OK")

    print("Manual connection mode: OK")

    print("No profile installed.")


# ==========================================
# MAIN - READ ONLY TEST
# ==========================================

if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--check",
        action="store_true"
    )

    parser.add_argument(
        "--interface",
        default="Wi-Fi"
    )

    args = parser.parse_args()

    try:

        if args.check:

            test_profile()

            print()

        with WindowsWiFi(
            args.interface
        ) as wifi:

            print("Windows WLAN API: OK")

            status = wifi.get_status()

            if status.get("connected"):

                status.update(
                    get_wifi_network(
                        args.interface
                    )
                )

            print(
                json.dumps(
                    status,
                    indent=4,
                    ensure_ascii=False
                )
            )

    except (
        OSError,
        RuntimeError,
        ValueError,
        subprocess.SubprocessError
    ) as error:

        print(f"Windows Wi-Fi error: {error}")

        raise SystemExit(1)
