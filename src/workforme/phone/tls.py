"""The phone remote's TLS certificate: self-signed, made on this Mac, kept in
the data dir (key 0600). HTTPS and not plain HTTP: the device token in every
request is the key to this Mac, and on plain HTTP anyone on the same Wi-Fi
could read it (and every task) off the air. The phone shows a warning the
first time because no authority signed the certificate; the Mac shows its
SHA-256 fingerprint so the owner can check it is this one."""

from __future__ import annotations

import ipaddress
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

CERT_NAME = "phone-cert.pem"
KEY_NAME = "phone-key.pem"
VALID_DAYS = 397  # what Apple's clients accept for a server certificate


def fingerprint(cert: x509.Certificate) -> str:
    raw = cert.fingerprint(hashes.SHA256()).hex().upper()
    return ":".join(raw[i : i + 2] for i in range(0, len(raw), 2))


def _covers(cert: x509.Certificate, host: str, now: datetime) -> bool:
    if not cert.not_valid_before_utc <= now <= cert.not_valid_after_utc - timedelta(days=7):
        return False
    try:
        names = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return False
    return ipaddress.ip_address(host) in names.get_values_for_type(x509.IPAddress)


def ensure(data_dir: str | Path, host: str, now: datetime | None = None) -> tuple[Path, Path, str]:
    """(cert path, key path, SHA-256 fingerprint) for `host` (an IP address);
    a new certificate when there is none, it expires soon or the Mac's
    address changed."""
    now = now or datetime.now(timezone.utc)
    folder = Path(data_dir).expanduser()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    cert_path, key_path = folder / CERT_NAME, folder / KEY_NAME
    if cert_path.exists() and key_path.exists():
        try:
            cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
            if _covers(cert, host, now):
                return cert_path, key_path, fingerprint(cert)
        except ValueError:
            pass
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Work For Me phone remote")])
    sans = [x509.IPAddress(ipaddress.ip_address(host)), x509.DNSName("localhost")]
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=VALID_DAYS))
        .add_extension(x509.SubjectAlternativeName(sans), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(key, hashes.SHA256())
    )
    _write(
        key_path,
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()),
    )
    _write(cert_path, cert.public_bytes(serialization.Encoding.PEM))
    return cert_path, key_path, fingerprint(cert)


def _write(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def current_fingerprint(data_dir: str | Path) -> str | None:
    try:
        cert = x509.load_pem_x509_certificate((Path(data_dir).expanduser() / CERT_NAME).read_bytes())
    except (OSError, ValueError):
        return None
    return fingerprint(cert)
