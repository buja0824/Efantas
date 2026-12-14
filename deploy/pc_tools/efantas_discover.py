#!/usr/bin/env python3
"""efantas_discover.py — finds Efantas advertisements on the LAN (DNS-SD `_efantas._tcp.local`) (reference implementation, standard library only).

    python3 efantas_discover.py [--timeout 2.5] [--json]

One mDNS query (RFC 6762 §6.7 legacy unicast: ask from an ephemeral port and receive the answers on that port) → PTR → SRV/TXT → A.
Works even on PCs without avahi-utils. An advertisement is only **a presence announcement** — connecting still goes through SSH authentication and the compatibility check.
Multicast does not reach past routers or VPNs (tailscale) — in that case the same information is delivered with a connection file.
"""
from __future__ import annotations

import argparse
import json
import select
import socket
import struct
import time

from tasks import i18n  # standard-library-only sentence machinery (deploy/pc_tools/tasks) — the server and this script's folder put it on sys.path

SERVICE = "_efantas._tcp.local"
MDNS = ("224.0.0.251", 5353)
T_A, T_PTR, T_TXT, T_AAAA, T_SRV = 1, 12, 16, 28, 33
CONTRACT_VERSION = "1"


def _qname(name: str) -> bytes:
    return b"".join(bytes([len(p.encode())]) + p.encode() for p in name.rstrip(".").split(".")) + b"\0"


def _query(questions: list) -> bytes:
    body = b"".join(_qname(n) + struct.pack("!HH", t, 1) for n, t in questions)
    return struct.pack("!6H", 0, 0, len(questions), 0, 0, 0) + body


def _read_name(buf: bytes, off: int) -> tuple:
    labels, end, hops = [], None, 0
    while True:
        if off >= len(buf):
            raise ValueError("name past end")
        n = buf[off]
        if n == 0:
            off += 1
            break
        if n & 0xC0 == 0xC0:
            if off + 1 >= len(buf) or hops > 32:
                raise ValueError("bad pointer")
            if end is None:
                end = off + 2
            off = ((n & 0x3F) << 8) | buf[off + 1]; hops += 1
            continue
        labels.append(buf[off + 1: off + 1 + n].decode("utf-8", "replace")); off += 1 + n
    return ".".join(labels), (end if end is not None else off)


def parse(buf: bytes) -> list:
    """Response packet → [(type, name, value)]. Unknown types are skipped. A broken packet raises ValueError."""
    if len(buf) < 12:
        raise ValueError("short")
    qd, an, ns, ar = struct.unpack("!4H", buf[4:12])
    off = 12
    for _ in range(qd):
        _, off = _read_name(buf, off); off += 4
    out = []
    for _ in range(an + ns + ar):
        name, off = _read_name(buf, off)
        if off + 10 > len(buf):
            raise ValueError("rr header past end")
        typ, _cls, _ttl, rdlen = struct.unpack("!HHIH", buf[off: off + 10]); off += 10
        rd, rdoff = buf[off: off + rdlen], off; off += rdlen
        if typ == T_PTR:
            out.append(("PTR", name, _read_name(buf, rdoff)[0]))
        elif typ == T_SRV and rdlen >= 6:
            port = struct.unpack("!H", rd[4:6])[0]
            out.append(("SRV", name, (port, _read_name(buf, rdoff + 6)[0])))
        elif typ == T_TXT:
            txt, i = {}, 0
            while i < len(rd):
                n = rd[i]; s = rd[i + 1: i + 1 + n].decode("utf-8", "replace"); i += 1 + n
                if s:
                    k, _, v = s.partition("="); txt[k] = v
            out.append(("TXT", name, txt))
        elif typ == T_A and rdlen == 4:
            out.append(("A", name, socket.inet_ntoa(rd)))
        elif typ == T_AAAA and rdlen == 16:
            out.append(("AAAA", name, socket.inet_ntop(socket.AF_INET6, rd)))
    return out


def _addr_rank(ip: str) -> tuple:
    """Connection address priority: plain IPv4 < plain IPv6 < link-local · docker < loopback."""
    import ipaddress
    try:
        a = ipaddress.ip_address(ip.split("%")[0])
    except ValueError:
        return (3, ip)
    if a.is_loopback:
        return (3, ip)
    if a.is_link_local or (a.version == 4 and a in ipaddress.ip_network("172.17.0.0/16")):
        return (2, ip)
    return (0 if a.version == 4 else 1, ip)


