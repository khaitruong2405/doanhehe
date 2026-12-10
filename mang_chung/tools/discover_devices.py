
import argparse
import http.client
import ipaddress
import json
import os
import subprocess

from concurrent.futures import (
    ThreadPoolExecutor,
    as_completed
)


TIMEOUT = 1.0

MAX_WORKERS = 24

DEVICE_TYPES = {
    "esp32s3-cam": "Camera",
    "esp32-cyd": "CYD"
}


# ==========================================
# GET WINDOWS WIFI NETWORK
# ==========================================

def get_wifi_network(interface="Wi-Fi"):

    command = r"""
    $ErrorActionPreference = 'Stop'

    [Console]::OutputEncoding =
        [System.Text.UTF8Encoding]::new($false)

    $adapter = Get-NetAdapter |
        Where-Object {
            $_.Name -eq $env:ADAS_WIFI_INTERFACE
        }

    if (-not $adapter) {
        throw 'Wi-Fi adapter not found'
    }

    if ($adapter.Status -ne 'Up') {
        throw 'Wi-Fi adapter is disconnected'
    }

    $addresses = @(
        Get-NetIPAddress `
            -InterfaceIndex $adapter.ifIndex `
            -AddressFamily IPv4 |
        Where-Object {
            $_.AddressState -eq 'Preferred' `
            -and -not $_.SkipAsSource
        } |
        Select-Object IPAddress, PrefixLength
    )

    ConvertTo-Json -InputObject $addresses -Compress
    """

    environment = os.environ.copy()

    environment["ADAS_WIFI_INTERFACE"] = interface

    result = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            command
        ],
        capture_output=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        text=True,
        encoding="utf-8",
        errors="replace",
        env=environment,
        timeout=15,
        check=True
    )

    addresses = json.loads(result.stdout)

    if len(addresses) != 1:

        raise RuntimeError(
            "Expected exactly one preferred Wi-Fi IPv4 address"
        )

    address = addresses[0]

    local_ip = address["IPAddress"]

    prefix = address["PrefixLength"]

    network = ipaddress.IPv4Network(
        f"{local_ip}/{prefix}",
        strict=False
    )

    return {
        "interface": interface,
        "ip": local_ip,
        "prefix": prefix,
        "network": str(network)
    }


# ==========================================
# CHECK ADAS DEVICE
# ==========================================

def check_device(ip, source_ip=None):

    source_address = (
        (source_ip, 0)
        if source_ip
        else None
    )

    connection = http.client.HTTPConnection(
        str(ip),
        port=80,
        timeout=TIMEOUT,
        source_address=source_address
    )

    try:

        connection.request(
            "GET",
            "/health",
            headers={
                "Connection": "close"
            }
        )

        response = connection.getresponse()

        if response.status != 200:

            return None

        data = response.read(16385)

        if len(data) > 16384:

            return None

        result = json.loads(data)

        if not isinstance(result, dict):

            return None

        device = result.get("device")

        if device not in DEVICE_TYPES:

            return None

        return {
            "name": DEVICE_TYPES[device],
            "device": device,
            "ip": str(ip),
            "http_port": 80,
            "device_id": result.get("device_id")
        }

    except (
        OSError,
        ValueError,
        http.client.HTTPException
    ):

        return None

    finally:

        connection.close()


# ==========================================
# DISCOVER ALL ADAS DEVICES
# ==========================================

def discover_devices(
    network_address=None,
    interface="Wi-Fi"
):

    source_ip = None

    if network_address is None:

        wifi = get_wifi_network(interface)

        network_address = wifi["network"]

        source_ip = wifi["ip"]

        print(f"Interface: {wifi['interface']}")

        print(f"Laptop IP: {wifi['ip']}")

        print(f"Prefix: /{wifi['prefix']}")


    network = ipaddress.IPv4Network(
        network_address,
        strict=False
    )

    private_ranges = [
        ipaddress.IPv4Network("10.0.0.0/8"),
        ipaddress.IPv4Network("172.16.0.0/12"),
        ipaddress.IPv4Network("192.168.0.0/16")
    ]

    if not any(
        network.subnet_of(item)
        for item in private_ranges
    ):

        raise ValueError(
            "Only private IPv4 networks are supported"
        )

    if network.prefixlen < 24:

        raise ValueError(
            "Select an authorized /24 or smaller subnet"
        )

    devices = []

    print(f"Scanning network: {network}")

    with ThreadPoolExecutor(
        max_workers=MAX_WORKERS
    ) as executor:

        tasks = [
            executor.submit(
                check_device,
                ip,
                source_ip
            )
            for ip in network.hosts()
            if str(ip) != source_ip
        ]

        for task in as_completed(tasks):

            result = task.result()

            if result is not None:

                devices.append(result)

                print(
                    f"Found {result['name']}: "
                    f"{result['ip']}"
                )

    return sorted(
        devices,
        key=lambda item: (
            item["device"],
            ipaddress.IPv4Address(item["ip"])
        )
    )


# ==========================================
# MAIN
# ==========================================

if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--network",
        default=None
    )

    parser.add_argument(
        "--interface",
        default="Wi-Fi"
    )

    args = parser.parse_args()

    try:

        devices = discover_devices(
            args.network,
            args.interface
        )

        print("\nDISCOVERY RESULTS")

        print(
            json.dumps(
                devices,
                indent=4,
                ensure_ascii=False
            )
        )

        if not devices:

            print("No ADAS devices found.")

    except subprocess.CalledProcessError as error:

        print("Windows network detection failed.")
        print(error.stderr)

        raise SystemExit(1)

    except (
        OSError,
        RuntimeError,
        ValueError,
        subprocess.TimeoutExpired
    ) as error:

        print(f"Discovery error: {error}")

        raise SystemExit(1)
