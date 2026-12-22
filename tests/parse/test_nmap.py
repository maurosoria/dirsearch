from unittest import TestCase
from pathlib import Path
from tempfile import TemporaryDirectory

from lib.parse.nmap import parse_nmap
from lib.utils.safe_xml import UnsafeXML


class TestNmapParser(TestCase):
    def test_parse_nmap(self):
        self.assertEqual(parse_nmap("./tests/static/nmap.xml"), ["scanme.nmap.org:80"], "Nmap parser gives unexpected result")

    def test_parse_nmap_rejects_dtd(self):
        with TemporaryDirectory() as directory:
            report = Path(directory, "nmap.xml")
            report.write_text(
                '<?xml version="1.0"?><!DOCTYPE nmaprun [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><nmaprun />',
                encoding="utf-8",
            )

            with self.assertRaises(UnsafeXML):
                parse_nmap(str(report))

    def _parse(self, body):
        with TemporaryDirectory() as directory:
            report = Path(directory, "nmap.xml")
            report.write_text(f'<?xml version="1.0"?><nmaprun>{body}</nmaprun>', encoding="utf-8")
            return parse_nmap(str(report))

    def test_parse_nmap_includes_https_services(self):
        body = (
            '<host><address addr="93.184.216.34" addrtype="ipv4"/>'
            '<hostnames><hostname name="example.com" type="PTR"/></hostnames><ports>'
            '<port protocol="tcp" portid="80"><state state="open"/><service name="http"/></port>'
            '<port protocol="tcp" portid="443"><state state="open"/><service name="https" tunnel="ssl"/></port>'
            '<port protocol="tcp" portid="8443"><state state="open"/><service name="https-alt"/></port>'
            '<port protocol="tcp" portid="22"><state state="open"/><service name="ssh"/></port>'
            "</ports></host>"
        )
        self.assertEqual(
            self._parse(body),
            ["example.com:80", "example.com:443", "example.com:8443"],
        )

    def test_parse_nmap_skips_hosts_without_hostnames_or_ports(self):
        body = (
            '<host><status state="down"/><address addr="10.0.0.1" addrtype="ipv4"/></host>'
            '<host><address addr="10.0.0.2" addrtype="ipv4"/><hostnames/><ports>'
            '<port protocol="tcp" portid="443"><state state="open"/><service name="https"/></port>'
            '<port protocol="tcp" portid="8080"><state state="open"/></port>'
            "</ports></host>"
        )
        self.assertEqual(self._parse(body), ["10.0.0.2:443"])

    def test_parse_nmap_tunnel_ssl_and_closed_ports(self):
        body = (
            '<host><address addr="2001:db8::1" addrtype="ipv6"/><ports>'
            '<port protocol="tcp" portid="9443"><state state="open"/>'
            '<service name="ssl/http" tunnel="ssl"/></port>'
            '<port protocol="tcp" portid="443"><state state="closed"/>'
            '<service name="https"/></port>'
            "</ports></host>"
        )
        self.assertEqual(self._parse(body), ["[2001:db8::1]:9443"])

    def test_parse_nmap_http_alt_and_non_web_tls(self):
        body = (
            '<host><address addr="10.0.0.3" addrtype="ipv4"/>'
            '<address addr="AA:BB:CC:DD:EE:FF" addrtype="mac"/><ports>'
            '<port protocol="tcp" portid="8080"><state state="open"/>'
            '<service name="http-alt"/></port>'
            '<port protocol="tcp" portid="993"><state state="open"/>'
            '<service name="imaps" tunnel="ssl"/></port>'
            "</ports></host>"
            '<host><status state="down"/><address addr="10.0.0.4" addrtype="ipv4"/><ports>'
            '<port protocol="tcp" portid="80"><state state="open"/>'
            '<service name="http"/></port>'
            "</ports></host>"
        )
        self.assertEqual(self._parse(body), ["10.0.0.3:8080"])
