# Copyright (C) 2026 Lenik <aclas-tools@bodz.net>
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import unittest

from aclib.net import parse_uri


class TestNet(unittest.TestCase):
    def test_parse_uri_socket(self) -> None:
        ep = parse_uri("socket://192.168.16.50:9100")
        self.assertEqual(ep.host, "192.168.16.50")
        self.assertEqual(ep.port, 9100)
        self.assertEqual(ep.uri, "socket://192.168.16.50:9100")

    def test_parse_uri_bare(self) -> None:
        ep = parse_uri("192.168.16.50")
        self.assertEqual(ep.host, "192.168.16.50")
        self.assertEqual(ep.port, 9100)

    def test_parse_uri_host_port(self) -> None:
        ep = parse_uri("printer.lan:9101")
        self.assertEqual(ep.host, "printer.lan")
        self.assertEqual(ep.port, 9101)


if __name__ == "__main__":
    unittest.main()