def _open_socket():
    """Binds 5353 shared and joins the group — answers come by multicast, so they are received even if a firewall blocks ephemeral-port unicast.
    (Even if avahi or a browser already uses 5353, SO_REUSEADDR/REUSEPORT lets it receive alongside.) Otherwise falls back to an ephemeral port (legacy unicast)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if hasattr(socket, "SO_REUSEPORT"):
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        except OSError:
            pass
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
    try:
        s.bind(("", MDNS[1]))
        s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, struct.pack("4s4s", socket.inet_aton(MDNS[0]), socket.inet_aton("0.0.0.0")))
        return s
    except OSError:
        s.close()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
    s.bind(("", 0))
    return s


def discover(timeout: float = 2.5) -> list:
    """List of _efantas._tcp advertisements on the LAN. Each entry: instance, host, addresses, port, txt, contract_ok, connect."""
    sock = _open_socket()
    ptr, srv, txt, addr, seen_from = set(), {}, {}, {}, {}
    asked_detail, asked_addr = set(), set()
    deadline = time.monotonic() + timeout
    sock.sendto(_query([(SERVICE, T_PTR)]), MDNS)
    next_resend = time.monotonic() + 0.8
    try:
        while True:
            now = time.monotonic()
            if now >= deadline:
                break
            if now >= next_resend:                             # send the first query once more — in case of packet loss
                sock.sendto(_query([(SERVICE, T_PTR)]), MDNS); next_resend = deadline + 1
            r, _, _ = select.select([sock], [], [], min(0.2, deadline - now))
            if not r:
                continue
            try:
                data, src = sock.recvfrom(9000)
                recs = parse(data)
            except (OSError, ValueError):
                continue
            for kind, name, val in recs:
                if kind in ("SRV", "TXT"):
                    seen_from.setdefault(name, src[0])                 # the address that actually sent the advertisement — the most trustworthy connection address
                if kind == "PTR" and name.lower() == SERVICE:
                    ptr.add(val)
                elif kind == "SRV":
                    srv[name] = val
                elif kind == "TXT":
                    txt[name] = val
                elif kind in ("A", "AAAA"):
                    addr.setdefault(name.lower(), set()).add(val)
            need = [(i, t) for i in ptr for t in (T_SRV, T_TXT) if i not in asked_detail and (i not in srv or i not in txt)]
            if need:
                sock.sendto(_query(need), MDNS); asked_detail.update(i for i, _ in need)
            hosts = [(s[1], T_A) for s in srv.values() if s[1].lower() not in addr and s[1] not in asked_addr]
            if hosts:
                sock.sendto(_query(hosts), MDNS); asked_addr.update(h for h, _ in hosts)
    finally:
        sock.close()
    out = []
    for inst in sorted(ptr):
        port, host = srv.get(inst, (None, None))
        t = txt.get(inst, {})
        ips = sorted(addr.get((host or "").lower(), set()), key=_addr_rank)
        src = seen_from.get(inst)
        if src and _addr_rank(src)[0] == 0:
            ips = [src] + [i for i in ips if i != src]
        sp = t.get("ssh_port") or (str(port) if port else "22")
        out.append({"instance": inst, "host": host, "addresses": ips, "port": port, "txt": t,
                    "contract_ok": t.get("v") == CONTRACT_VERSION, "role": t.get("role"), "kind": t.get("kind"),
                    "connect": ({"method": "ssh", "host": ips[0] if ips else host, "port": int(sp) if sp.isdigit() else 22,
                                 "runner_dir": t.get("runner_dir") or "~/projects/Efantas/jetson_alpha", "user": None,
                                 "note": i18n.t("efantas_discover.discover.ssh_note")} if t.get("access") == "ssh" else None)})
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--timeout", type=float, default=2.5)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    found = discover(a.timeout)
    if a.json:
        print(json.dumps({"service": SERVICE, "devices": found}, ensure_ascii=False))
    else:
        for d in found:
            print(f"{d['instance']}  {','.join(d['addresses']) or d['host']}:{d['port']}  {d['txt'].get('kind')} {d['txt'].get('model')} "
                  f"runner={d['txt'].get('runner')} l4t={d['txt'].get('l4t')} v={d['txt'].get('v')}")
        if not found:
            print("(None — no device is advertising, or multicast cannot reach it)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
