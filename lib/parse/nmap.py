from __future__ import annotations

from lib.utils import safe_xml


# Service names nmap -sV reports for web servers. TLS services are named
# "https"/"https-alt" (or an HTTP-like name with tunnel="ssl"), not "http".
WEB_SERVICES = {"http", "https", "http-alt", "https-alt", "http-proxy", "unknown"}
HTTP_LIKE_SERVICES = {"http", "http-alt", "ssl/http", "ssl/https"}


def _is_web_service(service) -> bool:
    name = service.get("name") or ""
    if name in WEB_SERVICES:
        return True
    # tunnel="ssl" alone is not enough: non-web TLS services (imaps, ldaps)
    # must not become scan targets.
    return service.get("tunnel") == "ssl" and name in HTTP_LIKE_SERVICES


def parse_nmap(file: str) -> list[str]:
    root = safe_xml.parse_file(file).getroot()
    targets = []
    for host in root.iter("host"):
        status = host.find("status")
        if status is not None and status.get("state") == "down":
            continue

        hostnames = host.find("hostnames")
        hostname_element = hostnames.find("hostname") if hostnames is not None else None
        hostname = hostname_element.get("name") if hostname_element is not None else None
        if not hostname:
            # Pick the IP address explicitly; a host can also carry a MAC
            # address element, which is not a scan target.
            for address in host.iter("address"):
                if address.get("addrtype") in ("ipv4", "ipv6"):
                    hostname = address.get("addr")
                    if address.get("addrtype") == "ipv6" and hostname:
                        hostname = f"[{hostname}]"
                    break

        ports = host.find("ports")
        if not hostname or ports is None:
            continue

        for port in ports.iter("port"):
            # UDP is not used in HTTP because it is not a "reliable transport"
            if port.get("protocol") != "tcp":
                continue
            state = port.find("state")
            service = port.find("service")
            if state is None or state.get("state") != "open" or service is None:
                continue
            if _is_web_service(service):
                targets.append(f"{hostname}:{port.get('portid')}")

    return targets
