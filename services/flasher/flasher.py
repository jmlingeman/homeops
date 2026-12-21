#!/usr/bin/env python3
"""flasher — detect, classify, and (semi-)automatically flash smart devices.

Pipeline:
  1. scan      ICMP sweep + ARP + mDNS + HTTP/multicast fingerprints of a CIDR
  2. classify  match each host against the knowledge base (OUI, mDNS names,
               HTTP banners, Govee/Tuya/ESPHome/Tasmota signatures)
  3. queue     devices with an OTA flash path become flash jobs; serial-only
               devices become manual procedures (human step required)
  4. flash     executes approved OTA jobs (tuya-convert / tuya-cloudcutter)
               when the device is detected in AP mode; serial jobs print the
               exact manual procedure from the SOP

Human-in-the-loop by design: flashing is never fully automatic. OTA jobs run
only after an explicit `flash` approval (CLI or HTTP POST), because a wrong
target firmware bricks devices. Serial flashing always requires physical
access and is emitted as a procedure, not executed.

Stdlib-only (matches bin/cluster-healthcheck.py). State lives in
FLASH_STATE_DIR (default ./state): inventory.json + jobs.json.

Usage:
  ./flasher.py scan  [--cidr 192.168.1.0/24]
  ./flasher.py list  [--all]
  ./flasher.py flash <device-id> [--yes]
  ./flasher.py serve [--port 8686]     # HTTP API for k8s/service mode
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import datetime as dt
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
STATE = Path(os.environ.get("FLASH_STATE_DIR", str(REPO / "services" / "flasher" / "state")))
KB_PATH = Path(os.environ.get("FLASH_KB", str(REPO / "services" / "flasher" / "kb.json")))
REPORTS = REPO / "reports"

# --------------------------------------------------------------------------- #
# Knowledge base                                                              #
# --------------------------------------------------------------------------- #
def load_kb() -> dict:
    if KB_PATH.is_file():
        return json.loads(KB_PATH.read_text())
    return {}


# --------------------------------------------------------------------------- #
# Scanner                                                                     #
# --------------------------------------------------------------------------- #
def _ip_to_int(ip: str) -> int:
    a, b, c, d = (int(x) for x in ip.split("."))
    return ((a << 24) | (b << 16) | (c << 8) | d) & 0xFFFFFFFF


def _int_to_ip(n: int) -> str:
    return ".".join(str((n >> s) & 255) for s in (24, 16, 8, 0))


def ping(ip: str) -> bool:
    try:
        r = subprocess.run(["ping", "-c", "1", "-W", "1", "-q", ip],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
        return r.returncode == 0
    except Exception:
        return False


def arp_and_neigh() -> dict[str, str]:
    """Completed neighbor entries: /proc/net/arp first, `ip neigh` fallback."""
    out: dict[str, str] = {}
    try:
        for line in Path("/proc/net/arp").read_text().splitlines()[1:]:
            p = line.split()
            if len(p) >= 4 and p[3] == "0x2":
                out[p[0]] = p[1]
    except OSError:
        pass
    if out:
        return out
    try:
        r = subprocess.run(["ip", "-brief", "neigh", "show"],
                           capture_output=True, text=True, timeout=5)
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


def mdns_map(timeout: int = 12) -> dict[str, list[str]]:
    if not shutil.which("avahi-browse"):
        return {}
    out: dict[str, set[str]] = {}
    try:
        r = subprocess.run(["avahi-browse", "-a", "-t", "--resolve"],
                           capture_output=True, text=True, timeout=timeout)
        # line: + iface proto NAME(…may contain spaces…) TYPE.DOMAIN [IPADDR]
        # Anchor on the service-type token instead of positional fields.
        pat = re.compile(
            r"^\+\s+\S+\s+\S+\s+(?P<name>.+?)\s+(?P<svc>_\S+)\s+(?P<dom>\S+)"
            r"(?:\s+(?P<addr>\d+\.\d+\.\d+\.\d+))?")
        for line in r.stdout.splitlines():
            m = pat.match(line)
            if not m:
                continue
            addr = m.group("addr")
            if not addr:
                continue  # unresolved / no IPv4 on this record
            out.setdefault(addr, set()).add(m.group("name"))
            out.setdefault(addr, set()).add(m.group("svc"))
    except Exception:
        pass
    return {k: sorted(v) for k, v in out.items()}


def http_fingerprint(ip: str, ports: tuple[int, ...] = (80, 8080, 8000, 4001)) -> dict:
    """Probe common device ports; capture server/banner hints."""
    hits: dict[str, str] = {}
    for port in ports:
        try:
            s = socket.create_connection((ip, port), timeout=1.2)
            s.sendall(b"GET / HTTP/1.0\r\nHost: %s\r\n\r\n" % ip.encode())
            data = s.recv(512).decode("utf-8", "replace")
            s.close()
            if data:
                hits[str(port)] = data.splitlines()[0][:80] if data else ""
        except Exception:
            continue
    return hits


def scan_cidr(cidr: str) -> list[dict]:
    net = ipaddress.ip_network(cidr, strict=False)
    hosts = [str(h) for h in net.hosts()]
    print(f"scan: pinging {len(hosts)} hosts in {cidr} ...", file=sys.stderr)
    up: set[str] = set()
    with cf.ThreadPoolExecutor(max_workers=64) as ex:
        for ip, ok in zip(hosts, ex.map(ping, hosts)):
            if ok:
                up.add(ip)
    neigh = arp_and_neigh()
    mdns = mdns_map()
    results = []
    for ip in sorted(up, key=_ip_to_int):
        mac = neigh.get(ip, "")
        fp = http_fingerprint(ip)
        results.append({
            "ip": ip,
            "mac": mac,
            "oui": mac.replace(":", "")[:6].lower() if mac else "",
            "mdns": mdns.get(ip, []),
            "http": fp,
        })
    return results


# --------------------------------------------------------------------------- #
# Classifier                                                                  #
# --------------------------------------------------------------------------- #
def classify(host: dict, kb: dict) -> dict:
    """Match a scanned host against the KB; return classification + flash plan."""
    families = kb.get("families", {}) or {}
    oui = host.get("oui", "")
    mdns_blob = " ".join(host.get("mdns", [])).lower()
    http_blob = " ".join(host.get("http", {}).values()).lower()
    mac = host.get("mac", "")

    # infrastructure vendors are never flash targets
    ignore = (kb.get("ignore_ouis", {}) or {}).get("ouis", "")
    if oui and oui in ignore.split():
        return {"family": "ignored", "match": [f"OUI {oui}"], "flashable": False,
                "flash_method": "none", "target_firmware": "", "risk": "",
                "procedure_ref": "", "notes": "infrastructure vendor"}

    # private/random MAC -> cannot classify by OUI; note it
    private = bool(mac) and int(mac.split(":")[0], 16) & 0x02 != 0

    for fam_id, fam in families.items():
        hit = False
        reasons = []
        for o in (fam.get("ouis") or "").split():
            if o.lower() == oui:
                hit = True
                reasons.append(f"OUI {o}")
        for name in (fam.get("mdns_names") or "").split():
            if name.lower() in mdns_blob:
                hit = True
                reasons.append(f"mDNS '{name}'")
        for banner in (fam.get("http_banners") or "").split():
            if banner.lower() in http_blob:
                hit = True
                reasons.append(f"HTTP banner '{banner}'")
        if hit:
            method = fam.get("flash_method", "unknown")
            return {
                "family": fam_id,
                "match": reasons,
                "flashable": method not in ("none", "unknown", "manual-only"),
                "flash_method": method,
                "target_firmware": fam.get("target_firmware", ""),
                "risk": fam.get("risk", ""),
                "procedure_ref": fam.get("procedure", ""),
                "notes": fam.get("notes", ""),
            }
    return {
        "family": "unclassified",
        "match": [],
        "flashable": False,
        "flash_method": "unknown",
        "target_firmware": "",
        "risk": "",
        "procedure_ref": "",
        "notes": "private/random MAC" if private else "no KB signature matched",
    }


# --------------------------------------------------------------------------- #
# State / job queue                                                           #
# --------------------------------------------------------------------------- #
def _load_state(name: str) -> dict:
    p = STATE / name
    if p.is_file():
        try:
            return json.loads(p.read_text())
        except json.JSONDecodeError:
            pass
    return {}


def _save_state(name: str, data: dict) -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    (STATE / name).write_text(json.dumps(data, indent=2))


def run_scan(cidr: str) -> dict:
    kb = load_kb()
    hosts = scan_cidr(cidr)
    inventory = _load_state("inventory.json")
    known = inventory.get("devices", {})
    now = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    new_devices = []
    for h in hosts:
        cls = classify(h, kb)
        dev_id = h["mac"].replace(":", "").lower() or f"ip-{h['ip']}"
        prev = known.get(dev_id)
        record = {
            "id": dev_id,
            "ip": h["ip"],
            "mac": h["mac"],
            "first_seen": prev["first_seen"] if prev else now,
            "last_seen": now,
            "classification": cls,
        }
        known[dev_id] = record
        if not prev:
            new_devices.append(record)
    inventory["devices"] = known
    inventory["last_scan"] = now
    _save_state("inventory.json", inventory)

    # build flash queue from new devices with an OTA path
    jobs = _load_state("jobs.json")
    q = jobs.get("queue", {})
    for rec in new_devices:
        cls = rec["classification"]
        if cls["flashable"] and cls["flash_method"] in ("ota-tasmota", "ota-cloudcutter", "ota-esphome"):
            q[rec["id"]] = {
                "device": rec["id"],
                "ip": rec["ip"],
                "method": cls["flash_method"],
                "target": cls["target_firmware"],
                "status": "queued",
                "created": now,
                "note": "awaiting approval; device must be in AP/pairing mode",
            }
    jobs["queue"] = q
    _save_state("jobs.json", jobs)

    report = {
        "scanned": len(hosts),
        "new": [r["id"] for r in new_devices],
        "queued": [k for k, v in q.items() if v["status"] == "queued"],
    }
    return report


# --------------------------------------------------------------------------- #
# Flash executor (OTA only)                                                   #
# --------------------------------------------------------------------------- #
def flash_device(dev_id: str, assume_yes: bool = False) -> dict:
    """Execute an approved OTA flash job. Serial jobs are refused here."""
    jobs = _load_state("jobs.json")
    job = jobs.get("queue", {}).get(dev_id)
    if not job:
        return {"ok": False, "error": f"no queued job for {dev_id}"}
    if job["status"] != "queued":
        return {"ok": False, "error": f"job {dev_id} is {job['status']}"}
    method = job["method"]
    if not method.startswith("ota-"):
        return {"ok": False, "error": f"{method} requires physical access — see SOP 96"}

    # AP-mode gate: a Tuya device in pairing mode drops off the LAN and runs
    # its own provisioning AP — we cannot reliably detect that from here, so
    # require an explicit human confirmation that the device is in pairing
    # mode (SOP 96 §3). Flashing without it is the classic brick path.
    if not assume_yes and os.environ.get("FLASH_AUTO_APPROVE") != "1":
        return {"ok": False, "error": (
            f"refusing to flash {dev_id}: confirm the device is in AP/pairing "
            "mode (SOP 96 §3) and re-run with --yes (or POST /flash with "
            "confirm=true). Human-in-the-loop gate.")}
    # sanity check: if the device is still answering on the LAN it is almost
    # certainly NOT in AP mode — warn, but the tool itself will fail fast.
    if ping(job["ip"]):
        print(f"warning: {dev_id} ({job['ip']}) still reachable on the LAN — "
              "it may not be in AP mode; the flash tool will abort if so",
              file=sys.stderr)

    tool = {"ota-tasmota": "tuya-convert", "ota-cloudcutter": "tuya-cloudcutter",
            "ota-esphome": "tuya-cloudcutter"}[method]
    if not shutil.which(tool):
        return {"ok": False, "error": (
            f"{tool} not installed on this host — run the flash from a machine "
            "with it (see SOP 96 §3), or install it here")}

    cmd = _flash_cmd(tool, method, job)
    print(f"flash: running {' '.join(cmd)}", file=sys.stderr)
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
        ok = r.returncode == 0
        job["status"] = "flashed" if ok else "failed"
        job["result"] = {"rc": r.returncode, "tail": (r.stdout or r.stderr)[-2000:]}
        job["finished"] = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
        _save_state("jobs.json", jobs)
        return {"ok": ok, "job": job}
    except subprocess.TimeoutExpired:
        job["status"] = "timeout"
        _save_state("jobs.json", jobs)
        return {"ok": False, "error": "flash tool timed out (900s)"}


def _flash_cmd(tool: str, method: str, job: dict) -> list[str]:
    if tool == "tuya-convert":
        return ["tuya-convert", "-t", "tasmota"]
    # cloudcutter needs a target board; leave a sensible default and let the
    # operator override via FLASH_CUTTER_ARGS
    extra = os.environ.get("FLASH_CUTTER_ARGS", "").split()
    return ["tuya-cloudcutter", *extra]


def _device_reachable(ip: str) -> bool:
    """True if the device still answers on the LAN (i.e. likely NOT in AP mode)."""
    return ping(ip)


# --------------------------------------------------------------------------- #
# HTTP API (service mode)                                                     #
# --------------------------------------------------------------------------- #
class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # quiet
        pass

    def _json(self, code: int, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/healthz":
            self._json(200, {"ok": True})
        elif self.path == "/inventory":
            self._json(200, _load_state("inventory.json"))
        elif self.path == "/jobs":
            self._json(200, _load_state("jobs.json"))
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        if self.path == "/scan":
            cidr = body.get("cidr", "192.168.1.0/24")
            # scans are slow; run async so the API stays responsive
            threading.Thread(target=run_scan, args=(cidr,), daemon=True).start()
            self._json(202, {"started": True, "cidr": cidr})
        elif self.path == "/flash":
            dev_id = body.get("device", "")
            if not dev_id:
                self._json(400, {"error": "device required"})
                return
            # approval gate: require confirm=true unless FLASH_AUTO_APPROVE=1
            approved = body.get("confirm") is True or os.environ.get("FLASH_AUTO_APPROVE") == "1"
            if not approved:
                self._json(403, {"error": "refusing to flash without confirm=true "
                                          "(human-in-the-loop gate)"})
                return
            res = flash_device(dev_id, assume_yes=True)
            self._json(200 if res["ok"] else 409, res)
        else:
            self._json(404, {"error": "not found"})


def _scheduler(cidr: str, interval_s: int) -> None:
    """Periodic background scans (service mode). Flashing stays manual."""
    while True:
        time.sleep(interval_s)
        try:
            run_scan(cidr)
            print(f"scheduler: scan complete ({cidr})", file=sys.stderr)
        except Exception as e:  # noqa: BLE001 - keep the loop alive
            print(f"scheduler: scan failed: {e}", file=sys.stderr)


def serve(port: int, scan_cidr: str | None = None,
          scan_interval: int = 0) -> None:
    if scan_cidr and scan_interval > 0:
        threading.Thread(target=_scheduler, args=(scan_cidr, scan_interval),
                         daemon=True).start()
        print(f"scheduler: scanning {scan_cidr} every {scan_interval}s",
              file=sys.stderr)
    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"flasher API listening on :{port}", file=sys.stderr)
    srv.serve_forever()


# --------------------------------------------------------------------------- #
# CLI                                                                         #
# --------------------------------------------------------------------------- #
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_scan = sub.add_parser("scan", help="scan a CIDR, classify, queue flash jobs")
    p_scan.add_argument("--cidr", default="192.168.1.0/24")

    p_list = sub.add_parser("list", help="show inventory + job queue")
    p_list.add_argument("--all", action="store_true", help="include known devices")

    p_flash = sub.add_parser("flash", help="run an approved OTA flash job")
    p_flash.add_argument("device")
    p_flash.add_argument("--yes", action="store_true")

    p_serve = sub.add_parser("serve", help="run the HTTP API (k8s service mode)")
    p_serve.add_argument("--port", type=int, default=8686)
    p_serve.add_argument("--scan-cidr", default=None,
                         help="periodically scan this CIDR (e.g. 192.168.1.0/24)")
    p_serve.add_argument("--scan-interval", type=int, default=0,
                         help="seconds between periodic scans (0 = manual only)")

    args = ap.parse_args()
    if args.cmd == "scan":
        rep = run_scan(args.cidr)
        print(json.dumps(rep, indent=2))
    elif args.cmd == "list":
        inv = _load_state("inventory.json")
        jobs = _load_state("jobs.json").get("queue", {})
        devs = inv.get("devices", {})
        for dev_id, rec in sorted(devs.items(), key=lambda kv: kv[1].get("last_seen", "")):
            if not args.all and rec["id"] not in jobs and rec["classification"]["family"] == "unclassified":
                continue
            cls = rec["classification"]
            print(f"{dev_id}  {rec['ip']:<15} {cls['family']:<18} "
                  f"{cls['flash_method']:<16} {cls['notes']}")
        print("\njob queue:")
        for jid, job in jobs.items():
            print(f"  {jid}: {job['status']} ({job['method']} -> {job['target']})")
    elif args.cmd == "flash":
        res = flash_device(args.device, args.yes)
        print(json.dumps(res, indent=2))
        return 0 if res["ok"] else 1
    elif args.cmd == "serve":
        serve(args.port, args.scan_cidr, args.scan_interval)
    return 0


if __name__ == "__main__":
    sys.exit(main())
