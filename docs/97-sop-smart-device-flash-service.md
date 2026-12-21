# 97 — SOP: Smart-device flash service (detect → classify → flash)

A Kubernetes service that watches the LAN for new smart devices, identifies
what they are, and drives the process of moving them onto open-source
firmware. It is the operational companion to the roster in
[`09-hardware-inventory.md`](09-hardware-inventory.md) and the per-chip
procedure in [`96-sop-device-flash.md`](96-sop-device-flash.md).

Research basis: [`reports/smart-devices-flash-research.md`](../reports/smart-devices-flash-research.md).

## Why human-in-the-loop (read this first)

Fully-automatic flashing is **not** safe or possible, for two hard reasons:

1. **Serial flashing needs hands.** ESP32-C3 / BK7231 / Realtek devices from
   2022+ have no OTA exploit path — they must be opened and wired to a
   USB-UART adapter. No service can do that for you.
2. **OTA flashing needs the device in pairing mode, and a wrong target bricks
   it.** tuya-convert / tuya-cloudcutter only work while the device is running
   its provisioning AP, and flashing the wrong board definition can hard-brick
   a BK7231T (no ROM recovery).

So the service automates everything that *can* be automated — discovery,
fingerprinting, classification, queueing, and (for approved OTA jobs) running
the flash tool — and stops at the point where a human must confirm the device
is in pairing mode and which firmware it should get.

## Architecture

```
                    ┌─────────────────────────────────────────────┐
                    │  tools/flasher pod (hostNetwork: true)      │
  LAN 192.168.1.0/24│                                             │
 ├──────────────────►  scan (every 15 min)                        │
 │  ICMP sweep      │    → ARP + `ip neigh` (MAC/OUI)             │
 │  mDNS            │    → avahi-browse (hostnames + service type)│
 │  HTTP banners    │    → port probes (80/8080/8000/4001)        │
                    │  classify  → match against kb.json          │
                    │  queue     → OTA-capable new devices → job  │
                    │  HTTP API  → /inventory /jobs /scan /flash  │
                    └───────────────┬─────────────────────────────┘
                                    │ PVC (longhorn) : state/
                                    │   inventory.json, jobs.json
                                    ▼
                    operator approves a job (CLI --yes or POST confirm=true)
                                    │
                                    ▼
                    tuya-convert / tuya-cloudcutter runs the OTA flash
```

- **Code:** `services/flasher/flasher.py` (stdlib-only, like
  `bin/cluster-healthcheck.py`).
- **Knowledge base:** `services/flasher/kb.json` — device signatures
  (OUI / mDNS name / HTTP banner) → flash method + target firmware + risk.
  Mounted into the pod as the `flasher-kb` ConfigMap so you can tune it
  without rebuilding the image.
- **Image:** `services/flasher/Dockerfile` → `docker.io/smidget2k4/flasher`.
  Base `python:3.12-slim` + `iputils-ping` + `avahi-utils` + `iproute2`.
- **Manifests:** `kubernetes/apps/tools/flasher/` (Flux Kustomization
  `flasher`, namespace `tools`, hostNetwork pod, Longhorn PVC for state).
- **Local use:** `task flasher:scan / list / flash / serve / build-image`.

## Detection & classification

Each scan (default every 15 min, `FLASH_SCAN_INTERVAL`) walks the CIDR
(`FLASH_SCAN_CIDR`, default `192.168.1.0/24`):

1. **ICMP sweep** to find live hosts.
2. **MAC/OUI** from `/proc/net/arp` (fallback `ip -brief neigh`).
3. **mDNS** via `avahi-browse -a -t --resolve` (hostname + service type).
4. **HTTP banner** probes on 80/8080/8000/4001.

The classifier matches each host against `kb.json` families (first match
wins) and records: family, matched signature, whether it's flashable, the
flash method, target firmware, risk, and the SOP section to follow.
Infrastructure OUIs (`ignore_ouis`: TP-Link, Raspberry Pi, NVIDIA, Apple,
HDHomeRun) are marked `ignored` so they never clutter the queue.

New devices with an OTA flash path are added to the **job queue**
(`state/jobs.json`) with status `queued`.

## Flashing a queued device

OTA jobs only. From the cluster or a workstation with the flash tool installed:

```sh
# 1. put the device into AP/pairing mode (SOP 96 §3 — button sequence or
#    rapid power-cycles until it blinks slowly). It drops off the LAN.
# 2. approve the job:
task flasher:flash DEVICE=<dev-id>            # CLI (passes --yes)
# or, against the in-cluster API:
curl -X POST http://flasher.tools:8686/flash \
     -H 'Content-Type: application/json' \
     -d '{"device":"<dev-id>","confirm":true}'
# 3. the service runs tuya-convert / tuya-cloudcutter, captures the result
#    into jobs.json, and marks the job flashed/failed.
```

The service **refuses** to flash without an explicit confirmation
(`--yes` / `confirm:true` / `FLASH_AUTO_APPROVE=1`), because it cannot verify
the device is actually in pairing mode from the network — a device in AP mode
is no longer reachable at its LAN IP. It also warns (but proceeds) if the
device is still answering on the LAN, since that usually means it is *not* in
pairing mode and the flash tool will abort on its own.

Serial-only devices (ESP32-C3, patched Beken/Realtek, 2024+ BK7238) are never
queued for automatic flashing — the classification tells you to follow
[`96-sop-device-flash.md`](96-sop-device-flash.md) §4 by hand.

## Devices that are not flash targets

- **Already open** (ESPHome/Tasmota/MQTT): classified `none`, no action.
- **Govee** (H5083/H5086…): `manual-only` — no known open-firmware path.
  Cloud-free control comes from Govee's **LAN API** instead: toggle *LAN
  Control* in the Govee Home app and use homebridge-govee's LAN mode
  (see [`09-hardware-inventory.md`](09-hardware-inventory.md) note ²).
- **Infrastructure** (routers, Pis, NAS, TVs, Apple): `ignored`.

## Operating notes

- **State** persists on the `flasher-state` PVC (Longhorn). `inventory.json`
  is the running roster; `jobs.json` is the flash queue. Both are safe to
  delete to force a re-discovery.
- **Adding a device family:** edit `services/flasher/kb.json` (and the
  `flasher-kb` ConfigMap, or just rebuild the image — the ConfigMap is the
  quick path). Families are matched in order; put specific families first.
- **Image build:** `task flasher:build-image` then push to
  `docker.io/smidget2k4/flasher`. The pod uses `imagePullPolicy: IfNotPresent`
  with the `latest` tag — bump the tag in `deployment.yaml` when you want a
  pinned rollout.
- **OTA tooling in the pod:** the base image does **not** bundle
  tuya-convert/tuya-cloudcutter (they pull heavy deps). Either add them to the
  Dockerfile, or run the approved flash from a workstation that has them and
  let the service track the job state. Detection/classification/queueing work
  fully in-pod regardless.
- **Security:** the pod is `hostNetwork: true` (required for LAN scanning) and
  the API has no auth — it is ClusterIP-only and should not be exposed via
  ingress. The flash endpoint is gated by explicit confirmation, not by
  network secrecy.

## Related

- Roster + per-device notes: [`09-hardware-inventory.md`](09-hardware-inventory.md)
- Per-chip flash procedure: [`96-sop-device-flash.md`](96-sop-device-flash.md)
- Tool landscape research: [`reports/smart-devices-flash-research.md`](../reports/smart-devices-flash-research.md)
- LAN scanner (report-only sibling): `bin/lan-scan.py`, `task inventory:scan`
