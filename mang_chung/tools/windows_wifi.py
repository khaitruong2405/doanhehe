##"Hàm	Nhiệm vụ
#get_adapter_guid()	Xác định card Wi-Fi vật lý
#create_profile_xml()	Tạo cấu hình WPA2-AES trong RAM
#get_status()	Đọc SSID và Wi-Fi Profile hiện tại
#prepare_profile()	Tái sử dụng Profile theo SSID, không ghi đè Profile đang kết nối
#connect_profile()	Yêu cầu Windows chuyển mạng
#wait_connected()	Chờ kết nối đúng SSID, Profile và IPv4
##
import argparse
from functools import lru_cache
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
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
WLAN_PROFILE_GROUP_POLICY = 1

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


class PROFILE_LIST_HEADER(ctypes.Structure):
    _fields_ = [("count", wintypes.DWORD), ("index", wintypes.DWORD)]


class PROFILE_INFO(ctypes.Structure):
    _fields_ = [("name", ctypes.c_wchar * 256), ("flags", wintypes.DWORD)]


def managed_profile(name):
    return bool(re.fullmatch(r"ADAS-[0-9a-f]{16}", name))


def profile_metadata(xml):
    """Read identity/security only. Never expose keyMaterial in status or logs."""
    root = ET.fromstring(xml)
    ns = {"w": WLAN_NAMESPACE}
    value = root.findtext("w:SSIDConfig/w:SSID/w:hex", namespaces=ns)
    if value is not None:
        ssid = bytes.fromhex(value)
    else:
        ssid = (root.findtext("w:SSIDConfig/w:SSID/w:name", namespaces=ns) or "").encode("utf-8")
    if not 1 <= len(ssid) <= 32:
        raise ValueError("Invalid saved profile SSID")
    auth = "w:MSM/w:security/w:authEncryption/"
    return {
        "name": root.findtext("w:name", namespaces=ns),
        "ssid_hex": ssid.hex(),
        "security": (
            root.findtext(auth + "w:authentication", namespaces=ns),
            root.findtext(auth + "w:encryption", namespaces=ns),
            root.findtext(auth + "w:useOneX", default="false", namespaces=ns),
            root.findtext("w:connectionType", namespaces=ns),
        ),
    }


def personal_profile(record):
    auth, cipher, onex, connection = record["security"]
    return auth in ("WPA2PSK", "WPA3SAE") and (cipher, onex, connection) == ("AES", "false", "ESS")


def choose_profile(records, ssid_hex, active_name):
    matches = [r for r in records if r["ssid_hex"] == ssid_hex and personal_profile(r)]
    return min(matches, key=lambda r: (
        r["name"] != active_name,
        managed_profile(r["name"]),
        bool(r["flags"] & WLAN_PROFILE_GROUP_POLICY),
        r["name"],
    ), default=None)


def duplicate_profile_plan(records, active_name):
    """Only remove owned ADAS duplicates with an equivalent saved keeper."""
    groups = {}
    for record in records:
        if personal_profile(record):
            groups.setdefault(record["ssid_hex"], []).append(record)
    plan = []
    for ssid_hex, group in groups.items():
        keeper = choose_profile(group, ssid_hex, active_name)
        for record in group:
            if (record["name"] != keeper["name"] and managed_profile(record["name"])
                    and not record["flags"] & WLAN_PROFILE_GROUP_POLICY):
                plan.append({"name": record["name"], "keeper": keeper["name"],
                             "ssid_hex": ssid_hex, "security": record["security"],
                             "keeper_security": keeper["security"]})
    return sorted(plan, key=lambda r: r["name"])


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

