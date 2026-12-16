"""Internal PKI: CA bootstrap, device certificate issuance, rotation and CRL."""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import uuid
from dataclasses import dataclass
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID, ObjectIdentifier

from app.core.config import settings
from app.core.exceptions import BadRequestError, NotFoundError
from app.core.logging import get_logger

log = get_logger("ofme.pki")

OFME_DEVICE_OID = ObjectIdentifier("1.3.6.1.4.1.57264.1.1")
OFME_TENANT_OID = ObjectIdentifier("1.3.6.1.4.1.57264.1.2")


@dataclass(slots=True)
class IssuedCertificate:
    serial_number: str
    certificate_pem: str
    private_key_pem: str | None
    ca_pem: str
    subject_cn: str
    fingerprint_sha256: str
    valid_from: dt.datetime
    valid_to: dt.datetime


class CertificateAuthority:
    """File-backed CA.

    In production the key lives in an HSM/Vault transit engine; this class exposes
    the same interface so the backend can be swapped without touching services.
    """

    def __init__(self, cert_path: str | None = None, key_path: str | None = None) -> None:
        self.cert_path = Path(cert_path or settings.PKI_CA_CERT_PATH)
        self.key_path = Path(key_path or settings.PKI_CA_KEY_PATH)
        self._cert: x509.Certificate | None = None
        self._key = None

    # ------------------------------------------------------------------ lifecycle
    def ensure_ca(self) -> None:
        if self.cert_path.exists() and self.key_path.exists():
            self._load()
            return
        log.warning("pki.bootstrap_ca", cert=str(self.cert_path))
        self.cert_path.parent.mkdir(parents=True, exist_ok=True)
        self.key_path.parent.mkdir(parents=True, exist_ok=True)
        key = rsa.generate_private_key(public_exponent=65537, key_size=settings.PKI_KEY_SIZE)
        subject = issuer = x509.Name(
            [
                x509.NameAttribute(NameOID.ORGANIZATION_NAME, "OPNsense Fleet Manager Enterprise"),
                x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, "Device Issuing CA"),
                x509.NameAttribute(NameOID.COMMON_NAME, "OFME Device CA"),
            ]
        )
        now = dt.datetime.now(dt.UTC)
        cert = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(minutes=5))
            .not_valid_after(now + dt.timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True,
                    content_commitment=False,
                    key_encipherment=False,
                    data_encipherment=False,
                    key_agreement=False,
                    key_cert_sign=True,
                    crl_sign=True,
                    encipher_only=False,
                    decipher_only=False,
                ),
                critical=True,
            )
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .sign(key, hashes.SHA256())
        )
        self.cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        self.key_path.write_bytes(
            key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption(),
            )
        )
        os.chmod(self.key_path, 0o600)
        self._cert, self._key = cert, key

    def _load(self) -> None:
        if self._cert is not None and self._key is not None:
            return
        self._cert = x509.load_pem_x509_certificate(self.cert_path.read_bytes())
        self._key = serialization.load_pem_private_key(self.key_path.read_bytes(), password=None)
        log.info(
            "pki.ca_loaded",
            subject=self._cert.subject.rfc4514_string(),
            not_after=self._cert.not_valid_after_utc.isoformat(),
        )

    @property
    def cert(self) -> x509.Certificate:
        self._load()
        assert self._cert is not None
        return self._cert

    @property
    def ca_pem(self) -> str:
        return self.cert.public_bytes(serialization.Encoding.PEM).decode("ascii")

    @property
    def fingerprint(self) -> str:
        return self.cert.fingerprint(hashes.SHA256()).hex()

    # ------------------------------------------------------------------ issuance
    def issue(
        self,
        *,
        common_name: str,
        tenant_id: uuid.UUID | str,
        csr_pem: str | None = None,
        validity_days: int | None = None,
        san_dns: list[str] | None = None,
        san_ips: list[str] | None = None,
    ) -> IssuedCertificate:
        self.ensure_ca()
        assert self._key is not None

        private_key_pem: str | None = None
        if csr_pem:
            csr = x509.load_pem_x509_csr(csr_pem.encode("utf-8"))
            if not csr.is_signature_valid:
                raise BadRequestError("CSR signature is invalid")
            public_key = csr.public_key()
        else:
            private_key = ec.generate_private_key(ec.SECP384R1())
            public_key = private_key.public_key()
            private_key_pem = private_key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ).decode("ascii")

        now = dt.datetime.now(dt.UTC)
        valid_to = now + dt.timedelta(days=validity_days or settings.PKI_DEVICE_VALIDITY_DAYS)
        serial = x509.random_serial_number()

        builder = (
            x509.CertificateBuilder()
            .subject_name(
                x509.Name(
                    [
                        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "OFME Managed Device"),
                        x509.NameAttribute(NameOID.COMMON_NAME, common_name),
                    ]
                )
            )
            .issuer_name(self.cert.subject)
            .public_key(public_key)
            .serial_number(serial)
            .not_valid_before(now - dt.timedelta(minutes=5))
            .not_valid_after(valid_to)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True,
                    content_commitment=False,
                    key_encipherment=True,
                    data_encipherment=False,
                    key_agreement=False,
                    key_cert_sign=False,
                    crl_sign=False,
                    encipher_only=False,
                    decipher_only=False,
                ),
                critical=True,
            )
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(public_key), critical=False)
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(self._key.public_key()), critical=False
            )
            .add_extension(x509.UnrecognizedExtension(OFME_DEVICE_OID, common_name.encode()), critical=False)
            .add_extension(
                x509.UnrecognizedExtension(OFME_TENANT_OID, str(tenant_id).encode()), critical=False
            )
        )

        san_entries: list[x509.GeneralName] = []
        for dns in san_dns or []:
            san_entries.append(x509.DNSName(dns))
        for ip in san_ips or []:
            import ipaddress

            san_entries.append(x509.IPAddress(ipaddress.ip_address(ip)))
        if san_entries:
            builder = builder.add_extension(x509.SubjectAlternativeName(san_entries), critical=False)

        certificate = builder.sign(self._key, hashes.SHA256())
        cert_pem = certificate.public_bytes(serialization.Encoding.PEM).decode("ascii")

        log.info("pki.issued", cn=common_name, serial=format(serial, "x"), valid_to=valid_to.isoformat())
        return IssuedCertificate(
            serial_number=format(serial, "x"),
            certificate_pem=cert_pem,
            private_key_pem=private_key_pem,
            ca_pem=self.ca_pem,
            subject_cn=common_name,
            fingerprint_sha256=certificate.fingerprint(hashes.SHA256()).hex(),
            valid_from=now,
            valid_to=valid_to,
        )

    def parse(self, cert_pem: str) -> x509.Certificate:
        return x509.load_pem_x509_certificate(cert_pem.encode("utf-8"))

    def verify(self, cert_pem: str) -> bool:
        """Verify a device certificate chains to this CA and is time-valid."""
        try:
            cert = self.parse(cert_pem)
        except ValueError:
            return False
        now = dt.datetime.now(dt.UTC)
        if not (cert.not_valid_before_utc <= now <= cert.not_valid_after_utc):
            return False
        try:
            cert.verify_directly_issued_by(self.cert)
        except Exception:  # noqa: BLE001 - cryptography raises several types
            return False
        return True

    def tenant_of(self, cert_pem: str) -> str:
        cert = self.parse(cert_pem)
        try:
            extension = cert.extensions.get_extension_for_oid(OFME_TENANT_OID)
        except x509.ExtensionNotFound as exc:
            raise NotFoundError("Tenant extension missing from certificate") from exc
        return extension.value.value.decode()

    def build_crl(self, revoked: list[tuple[str, dt.datetime, str]]) -> str:
        """revoked = [(serial_hex, revoked_at, reason)]"""
        self.ensure_ca()
        assert self._key is not None
        now = dt.datetime.now(dt.UTC)
        builder = (
            x509.CertificateRevocationListBuilder()
            .issuer_name(self.cert.subject)
            .last_update(now)
            .next_update(now + dt.timedelta(days=7))
        )
        for serial_hex, when, _reason in revoked:
            revoked_cert = (
                x509.RevokedCertificateBuilder()
                .serial_number(int(serial_hex, 16))
                .revocation_date(when)
                .build()
            )
            builder = builder.add_revoked_certificate(revoked_cert)
        crl = builder.sign(self._key, hashes.SHA256())
        return crl.public_bytes(serialization.Encoding.PEM).decode("ascii")


ca = CertificateAuthority()


def sha256_fingerprint(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
