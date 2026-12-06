
import argparse
import re
from pathlib import Path


def c_array(name, data):
    data = data + b"\x00"

    rows = []

    for i in range(0, len(data), 16):
        chunk = data[i:i + 16]

        rows.append(
            "    " + ", ".join(
                f"0x{b:02x}" for b in chunk
            ) + ","
        )

    return (
        f"static const unsigned char {name}[] = {{\n"
        + "\n".join(rows)
        + "\n};\n"
    )


def generate(source, output):
    source = Path(source)
    output = Path(output)

    certificate = (
        source / "server_cert.pem"
    ).read_bytes()

    private_key = (
        source / "server_key.pem"
    ).read_bytes()

    token = (
        source / "wifi_token.txt"
    ).read_text(encoding="ascii").strip()

    if not re.fullmatch(r"[0-9a-f]{64}", token):
        raise ValueError("Invalid authentication token")

    if b"BEGIN CERTIFICATE" not in certificate:
        raise ValueError("Invalid certificate")

    if b"BEGIN PRIVATE KEY" not in private_key:
        raise ValueError("Invalid private key")

    content = (
        "// Private generated header. Do not share.\n"
        "#pragma once\n\n"
        + c_array("WIFI_TLS_CERT", certificate)
        + "\n"
        + c_array("WIFI_TLS_KEY", private_key)
        + "\n"
        + f'#define WIFI_API_TOKEN "{token}"\n'
    )

    output.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    if (
        not output.exists()
        or output.read_text(encoding="ascii") != content
    ):
        temp = output.with_suffix(".tmp")

        temp.write_text(
            content,
            encoding="ascii"
        )

        temp.replace(output)

    print("Camera TLS security header generated.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--source",
        required=True
    )

    parser.add_argument(
        "--output",
        required=True
    )

    args = parser.parse_args()

    generate(args.source, args.output)