def create_profile_xml(ssid, password, profile_name=None):

    validate_wifi(ssid, password)

    profile_name = profile_name or "ADAS-" + hashlib.sha256(ssid.encode("utf-8")).hexdigest()[:16]
    if not 1 <= len(profile_name) <= 255 or "\x00" in profile_name:
        raise ValueError("Invalid Wi-Fi profile name")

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

        self.api.WlanGetProfileList.argtypes = [handle, guid_pointer, pointer, ctypes.POINTER(pointer)]
        self.api.WlanGetProfile.argtypes = [
            handle, guid_pointer, wintypes.LPCWSTR, pointer,
            ctypes.POINTER(pointer), dword_pointer, dword_pointer,
        ]
        self.api.WlanDeleteProfile.argtypes = [handle, guid_pointer, wintypes.LPCWSTR, pointer]

        for name in (
            "WlanOpenHandle",
            "WlanCloseHandle",
            "WlanQueryInterface",
            "WlanSetProfile",
            "WlanConnect",
            "WlanGetProfileList",
            "WlanGetProfile",
            "WlanDeleteProfile"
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
    # REUSE OR INSTALL WIFI PROFILE
    # ======================================

    def list_profiles(self):
        data = ctypes.c_void_p()
        result = self.api.WlanGetProfileList(self.handle, ctypes.byref(self.guid), None, ctypes.byref(data))
        try:
            self.check_result(result, "WlanGetProfileList")
            if not data.value:
                raise RuntimeError("Empty WLAN profile list response")
            header = PROFILE_LIST_HEADER.from_address(data.value)
            if header.count > 4096:
                raise RuntimeError("Invalid WLAN profile count")
            records = (PROFILE_INFO * header.count).from_address(data.value + ctypes.sizeof(PROFILE_LIST_HEADER))
            return [{"name": r.name, "flags": r.flags} for r in records]
        finally:
            if data.value:
                self.api.WlanFreeMemory(data)

    def get_profile(self, name):
        # Flags=0 deliberately avoids requesting plaintext keys.
        data, flags, access = ctypes.c_void_p(), wintypes.DWORD(), wintypes.DWORD()
        result = self.api.WlanGetProfile(self.handle, ctypes.byref(self.guid), name, None,
                                         ctypes.byref(data), ctypes.byref(flags), ctypes.byref(access))
        try:
            self.check_result(result, "WlanGetProfile")
            if not data.value:
                raise RuntimeError("Empty WLAN profile response")
            return ctypes.wstring_at(data.value)
        finally:
            if data.value:
                self.api.WlanFreeMemory(data)

    def profile_records(self):
        records = []
        for entry in self.list_profiles():
            try:
                record = profile_metadata(self.get_profile(entry["name"]))
                if record["name"] == entry["name"]:
                    records.append({**record, "flags": entry["flags"]})
            except (RuntimeError, ValueError, ET.ParseError):
                # Unknown/unreadable profiles are never modified or deleted.
                continue
        return records

    def prepare_profile(self, ssid, password):
        validate_wifi(ssid, password)
        ssid_hex = ssid.encode("utf-8").hex()
        status = self.get_status()
        entries = self.list_profiles()
        records = self.profile_records()
        selected = choose_profile(records, ssid_hex, status.get("profile"))
        if status.get("connected") and status.get("ssid_hex") == ssid_hex:
            if not selected or selected["name"] != status.get("profile"):
                raise RuntimeError("Cannot verify current Wi-Fi profile; profile left unchanged")
            # Keep the live profile and credentials intact, including for rollback.
            return selected["name"]

        flags, overwrite = WLAN_PROFILE_USER, False
        if selected:
            name = selected["name"]
            current = self.get_status()
            if current.get("connected") and current.get("profile") == name:
                if current.get("ssid_hex") != ssid_hex:
                    raise RuntimeError("Wi-Fi changed while preparing the profile")
                return name
            if selected["flags"] & WLAN_PROFILE_GROUP_POLICY:
                return name  # Windows policy owns its credentials.
            # Preserve the user's profile settings (e.g. automatic connection).
            xml = self.get_profile(name)
            metadata = profile_metadata(xml)
            if (metadata["name"] != name or metadata["ssid_hex"] != ssid_hex
                    or metadata["security"] != selected["security"]):
                raise RuntimeError("Saved Wi-Fi profile changed; no update applied")
            tree = ET.fromstring(xml)
            key = tree.find(f"{{{WLAN_NAMESPACE}}}MSM/{{{WLAN_NAMESPACE}}}security/{{{WLAN_NAMESPACE}}}sharedKey")
            if key is None:
                raise RuntimeError("Saved Wi-Fi profile has no PSK settings")
            for field, value in (("keyType", "passPhrase"), ("protected", "false"), ("keyMaterial", password)):
                element = key.find(f"{{{WLAN_NAMESPACE}}}{field}")
                if element is None:
                    element = ET.SubElement(key, f"{{{WLAN_NAMESPACE}}}{field}")
                element.text = value
            xml = ET.tostring(tree, encoding="unicode")
            profile_name, flags, overwrite = name, selected["flags"] & WLAN_PROFILE_USER, True
        else:
            if any(r["ssid_hex"] == ssid_hex for r in records):
                raise RuntimeError("Saved Wi-Fi uses unsupported security; no duplicate profile created")
            profile_name, xml = create_profile_xml(ssid, password)
            if any(e["name"] == profile_name for e in entries):
                raise RuntimeError("Profile name already exists but its identity is not verified")

        reason = wintypes.DWORD()

        result = self.api.WlanSetProfile(
            self.handle,
            ctypes.byref(self.guid),
            flags,
            xml,
            None,
            overwrite,
            None,
            ctypes.byref(reason)
        )

        if result != 0:

            raise RuntimeError(
                f"WlanSetProfile failed: "
                f"error={result}, reason={reason.value}"
            )

        return profile_name

    def cleanup_duplicate_profiles(self, backup_dir):
        """Explicit maintenance only: back up first, never connect or touch the live profile."""
        initial = self.get_status()
        if not initial.get("connected"):
            raise RuntimeError("Connect Wi-Fi before cleanup so the active profile can be protected")
        plan = duplicate_profile_plan(self.profile_records(), initial["profile"])
        directory = Path(backup_dir)
        directory.mkdir(parents=True, exist_ok=False)
        names = sorted({name for item in plan for name in (item["name"], item["keeper"])} | {initial["profile"]})
        backups = []
        for index, name in enumerate(names):
            xml = self.get_profile(name)
            tree = ET.fromstring(xml)
            ns = {"w": WLAN_NAMESPACE}
            key = tree.find("w:MSM/w:security/w:sharedKey", ns)
            if key is not None and key.findtext("w:protected", namespaces=ns) != "true":
                raise RuntimeError("Profile backup was not encrypted; cleanup cancelled")
            payload = xml.encode("utf-8")
            path = directory / f"profile_{index:03d}.xml"
            path.write_bytes(payload)
            checksum = hashlib.sha256(payload).hexdigest()
            if hashlib.sha256(path.read_bytes()).hexdigest() != checksum:
                raise RuntimeError("Profile backup verification failed")
            backups.append({"name": name, "file": path.name, "sha256": checksum})
        report = {"before": initial, "backups": backups, "planned": plan, "deleted": []}
        report_path = directory / "cleanup.json"
        report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        try:
            for item in plan:
                now = self.get_status()
                if any(now.get(k) != initial.get(k) for k in ("connected", "ssid_hex", "profile")):
                    raise RuntimeError("Wi-Fi connection changed; remaining cleanup cancelled")
                if now.get("profile") == item["name"] or not managed_profile(item["name"]):
                    raise RuntimeError("Refusing to delete the active or unmanaged profile")
                for name in (item["name"], item["keeper"]):
                    record = profile_metadata(self.get_profile(name))
                    expected_security = item["security"] if name == item["name"] else item["keeper_security"]
                    if (record["name"] != name or record["ssid_hex"] != item["ssid_hex"]
                            or record["security"] != expected_security):
                        raise RuntimeError("Wi-Fi profile changed; remaining cleanup cancelled")
                result = self.api.WlanDeleteProfile(self.handle, ctypes.byref(self.guid), item["name"], None)
                self.check_result(result, "WlanDeleteProfile")
                report["deleted"].append(item["name"])
            final = self.get_status()
            if any(final.get(k) != initial.get(k) for k in ("connected", "ssid_hex", "profile")):
                raise RuntimeError("Wi-Fi connection changed during cleanup")
            report["after"] = final
            return report
        except Exception as exc:
            report["error"] = str(exc)
            raise
        finally:
            report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")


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
# MAIN - READ-ONLY CHECK OR EXPLICIT BACKED-UP CLEANUP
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

    parser.add_argument("--cleanup-duplicates", action="store_true",
                        help="Back up and remove only duplicate ADAS profiles; preserve the current connection")
    parser.add_argument("--backup-dir", type=Path,
                        help="New private directory for encrypted profile backups")

    args = parser.parse_args()
    if args.cleanup_duplicates and args.backup_dir is None:
        parser.error("--cleanup-duplicates requires --backup-dir")

    try:

        if args.check:

            test_profile()

            print()

        with WindowsWiFi(
            args.interface
        ) as wifi:

            if args.cleanup_duplicates:
                result = wifi.cleanup_duplicate_profiles(args.backup_dir)
                print(json.dumps({"deleted": result["deleted"], "before": result["before"],
                                  "after": result["after"], "backup_dir": str(args.backup_dir)},
                                 indent=4, ensure_ascii=False))
                raise SystemExit(0)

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
