
from pathlib import Path
from datetime import datetime, timedelta, timezone

import secrets

from cryptography import x509
from cryptography.x509.oid import NameOID
from cryptography.x509.oid import ExtendedKeyUsageOID
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa


# ==========================================
# SECURITY CONFIGURATION
# ==========================================

ROOT = Path(__file__).resolve().parents[1]

OUTPUT = ROOT / "config" / "private" / "cyd"

HOSTNAME = "adas-cyd"

FILES = [
    "server_cert.pem",
    "server_key.pem",
    "ca_cert.pem",
    "wifi_token.txt"
]


def generate_security():

    OUTPUT.mkdir(
        parents=True,
        exist_ok=True
    )

    existing = [
        (OUTPUT / name).exists()
        for name in FILES
    ]

    if all(existing):

        print("CYD security files already exist.")
        print("Existing files preserved.")

        return

    if any(existing):

        raise RuntimeError(
            "Incomplete security configuration. "
            "Existing files will not be overwritten."
        )

    now = datetime.now(timezone.utc)


    # ======================================
    # GENERATE CERTIFICATE AUTHORITY
    # ======================================

    ca_key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048
    )

    ca_name = x509.Name([
        x509.NameAttribute(
            NameOID.COMMON_NAME,
            "ADAS CYD Local CA"
        )
    ])

    ca_cert = (
        x509.CertificateBuilder()

        .subject_name(ca_name)

        .issuer_name(ca_name)

        .public_key(ca_key.public_key())

        .serial_number(
            x509.random_serial_number()
        )

        .not_valid_before(
            now - timedelta(days=1)
        )

        .not_valid_after(
            now + timedelta(days=3650)
        )

        .add_extension(
            x509.BasicConstraints(
                ca=True,
                path_length=0
            ),
            critical=True
        )

        .sign(
            ca_key,
            hashes.SHA256()
        )
    )


    # ======================================
    # GENERATE SERVER PRIVATE KEY
    # ======================================

    server_key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048
    )

    server_name = x509.Name([
        x509.NameAttribute(
            NameOID.COMMON_NAME,
            HOSTNAME
        )
    ])


    # ======================================
    # GENERATE SERVER CERTIFICATE
    # ======================================

    server_cert = (
        x509.CertificateBuilder()

        .subject_name(server_name)

        .issuer_name(ca_name)

        .public_key(
            server_key.public_key()
        )

        .serial_number(
            x509.random_serial_number()
        )

        .not_valid_before(
            now - timedelta(days=1)
        )

        .not_valid_after(
            now + timedelta(days=1825)
        )

        .add_extension(
            x509.BasicConstraints(
                ca=False,
                path_length=None
            ),
            critical=True
        )

        .add_extension(
            x509.SubjectAlternativeName([
                x509.DNSName(HOSTNAME)
            ]),
            critical=False
        )

        .add_extension(
            x509.ExtendedKeyUsage([
                ExtendedKeyUsageOID.SERVER_AUTH
            ]),
            critical=False
        )

        .sign(
            ca_key,
            hashes.SHA256()
        )
    )


    # ======================================
    # SAVE CERTIFICATES
    # ======================================

    (OUTPUT / "ca_cert.pem").write_bytes(
        ca_cert.public_bytes(
            serialization.Encoding.PEM
        )
    )

    (OUTPUT / "server_cert.pem").write_bytes(
        server_cert.public_bytes(
            serialization.Encoding.PEM
        )
    )

    (OUTPUT / "server_key.pem").write_bytes(
        server_key.private_bytes(

            encoding=serialization.Encoding.PEM,

            format=serialization.PrivateFormat.PKCS8,

            encryption_algorithm=(
                serialization.NoEncryption()
            )
        )
    )


    # ======================================
    # GENERATE AUTHENTICATION TOKEN
    # ======================================

    token = secrets.token_hex(32)

    (OUTPUT / "wifi_token.txt").write_text(
        token,
        encoding="ascii"
    )


    # ======================================
    # RESULT
    # ======================================

    print("CYD security configuration generated.")

    print("Certificate: OK")
    print("Private key: OK")
    print("CA certificate: OK")
    print("Authentication token: OK")


if __name__ == "__main__":

    generate_security()
