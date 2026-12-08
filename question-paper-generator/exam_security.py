"""TLS identity and password storage for the Python exam server."""
import datetime
import hashlib
import hmac
import ipaddress
import os
from pathlib import Path
import re
import secrets
import ssl
import tempfile

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID


PASSWORD_ROUNDS = 600_000
MAX_PASSWORD_LENGTH = 1024


def make_password_verifier(password):
    if not isinstance(password, str) or not 1 <= len(password) <= MAX_PASSWORD_LENGTH:
        raise ValueError("Passwords must be between 1 and 1024 characters.")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_ROUNDS)
    return f"pbkdf2-sha256${salt.hex()}${digest.hex()}"


def verify_password(password, account):
    if not isinstance(password, str) or not 1 <= len(password) <= MAX_PASSWORD_LENGTH:
        return False
    password_bytes = password.encode("utf-8")
    if "password_verifier" in account:
        try:
            algorithm, salt, expected = account["password_verifier"].split("$")
            salt, expected = bytes.fromhex(salt), bytes.fromhex(expected)
        except (ValueError, TypeError, AttributeError):
            return False
        if algorithm != "pbkdf2-sha256" or len(salt) != 16 or len(expected) != 32:
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password_bytes, salt, PASSWORD_ROUNDS)
        return hmac.compare_digest(digest, expected)
    legacy = account.get("password_sha256")
    return isinstance(legacy, str) and hmac.compare_digest(hashlib.sha256(password_bytes).hexdigest(), legacy)


def create_tls_identity(path, host):
    """Write a self-signed identity for one literal IPv4 address or DNS name."""
    try:
        address = ipaddress.IPv4Address(host)
    except ipaddress.AddressValueError:
        if not re.fullmatch(r"(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*", host):
            raise ValueError("Enter the IPv4 address or DNS name students will connect to.")
        san = x509.DNSName(host)
    else:
        san = x509.IPAddress(address)
    key = ec.generate_private_key(ec.SECP256R1())
    identity = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "SecureExam-LAN")])
    now = datetime.datetime.now(datetime.timezone.utc)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(identity).issuer_name(identity)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=365))
        .add_extension(x509.SubjectAlternativeName([san]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(key, hashes.SHA256())
    )
    content = certificate.public_bytes(serialization.Encoding.PEM) + key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as target:
        temporary = Path(target.name)
        try:
            target.write(content)
            target.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def public_certificate(path):
    content = Path(path).read_bytes()
    marker = b"-----END CERTIFICATE-----"
    if marker not in content:
        raise ValueError("This file does not contain a TLS certificate.")
    leaf = content.split(marker, 1)[0] + marker + b"\n"
    return x509.load_pem_x509_certificate(leaf).public_bytes(serialization.Encoding.PEM)


def server_tls_context(identity_path):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(identity_path)
    return context
