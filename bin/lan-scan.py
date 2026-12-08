#!/usr/bin/env python3
"""LAN device scanner: ICMP sweep + ARP table + OUI map -> reports/.

Stdlib-only (matches bin/cluster-healthcheck.py). Run from any host on the
target subnet (needs root or CAP_NET_RAW-free ICMP: unprivileged ping is fine).

Usage:
  ./bin/lan-scan.py                      # scan 192.168.1.0/24 (or --cidr)
  ./bin/lan-scan.py --cidr 192.168.1.0/24 --out reports/
"""
import argparse
import concurrent.futures as cf
import datetime as dt
import json
import os
import shutil
import socket
import subprocess
import sys

# Small vendor map for home-relevant OUIs; unknown prefixes are reported raw.
OUI_VENDORS = {
    "bc2411": "Raspberry Pi",
    "d4a651": "Tuya Smart",
    "84e342": "Tuya Smart",
    "2cf05d": "NVIDIA (Jetson)",
    "b0a7b9": "TP-Link",
    "c4f7c1": "Apple",
    "acbcb5": "Apple",
    "e072a1": "Apple",
    "c6af94": "Apple",
    "7cf666": "Apple",
    "1e998c": "Apple",
}

KNOWN_ROLE = {
    "192.168.1.1": "router (TP-Link)",
    "192.168.1.20": "k3s master",
    "192.168.1.21": "k3s worker",
    "192.168.1.22": "k8s-gateway",
    "192.168.1.30": "TrueNAS",
}


def ping(ip):
    try:
        r = subprocess.run(
            ["ping", "-c", "1", "-W", "1", "-q", ip],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3,
        )
        return r.returncode == 0
    except Exception:
        return False


def arp_table(path=None):
    """Completed ARP entries from /proc/net/arp or a captured copy.

    Some environments (containers without CAP_NET_RAW) only keep ARP entries
    briefly; on those, capture `cat /proc/net/arp` on a host that just ran a
    ping sweep and pass it via --arp-file.
    """
    src = path if path else "/proc/net/arp"
    out = {}
    try:
        for line in open(src).read().splitlines()[1:]:
            p = line.split()
            if len(p) >= 4 and p[3] == "0x2":  # 0x2 = completed entry
                out[p[0]] = p[1]
    except OSError:
        print(f"note: could not read {src}; trying `ip neigh` (or pass --arp-file)",
              file=sys.stderr)
    if out:
        return out
    # Fallback: `ip -brief neigh` (some environments don't surface completed
    # entries via /proc/net/arp even though the neighbor cache is populated).
    try:
        r = subprocess.run(["ip", "-brief", "neigh", "show"],
                           capture_output=True, text=True, timeout=5)
        # <ip> [iface] <mac> [state...]
        for line in r.stdout.splitlines():
            p = line.split()
            if not p:
                continue
            mac = next((x for x in p if ":" in x and "-" not in x), None)
            if mac and "." in p[0]:
                out[p[0]] = mac
    except Exception:
        pass
    return out


def vendor(mac):
    if not mac:
        return ""
    p = mac.replace(":", "")[:6]
    return OUI_VENDORS.get(p, "")


def mdns_hosts(timeout=12):
    if not shutil.which("avahi-browse"):
        return {}
    out = {}
    try:
        r = subprocess.run(
            ["avahi-browse", "-a", "-t", "--resolve"],
            capture_output=True, text=True, timeout=timeout,
        )
        # + iface proto NAME.TYPE.DOMAIN IPADDR
        for line in r.stdout.splitlines():
            parts = line.split(None, 6)
            if line.startswith("+") and len(parts) >= 6:
                fqdn, addr = parts[4], parts[5]
                out.setdefault(addr, set()).add(fqdn.split(".")[0])
    except Exception:
        pass
    return {k: sorted(v) for k, v in out.items()}


def hosts(cidr):
    base, bits = cidr.split("/")
    a, b, c = base.split(".")[:3]
    n = 2 ** (32 - int(bits))
    start = int(ip_to_int(base))
    return [int_to_ip(start + i) for i in range(1, n - 1)]


def ip_to_int(ip):
    a, b, c, d = (int(x) for x in ip.split("."))
    return ((a << 24) | (b << 16) | (c << 8) | d) & 0xFFFFFFFF


def int_to_ip(n):
    return ".".join(str((n >> s) & 255) for s in (24, 16, 8, 0))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cidr", default="192.168.1.0/24")
    ap.add_argument("--arp-file", help="captured /proc/net/arp (for ARP-poor containers)")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "..", "reports"))
    args = ap.parse_args()

    ips = hosts(args.cidr)
    print(f"pinging {len(ips)} hosts in {args.cidr} ...")
    up = {}
    with cf.ThreadPoolExecutor(max_workers=64) as ex:
        for ip, ok in zip(ips, ex.map(ping, ips)):
            if ok:
                up[ip] = True

    print("arp table (completed entries) ...")
    arp = arp_table(args.arp_file) if args.arp_file else arp_table()
    mdns = mdns_hosts()

    rows = []
    for ip in sorted(up, key=ip_to_int):
        mac = arp.get(ip, "")
        rows.append({
            "ip": ip,
            "mac": mac,
            "vendor": vendor(mac),
            "role": KNOWN_ROLE.get(ip, ""),
            "mdns": mdns.get(ip, []),
        })

    date = dt.date.today().isoformat()
    os.makedirs(args.out, exist_ok=True)
    jp = os.path.join(args.out, f"{date}_lan-scan.json")
    with open(jp, "w") as f:
        json.dump({"cidr": args.cidr, "scanned_at": dt.datetime.now().isoformat(),
                   "hosts": rows}, f, indent=2)

    mp = os.path.join(args.out, f"{date}_lan-scan.md")
    with open(mp, "w") as f:
        f.write(f"# LAN scan — {date} ({args.cidr})\n\n")
        f.write(f"Hosts up: {len(rows)}\n\n")
        f.write("| IP | MAC | Vendor | Known role | mDNS names |\n|---|---|---|---|---|\n")
        for r in rows:
            f.write(f"| {r['ip']} | {r['mac'] or '—'} | {r['vendor'] or '—'} "
                    f"| {r['role'] or '—'} | {', '.join(r['mdns']) or '—'} |\n")
        flag = [r for r in rows if r["vendor"] in ("Tuya Smart",) or not r["role"]]
        f.write("\n## Unaccounted / Tuya hosts (cross-check docs/09-hardware-inventory.md)\n\n")
        for r in flag:
            f.write(f"- {r['ip']} {r['mac'] or ''} {r['vendor'] or ''}\n".rstrip() + "\n")

    print(f"wrote {jp}\nwrote {mp}")


if __name__ == "__main__":
    main()
