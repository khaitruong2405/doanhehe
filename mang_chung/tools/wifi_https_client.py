#Module này chịu trách nhiệm xác thực chứng chỉ TLS, gửi Bearer Token, đọc trạng thái Wi-Fi, gửi cấu hình mạng mới và xác nhận lưu vào NVS.
#discover_devices.py (Tìm địa chỉ IP động của thiết bị) --> discover_devices.py (Xác thực TLS và Bearer Token) --> Camera (adas-cameraTLS :443) = CYD (adas-cydTLS :443)
#GET status → POST config → Discovery IP mới → POST confirm → NVS
import argparse
import http.client
import ipaddress
import json
import re
import socket
import ssl

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

SECURITY_DIR = ROOT / "config" / "private"

TIMEOUT = 5

MAX_RESPONSE_SIZE = 16384


DEVICES = {
    "camera": {
        "tls_name": "adas-camera",
        "device": "esp32s3-cam"
    },
    "cyd": {
        "tls_name": "adas-cyd",
        "device": "esp32-cyd"
    }
}


# ==========================================
# HTTPS CONNECTION WITH DHCP IP
# ==========================================

class DeviceHTTPSConnection(
    http.client.HTTPSConnection
):

    def __init__(
        self,
        ip,
        hostname,
        context
    ):

        super().__init__(
            host=hostname,
            port=443,
            timeout=TIMEOUT,
            context=context
        )

        self.device_ip = ip

    def connect(self):

        raw_socket = socket.create_connection(
            (self.device_ip, self.port),
            timeout=self.timeout
        )

        try:

            self.sock = self._context.wrap_socket(
                raw_socket,
                server_hostname=self.host
            )

        except Exception:

            raw_socket.close()

            raise


# ==========================================
# LOAD DEVICE SECURITY
# ==========================================

def load_security(device):

    if device not in DEVICES:

        raise ValueError("Unknown device")

    directory = SECURITY_DIR / device

    ca_file = directory / "ca_cert.pem"

    token_file = directory / "wifi_token.txt"

    if not ca_file.is_file():

        raise FileNotFoundError(
            f"CA certificate not found: {device}"
        )

    if not token_file.is_file():

        raise FileNotFoundError(
            f"Authentication token not found: {device}"
        )

    token = token_file.read_text(
        encoding="ascii"
    ).strip()

    if not re.fullmatch(
        r"[0-9a-f]{64}",
        token
    ):

        raise ValueError(
            f"Invalid authentication token: {device}"
        )

    context = ssl.SSLContext(
        ssl.PROTOCOL_TLS_CLIENT
    )

    context.minimum_version = (
        ssl.TLSVersion.TLSv1_2
    )

    context.verify_mode = ssl.CERT_REQUIRED

    context.check_hostname = True

    context.load_verify_locations(
        cafile=str(ca_file)
    )

    return context, token


# ==========================================
# VALIDATE WIFI CREDENTIALS
# ==========================================

def validate_wifi(ssid, password):

    if not isinstance(ssid, str):

        raise ValueError("SSID must be a string")

    if "\x00" in ssid:

        raise ValueError("Invalid SSID")

    if not 1 <= len(ssid.encode("utf-8")) <= 32:

        raise ValueError("Invalid SSID length")

    if not isinstance(password, str):

        raise ValueError("Invalid password")

    if not 8 <= len(password) <= 63:

        raise ValueError("Invalid password length")

    if any(
        ord(char) < 32 or ord(char) > 126
        for char in password
    ):

        raise ValueError(
            "Password must contain printable ASCII"
        )


# ==========================================
# WIFI HTTPS CLIENT
# ==========================================

class WiFiHTTPSClient:

    def __init__(self, device, ip):

        self.ip = str(
            ipaddress.IPv4Address(ip)
        )

        self.device = device

        self.context, self.token = (
            load_security(device)
        )

        self.hostname = (
            DEVICES[device]["tls_name"]
        )


    def request(
        self,
        method,
        path,
        payload=None,
        expected_status=200
    ):

        connection = DeviceHTTPSConnection(
            self.ip,
            self.hostname,
            self.context
        )

        headers = {
            "Authorization": (
                f"Bearer {self.token}"
            ),
            "Accept": "application/json",
            "Connection": "close"
        }

        body = None

        if payload is not None:

            body = json.dumps(
                payload,
                ensure_ascii=True
            ).encode("utf-8")

            headers["Content-Type"] = (
                "application/json"
            )

        elif method == "POST":

            body = b""

        try:

            if path == "/api/camera/profile":
                connection.timeout = 35
            connection.request(
                method,
                path,
                body=body,
                headers=headers
            )

            response = connection.getresponse()

            data = response.read(
                MAX_RESPONSE_SIZE + 1
            )

            if response.status != expected_status:

                raise RuntimeError(
                    f"{self.device}: "
                    f"HTTP {response.status}"
                )

            if len(data) > MAX_RESPONSE_SIZE:

                raise RuntimeError(
                    "Response exceeds size limit"
                )

            result = json.loads(data)

            if not isinstance(result, dict):

                raise RuntimeError(
                    "Invalid JSON response"
                )

            return result

        finally:

            connection.close()


    # ======================================
    # GET DEVICE STATUS
    # ======================================

    def get_status(self):

        result = self.request(
            "GET",
            "/api/wifi/status"
        )

        expected_device = (
            DEVICES[self.device]["device"]
        )

        if result.get("device") != expected_device:

            raise RuntimeError(
                "Device identity mismatch"
            )

        return result


    # ======================================
    # REQUEST WIFI CHANGE
    # ======================================

    def configure_wifi(self, ssid, password):

        validate_wifi(ssid, password)

        self.get_status()

        return self.request(
            "POST",
            "/api/wifi/config",
            payload={
                "ssid": ssid,
                "password": password
            },
            expected_status=202
        )


    # ======================================
    # CONFIRM WIFI CONFIGURATION
    # ======================================

    def confirm_wifi(self, expected_ssid):

        status = self.get_status()

        if status.get("trial_state") != "WAIT_CONFIRM":

            raise RuntimeError(
                "Device is not ready to confirm"
            )

        if status.get("ssid") != expected_ssid:

            raise RuntimeError(
                "Connected SSID does not match"
            )

        return self.request(
            "POST",
            "/api/wifi/confirm"
        )


# ==========================================
# OFFLINE SECURITY CHECK
# ==========================================

def check_security():

    for device in DEVICES:

        context, token = load_security(device)

        print(f"{device.upper()}:")

        print("  CA certificate: OK")

        print("  Token format: OK")

        print("  TLS verification: ENABLED")

        print("  Hostname verification: ENABLED")

        print()

    print("Offline security check completed.")


# ==========================================
# MAIN
# ==========================================

if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--check",
        action="store_true"
    )

    parser.add_argument(
        "--device",
        choices=["camera", "cyd"]
    )

    parser.add_argument(
        "--ip"
    )

    args = parser.parse_args()

    try:

        if args.check:

            check_security()

        elif args.device and args.ip:

            client = WiFiHTTPSClient(
                args.device,
                args.ip
            )

            result = client.get_status()

            print(
                json.dumps(
                    result,
                    indent=4,
                    ensure_ascii=False
                )
            )

        else:

            parser.print_help()

    except (
        OSError,
        ValueError,
        RuntimeError,
        http.client.HTTPException
    ) as error:

        print(f"HTTPS Client error: {error}")

        raise SystemExit(1)
