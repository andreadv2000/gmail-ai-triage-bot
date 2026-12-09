import socket

import pytest


@pytest.fixture(autouse=True)
def forbid_external_network(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("Unit tests must not use external network connections")

    monkeypatch.setattr(socket.socket, "connect", blocked)
