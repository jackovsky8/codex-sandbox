"""Offline proxy enrollment. No secret arguments, environment variables or logs."""

from datetime import datetime, timedelta, timezone
import fcntl
import getpass
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import warnings

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

if __package__:
    from . import rules
else:
    import rules

CA = Path("/signer")
TRUST = Path("/trust")
PEM = serialization.Encoding.PEM


def write(path, data, public=False):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
        if public:
            os.fchmod(f.fileno(), 0o644)
    os.replace(f.name, path)


def issue(name, issuer=None):
    key = ec.generate_private_key(ec.SECP256R1())
    ca = issuer is None
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name[:64])])
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject if ca else issuer[0].subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=3650 if ca else 365))
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(
                key.public_key() if ca else issuer[0].public_key()
            ),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=ca, path_length=0 if ca else None), critical=True)
        .add_extension(
            x509.KeyUsage(True, False, False, False, False, ca, ca, False, False), critical=True
        )
    )
    if not ca:
        cert = cert.add_extension(
            x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False
        ).add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
    signed = cert.sign(key if ca else issuer[1], hashes.SHA256())
    return signed.public_bytes(PEM) + key.private_bytes(
        PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )


def signer():
    pem = (CA / "issuer.pem").read_bytes()
    cert = x509.load_pem_x509_certificate(pem)
    key = serialization.load_pem_private_key(pem[pem.index(b"-----BEGIN PRIVATE") :], None)
    if key.public_key().public_numbers() != cert.public_key().public_numbers():
        raise ValueError("Invalid issuer")
    return cert, key


def initialize():
    if not (CA / "issuer.pem").exists():
        if (rules.RULES / "ready").exists():
            raise ValueError("Missing signing key")
        write(CA / "issuer.pem", issue("Sandbox private proxy"))
    issuer = signer()
    public = issuer[0].public_bytes(PEM)
    write(TRUST / "proxy.crt", public, True)
    write(
        TRUST / "bundle.pem",
        Path("/etc/ssl/certs/ca-certificates.crt").read_bytes() + b"\n" + public,
        True,
    )
    keystore = TRUST / "cacerts.new"
    write(keystore, Path("/etc/ssl/certs/java/cacerts").read_bytes(), True)
    subprocess.run(
        [
            "keytool",
            "-importcert",
            "-noprompt",
            "-alias",
            "sandbox-proxy",
            "-file",
            str(TRUST / "proxy.crt"),
            "-keystore",
            str(keystore),
            "-storepass",
            "changeit",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    keystore.chmod(0o644)
    os.replace(keystore, TRUST / "cacerts")
    # Retire unscoped legacy rules. Never silently migrate broad credentials.
    for host in rules.GITHUB:
        (rules.RULES / (host + ".json")).unlink(missing_ok=True)
    if (rules.RULES / "github-access").exists() and rules.github():
        for host in rules.GITHUB:
            write(rules.RULES / (host + ".pem"), issue(host, issuer))
        write(TRUST / "github-enabled", b"1", True)
    else:
        (TRUST / "github-enabled").unlink(missing_ok=True)
    for path in rules.RULES.glob("*.json"):
        rules.load(path.stem)
        write(path.with_suffix(".pem"), issue(path.stem, issuer))
    write(rules.RULES / "ready", b"1")


def main(action):
    if action == "init":
        return initialize()
    if action == "list":
        if rules.github():
            for host in rules.GITHUB:
                print(host, "Authorization (repository restricted)")
        for path in sorted(rules.RULES.glob("*.json")):
            print(path.stem, rules.load(path.stem)[0])
        return
    if action == "github-list":
        current = rules.github()
        print("\n".join(current[1]) if current else "No GitHub repositories configured.")
        return
    if action == "github-remove":
        (rules.RULES / "github-access").unlink(missing_ok=True)
        (TRUST / "github-enabled").unlink(missing_ok=True)
        for host in rules.GITHUB:
            for ext in (".pem", ".json"):
                (rules.RULES / (host + ext)).unlink(missing_ok=True)
        print("Removed GitHub access.")
        return
    if action == "github":
        token, repos = rules.selection(json.load(sys.stdin))
        for host in rules.GITHUB:
            write(rules.RULES / (host + ".pem"), issue(host, signer()))
        write(
            rules.RULES / "github-access",
            json.dumps({"token": token, "repositories": repos}).encode(),
        )
        write(TRUST / "github-enabled", b"1", True)
        print("Configured GitHub access.")
        return
    if action not in ("add", "remove") or not sys.stdin.isatty():
        raise ValueError("Use an interactive terminal")
    host = rules.hostname(
        input("Hostname: ")
        .strip()
        .lower()
        .removeprefix("https://")
        .removesuffix("/")
        .removesuffix(":443")
    )
    if host in rules.GITHUB:
        sys.exit("Use the dedicated proxy-auth-github commands.")
    path = rules.RULES / (host + ".json")
    if action == "remove":
        path.unlink()
        path.with_suffix(".pem").unlink(missing_ok=True)
        print("Removed", host)
        return
    header = input("Header [Authorization]: ").strip() or "Authorization"
    configure(host, header, hidden("Header value (hidden): "))


def hidden(prompt):
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass(prompt)


def configure(host, header, value):
    path = rules.RULES / (host + ".json")
    rules.validate(header, value)
    write(path.with_suffix(".pem"), issue(host, signer()))
    write(path, json.dumps({"header": header, "value": value}).encode())
    print("Configured", host, header)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        with (CA / "lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            main(sys.argv[1])
    except (Exception, KeyboardInterrupt):
        sys.exit("Proxy configuration failed. Check hostname, header, value and private storage.")
