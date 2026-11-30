"""Shared fixtures.

The `dns` fixture fails closed: a host no test registered raises `gaierror` rather than
reaching the real resolver, so the suite can never make a live network call by accident.
"""

import ipaddress
import socket

import pytest

PUBLIC_IP = "93.184.216.34"


@pytest.fixture
def dns(monkeypatch):
    """Fake `socket.getaddrinfo`. Tests populate it as `dns["host"] = ["1.2.3.4"]`."""
    table: dict[str, list[str]] = {}

    def fake_getaddrinfo(host, port, *_args, **_kwargs):
        try:
            literal = ipaddress.ip_address(host)
        except ValueError:
            literal = None
        addresses = [str(literal)] if literal is not None else table.get(host, [])
        if not addresses:
            raise socket.gaierror(socket.EAI_NONAME, f"Name or service not known: {host}")
        infos = []
        for text in addresses:
            address = ipaddress.ip_address(text)
            if address.version == 6:
                infos.append((socket.AF_INET6, socket.SOCK_STREAM, 6, "", (text, port, 0, 0)))
            else:
                infos.append((socket.AF_INET, socket.SOCK_STREAM, 6, "", (text, port)))
        return infos

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    return table
