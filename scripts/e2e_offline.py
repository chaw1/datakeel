# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0

"""Run an ordinary Python entry point while rejecting external DNS and socket traffic."""

import ipaddress
import runpy
import socket
import sys


def _require_local(host: object) -> None:
    if host in {"", None, "localhost"}:
        return
    try:
        if ipaddress.ip_address(str(host)).is_loopback:
            return
    except ValueError:
        pass
    msg = f"E2E attempted non-loopback network access: {host}"
    raise PermissionError(msg)


def _check_socket(event: str, args: tuple[object, ...]) -> None:
    if event in {"socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"}:
        _require_local(args[0])
    elif event in {"socket.connect", "socket.sendto", "socket.bind"}:
        sock, address = args[:2]
        if (
            isinstance(sock, socket.socket)
            and sock.family in {socket.AF_INET, socket.AF_INET6}
            and isinstance(address, tuple)
        ):
            _require_local(address[0])


if __name__ == "__main__":
    sys.addaudithook(_check_socket)
    del sys.argv[0]
    runpy.run_module(sys.argv[0], run_name="__main__", alter_sys=True)
