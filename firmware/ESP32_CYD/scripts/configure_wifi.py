
"""
Generate private network configuration
for ESP32-CYD Gateway.

Input:
    config/wifi.bootstrap.json
    config/gateway.local.json

Output:
    gateway_network_config.h
"""

import argparse
import json
import re

from pathlib import Path


ROOT = Path(__file__).resolve().parents[3] / "mang_chung"

CONFIG_DIR = ROOT / "config"

WIFI_FILE = CONFIG_DIR / "wifi.bootstrap.json"

GATEWAY_FILE = CONFIG_DIR / "gateway.local.json"


# ==========================================
# READ JSON CONFIGURATION
# ==========================================

def read_json(path):

    if not path.is_file():

        raise FileNotFoundError(
            f"Configuration file not found: {path}"
        )

    data = json.loads(
        path.read_text(encoding="utf-8-sig")
    )

    if not isinstance(data, dict):

        raise ValueError(
            f"Invalid configuration format: {path.name}"
        )

    return data


# ==========================================
# VALIDATE WIFI CONFIGURATION
# ==========================================

def validate_wifi(ssid, password):

    if not isinstance(ssid, str):

        raise ValueError("SSID must be a string")

    if "\x00" in ssid:

        raise ValueError("SSID contains a null byte")

    ssid_length = len(ssid.encode("utf-8"))

    if not 1 <= ssid_length <= 32:

        raise ValueError(
            "SSID must contain 1 to 32 UTF-8 bytes"
        )

    if not isinstance(password, str):

        raise ValueError(
            "Password must be a string"
        )

    if not 8 <= len(password) <= 63:

        raise ValueError(
            "Password must contain 8 to 63 characters"
        )

    if any(
        ord(char) < 32 or ord(char) > 126
        for char in password
    ):

        raise ValueError(
            "Password must contain printable ASCII characters"
        )


# ==========================================
# VALIDATE GATEWAY TOKEN
# ==========================================

def validate_token(token):

    if not isinstance(token, str):

        raise ValueError(
            "Gateway token must be a string"
        )

    if not re.fullmatch(r"[0-9a-fA-F]{64}", token):

        raise ValueError(
            "Gateway token must contain 64 hexadecimal characters"
        )

    if token == "0123456789abcdef" * 4:

        raise ValueError(
            "Insecure default gateway token. Replace it before use."
        )


# ==========================================
# CONVERT UTF-8 STRING TO C STRING
# ==========================================

def c_string(value):

    encoded = value.encode("utf-8")

    escaped = "".join(
        f"\\{byte:03o}"
        for byte in encoded
    )

    return '"' + escaped + '"'


# ==========================================
# GENERATE NETWORK HEADER
# ==========================================

def generate(destination):

    wifi_settings = read_json(WIFI_FILE)

    gateway_settings = read_json(GATEWAY_FILE)

    ssid = wifi_settings.get("hotspot_ssid")

    password = wifi_settings.get("hotspot_password")

    token = gateway_settings.get("token")


    # Validate configuration

    validate_wifi(ssid, password)

    validate_token(token)


    # Generate C header content

    contents = (
        "// Private generated file. Do not commit.\n"
        "#pragma once\n\n"

        "#define GATEWAY_WIFI_SSID "
        + c_string(ssid)
        + "\n"

        "#define GATEWAY_WIFI_PASSWORD "
        + c_string(password)
        + "\n"

        "#define GATEWAY_PAIRING_TOKEN "
        + c_string(token)
        + "\n"
    )


    # Create output directory

    destination = Path(destination)

    destination.parent.mkdir(
        parents=True,
        exist_ok=True
    )


    # Update only when configuration changes

    if (
        not destination.exists()
        or destination.read_text(
            encoding="ascii"
        ) != contents
    ):

        temporary = destination.with_suffix(".tmp")

        temporary.write_text(
            contents,
            encoding="ascii"
        )

        temporary.replace(destination)


    # Do not print credentials

    print("CYD network configuration generated successfully.")

    print("Wi-Fi configuration: OK")

    print("Gateway pairing token: OK")


# ==========================================
# MAIN
# ==========================================

if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "destination"
    )

    args = parser.parse_args()

    generate(args.destination)
