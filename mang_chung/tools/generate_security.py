
from pathlib import Path
from datetime import datetime, timedelta, timezone

import secrets

from cryptography import x509
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa


ROOT = Path(__file__).resolve().parents[1]

SECURITY_DIR = ROOT / "config" / "private" / "camera"


def generate_security():

    SECURITY_DIR.mkdir(parents=True, exist_ok=True)

    cert_file = SECURITY_DIR / "server_cert.pem"
    key_file = SECURITY_DIR / "server_key.pem"
    token_file = SECURITY_DIR / "wifi_token.txt"
    ca_file = SECURITY_DIR / "ca_cert.pem"

    files = [cert_file, key_file, token_file, ca_file]

    if all(p.exists() for p in files):
        print("Camera security files already exist.")
        return

    if any(p.exists() for p in files):
        raise RuntimeError("Incomplete security files. Check before regenerating.")

    now = datetime.now(timezone.utc)

    # Create private CA
    ca_key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048
    )

    ca_name = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, "ADAS Camera CA")
    ])

    ca_cert = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=3650))
        .add_extension(
            x509.BasicConstraints(ca=True, path_length=0),
            critical=True
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()),
            critical=False
        )
        .add_extension(
            x509.KeyUsage(False, False, False, False, False,
                          True, True, False, False),
            critical=True
        )
        .sign(ca_key, hashes.SHA256())
    )

    # Create Camera private key
    key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048
    )

    name = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, "adas-camera")
    ])

    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(ca_name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1825))
        .add_extension(
            x509.BasicConstraints(ca=False, path_length=None),
            critical=True
        )
        .add_extension(
            x509.SubjectAlternativeName([
                x509.DNSName("adas-camera")
            ]),
            critical=False
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(
                ca_key.public_key()
            ),
            critical=False
        )
        .add_extension(
            x509.ExtendedKeyUsage([
                ExtendedKeyUsageOID.SERVER_AUTH
            ]),
            critical=False
        )
        .sign(ca_key, hashes.SHA256())
    )

    key_file.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption()
        )
    )

    cert_file.write_bytes(
        certificate.public_bytes(serialization.Encoding.PEM)
    )

    ca_file.write_bytes(
        ca_cert.public_bytes(serialization.Encoding.PEM)
    )

    token_file.write_text(
        secrets.token_hex(32),
        encoding="ascii"
    )

    print("Camera security configuration generated.")
    print("Certificate: OK")
    print("Private key: OK")
    print("CA certificate: OK")
    print("Authentication token: OK")


if __name__ == "__main__":
    generate_security()
