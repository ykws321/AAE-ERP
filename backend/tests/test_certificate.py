"""Срок сертификата адреса CRM в «Моём дне» владельца (D-246)."""

import socket
import ssl
import threading
from datetime import UTC, datetime, timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from config import certificate

NAME = "crm.example.kz"
NOW = datetime(2026, 12, 24, 5, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def fresh(settings):
    settings.CRM_NAME = NAME
    certificate._seen.update(at=None, until=None)
    yield
    certificate._seen.update(at=None, until=None)


@pytest.fixture
def caddy(tmp_path, monkeypatch):
    """Настоящий TLS-сервер с сертификатом до нужного дня. Отдаёт имена, которые у него просили."""
    asked, doors = [], []
    straight = socket.create_connection

    def start(until):
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, NAME)])
        made = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(1)
            .not_valid_before(until - timedelta(days=90))
            .not_valid_after(until)
            .sign(key, hashes.SHA256())
        )
        path = tmp_path / "caddy.pem"
        pem = serialization.Encoding.PEM
        path.write_bytes(
            key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
            + made.public_bytes(pem)
        )
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(path)
        context.sni_callback = lambda _, asked_name, __: asked.append(asked_name)
        door = socket.create_server(("127.0.0.1", 0))
        doors.append(door)

        def serve():
            try:
                with context.wrap_socket(door.accept()[0], server_side=True) as guest:
                    guest.recv(1)
            except OSError:
                pass

        threading.Thread(target=serve, daemon=True).start()

        def connect(address, timeout):
            assert (address, timeout) == (("web", 443), certificate.WAIT)
            return straight(door.getsockname(), timeout=timeout)

        monkeypatch.setattr(socket, "create_connection", connect)
        return asked

    yield start
    for door in doors:
        door.close()


def test_certificate_that_did_not_renew_is_named(caddy):
    end = NOW + timedelta(days=20) - timedelta(seconds=1)
    asked = caddy(end)
    assert certificate.troubles(NOW) == [{"kind": "certificate", "free": None, "at": end}]
    assert asked == [NAME]
    # Второй раз за час Caddy не спрашивают: сервер уже закрыт, а дата та же.
    assert certificate.troubles(NOW)[0]["at"] == end


def test_expired_certificate_still_names_its_day(caddy):
    end = NOW - timedelta(days=3)
    caddy(end)
    assert certificate.troubles(NOW)[0]["at"] == end


def test_healthy_certificate_is_silent(caddy):
    caddy(NOW + timedelta(days=20))
    assert certificate.troubles(NOW) == []


def test_an_hour_later_the_date_is_read_again(caddy, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(certificate.time, "monotonic", lambda: clock[0])
    caddy(NOW + timedelta(days=1))
    assert certificate.troubles(NOW)
    caddy(NOW + timedelta(days=90))  # Caddy продлил
    clock[0] += 3599
    assert certificate.troubles(NOW)
    clock[0] += 1
    assert certificate.troubles(NOW) == []


def test_no_name_or_silent_caddy_is_not_a_trouble(settings, monkeypatch):
    calls = []

    def refuse(address, timeout):
        calls.append(address)
        raise ConnectionRefusedError

    monkeypatch.setattr(socket, "create_connection", refuse)
    assert certificate.troubles(NOW) == [] and calls == [("web", 443)]
    certificate._seen.update(at=None, until=None)
    settings.CRM_NAME = ""  # CRM без имени: спрашивать нечего
    assert certificate.troubles(NOW) == [] and len(calls) == 1
