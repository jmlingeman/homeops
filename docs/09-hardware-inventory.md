# 09 — Hardware / Smart Device Inventory

Living inventory of smart-home devices on the `192.168.1.0/24` LAN (TP-Link
router at `.1` is the DHCP server; TrueNAS does not run DHCP).

> Companion docs: [`09` is this roster](09-hardware-inventory.md), the
> flashing procedure is [`96-sop-device-flash.md`](96-sop-device-flash.md),
> and the research behind the flash decision matrix is
> [`reports/smart-devices-flash-research.md`](../reports/smart-devices-flash-research.md).

## How this list is kept current

- `bin/lan-scan.py` (planned, see below) sweeps the subnet and cross-checks
  OUIs against a small built-in vendor map. Run after adding/removing gear;
  diffs are logged in `reports/`.
- The **Smart Life app** is the authoritative list of Tuya-cloud devices
  (a passive LAN sweep misses powered-off gear — Tuya devices advertise
  nothing on mDNS/HTTP while joined).
- Hostnames/MACs are re-verified on every scan; IP columns are the last
  observed value (gear uses dynamic DHCP unless a reservation exists).

## Smart devices (flash-target roster)

| ID | Name (Smart Life) | Type | MAC | Last IP | Chip/module (to confirm) | Firmware state | Location |
|----|-------------------|------|-----|---------|--------------------------|----------------|----------|
| td-1 | _(unknown — plug or lamp)_ | Tuya, older (~2019–21) | `d4:a6:51:e4:a2:1c` (Tuya OUI) | 192.168.1.142 | ? | Tuya cloud | ? |
| td-2 | _(unknown — plug or lamp)_ | Tuya, older (~2019–21) | `84:e3:42:66:4a:70` (Tuya OUI) | 192.168.1.223 | ? | Tuya cloud | ? |
| td-3 | _(unknown — plug or lamp)_ | Tuya, older (~2019–21) | `84:e3:42:6f:82:eb` (Tuya OUI) | 192.168.1.148 | ? | Tuya cloud | ? |
| ef-1 | "Espressif" (router/app listing) | Plug or lamp, recent (~2023+) | `4a:e9:d5:59:50:4c` (private/random MAC) | 192.168.1.110 | presumed ESP32-C3/C5/C8 or Beken — **still on Tuya cloud**¹ | ? |
| ef-2 | "Espressif" (router/app listing) | Plug or lamp, recent (~2023+) | `d6:02:53:51:eb:12` (private/random MAC) | 192.168.1.124 | presumed ESP32-C3/C5/C8 or Beken — **still on Tuya cloud**¹ | ? |
| gv-1 | Govee Smart Plug H5083 | WiFi plug (~2021, FCC 2AQA6-H5083, Intellirocks) | not observed on LAN scan (2026-12-11) | — | ? | **Homebridge (Govee cloud)** — flash-skip: no known open-firmware path; goal is cloud-free local control (Govee LAN API)² | ? |

¹ Verified 2026-12-08: no `_esphome._tcp`/`_tasmota-*`/`_mqtt._tcp` mDNS
records on the LAN and no HTTP UIs on these hosts → they are **not** yet on
open firmware; "Espressif" is the router's best-guess vendor label. Both
still live in the Smart Life app.

² Govee H5083 (user-confirmed 2026-12-11): WiFi model, currently controlled
via Homebridge through Govee's cloud. Plan: cloud-free local control via
Govee's LAN API — enable **LAN Control** in the Govee Home app for this
device and use homebridge-govee's LAN mode (multicast discovery :4001,
commands :4003, no credentials). LAN support for H5083 is marked "unknown"
in the plugin's supported-devices table, so verify on first try. Flashing is
not attempted (no community open-firmware path for this model).

Roster facts (user-confirmed 2026-12-08): **5 devices total** — 3 older
Tuya + 2 recent "Espressif"; kinds are **smart plugs and lamps/bulbs**; goal
is all of them off the Tuya cloud.

### Open questions (fill during first physical handling)

- [ ] Smart Life device names for all five (reveals Tuya product line / era)
- [ ] Physical location of each device (needed: wall-mounted vs plug = serial access feasibility)
- [ ] Chip ID: label under the shell, or teardown photo (ESP8266EX vs ESP32-C3/C5/C8 decides the flash path)
- [ ] Bulb type: tunable-white bulbs often carry non-ESP MCUs (e.g. Silan) — not flashable; check before planning

## Non-flash network gear (context only)

| IP | MAC | What |
|----|-----|------|
| 192.168.1.1 | `b0:a7:b9:…` | TP-Link router (DHCP server) |
| 192.168.1.2 | `d8:43:ae:…` | documented in `06-networking.md` |
| 192.168.1.3 | `2c:f0:5d:…` (NVIDIA) | Jetson |
| 192.168.1.10 | Pi | scully / Mac mini |
| 192.168.1.20/.21 | Pi | k3s master / worker |
| 192.168.1.22 | Pi | k8s-gateway |
| 192.168.1.30 | Pi | TrueNAS |
| 192.168.1.188 | `00:18:dd:…` (Apple) | HDHomeRun tuner (HTTP UI at :80) |
| 192.168.1.211 | Pi | 403 on :80 (Gitea instance) |
| 192.168.1.135/.142*/.195/.198/.218/.245 | Apple OUIs | iPads/HomePods/Mac (see mDNS) |

`*` .142 appears in both tables because its MAC is a registered Tuya OUI.

## Tooling plan (to build)

1. **`bin/lan-scan.py`** — stdlib-only (matches `bin/cluster-healthcheck.py`):
   ICMP sweep + `/proc/net/arp` + `avahi-browse -a` (when available) + OUI map
   → `reports/YYYY-MM-DD_lan-scan.{md,json}`. Diff against this doc's roster.
2. **`bin/tuya-flash/`** (after research lands) — per-device recipe runner:
   - `ap-mode <id>`: encodes the power-cycle sequence to drop the device into
     AP mode (device-type specific)
   - `flash <id>`: runs the chosen path (tuya-convert / tuya2mijia / esptool
     over the USB-UART harness) from the decision matrix
   - post-flash: verify new firmware answers, re-pair to home stack
3. **`.taskfiles/Inventory/`** — `task inventory:scan`, `task flash:run <id>`.
4. Hardware kit: USB-C → UART adapter (CP2102 or CH340) + header wire set
   for TX/RX/GND on modules; a bench power supply for wall switches.
