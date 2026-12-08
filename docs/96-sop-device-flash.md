# 96 — SOP: Flash Tuya smart devices to open-source firmware

Procedure for converting the devices in [`09-hardware-inventory.md`](09-hardware-inventory.md)
off Tuya's cloud onto ESPHome / Tasmota / LibreTiny. Research basis (with
citations and per-chip decision matrix):
[`reports/smart-devices-flash-research.md`](../reports/smart-devices-flash-research.md).

## 0. Golden rules

1. **Identify the chip before touching a tool.** The chip decides everything
   (see §2 decision table). Sources, in order: label under the shell,
   teardown photo, or detection (`esptool --before default-reset`,
   `ltchiptool` auto-detect over UART).
2. **One device at a time**, bench setup, mains de-energized for wall units
   (non-contact voltage tester before opening anything).
3. **Record each device's UUID/AuthKey** (visible via Tuya developer portal
   API or tyutool read) *before* flashing — it's the only way back to Tuya.
4. Keep the original TuyaOS firmware file saved (Tuya's official
   firmware-download endpoint; tyutool "download firmware") — regret-case
   recovery = flash it back + re-authorize with the saved UUID/AuthKey.
5. Update the inventory row (firmware state, chip, location) in the same
   sitting; the roster is the source of truth.

## 1. Kit (buy once)

| Item | For | Notes |
|---|---|---|
| USB-UART adapter ×2: one **FT232RL**, one CP2102/CH340 | all serial paths | FT232RL for Beken (adapter regulator is flaky — LibreTiny docs) |
| Bench 3.3 V supply (or 1117 regulator on breadboard) | Beken/Realtek serial | required — adapter alone is often insufficient |
| Dupont wire set (TX/RX/GND/CEN/BOOT) | harness | |
| Soldering iron + fine tips | wall switches without pads | harness on module pads if no solder points |
| Non-contact voltage tester, small screwdrivers | wall switches | safety |
| Any laptop/PC on the LAN | OTA paths | tuya-convert / cloudcutter run fine from Linux/macOS |

## 2. Choose the path (per device)

| Device (from inventory) | Era | Presumed silicon | Path | Tool → target |
|---|---|---|---|---|
| td-1/2/3 (Tuya MAC) | ~2019–21 | PSK-01 ESP8266 **or** BK7231N/ESP32 classic | try OTA first, serial fallback | tuya-convert (only if PSK-01) → Tasmota; else cloudcutter → OpenBeken/LibreTiny; else serial esptool/ltchiptool |
| ef-1/ef-2 (private MAC) | ~2023+ | ESP32-C3/C5/C8 **or** BK7238/RTL8720DN | **serial only** | esptool → ESPHome (ESP); tyutool/ltchiptool → LibreTiny/OpenBeken (Beken/Realtek); UnTuyaOS3 only if the exact device is on its wiki |

OTA pre-check (both td-* and ef-*): check the device's firmware version in
the Smart Life app and look it up in the
[cloudcutter Known-Patched-Firmware wiki](https://github.com/tuya-cloudcutter/tuya-cloudcutter/wiki/Known-Patched-Firmware).
Patched → straight to serial. Unpatched Beken/Realtek → cloudcutter OTA.

## 3. OTA procedure (tuya-convert / tuya-cloudcutter)

1. Put device in AP/pairing mode:
   - plug/switch: long-press button until fast blink → release → long-press
     until slow blink (brand cadence varies; check manual)
   - bulb/lamp: rapid power off/on cycles (typically 4–6×) until slow blink;
     fast blink = 3 more cycles
2. Run the tool on a host in the same LAN/Wi-Fi:
   ```sh
   # tuya-convert (PSK-01 ESP8266/ESP32-classic only)
   sudo python3 -m tuya_convert -t tasmota
   # tuya-cloudcutter (Beken/Realtek, unpatched firmware)
   sudo ./tuya_cloudcutter -d 40 -t 180 -s <target> -b <board>
   ```
3. Tool captures UUID/AuthKey → injects a tiny kickstart → device OTAs the
   full firmware (Tasmota or LibreTiny) → rejoin Wi-Fi, verify the new UI
   (Tasmota :80 / ESPHome :80 / LibreTiny :80) answers.
4. Failed exploit leaves the device unmodified — just retry or move to serial.

## 4. Serial procedure

1. Open the device (wall switch: remove from wall, de-energize first).
2. Wire to the module UART pads:
   - **ESP32-C3/C5/C8:** TX↔RX, RX↔TX, GND; pull **GPIO8 (C3) / GPIO0 (classic)** to GND and pulse EN → download mode; any CP2102/CH340 works at 3.3 V
   - **BK7231N/T (Beken):** UART1 (TX1/GPIO11, RX1/GPIO10) + CEN; **external 3.3 V required**; FT232RL preferred
   - **RTL8720CF (Realtek):** UART2 (TX2/PA16, RX2/PA15), PA00→3.3 V, CEN = reset; external 3.3 V
3. Flash:
   ```sh
   esptool.py --chip esp32c3 --before no-reset --baud 921600 write_flash 0x0 esp32c3_esphome.bin
   # or GUI: ltchiptool / tyutool → pick board def → write OpenBeken/LibreTiny/ESPHome
   ```
4. Remove strapping jumpers, restore mains/power, verify boot + UI.

## 5. Post-flash integration

- **Target choice:** ESPHome (mainstream, best for plugs/lamps → MQTT into the
  HA/MQTT stack) or Tasmota (self-contained, no broker). If no MQTT broker
  exists yet, either add one (GitOps: `kubernetes/apps/<ns>/`) or choose
  Tasmota to keep footprint zero.
- Re-pair into the controlling app/dashboard; remove the device from the
  Smart Life app (it will stop reporting).
- Static IP / DHCP reservation per device in the TP-Link router.
- Mark `Firmware state` in `docs/09-hardware-inventory.md`
  (e.g. `ESPHome 2026.x / esp32c3`).

## 6. Rollback & bricking

| Situation | Recovery |
|---|---|
| Want Tuya back | tyutool: flash saved original TuyaOS fw + re-authorize with recorded UUID/AuthKey |
| Failed serial write (ESP32, BK7231N, RTL8720CF) | ROM bootloader intact → just re-enter download mode and rewrite |
| Corrupted BK7231T bootloader (rare, no ROM) | SPI flasher recovery (BK7231_SPI_Flasher + flashrom) — this is why Beken-T gets the FT232RL + bench supply |
| Secure-boot eFuse on a C3 (very rare in Tuya gear) | esptool locked out; JTAG or replace — record as dead-on-arrival for open firmware |

## 7. Bulbs caveat

Tunable-white bulbs frequently carry a proprietary logic MCU behind the
Wi-Fi chip — flashing only gets you the radio, not the light control.
**Check the model first** (teardown photo → report §4.3 / community DBs).
Not flashable? Fallback: keep Tuya + LocalTuya (LAN protocol) or
tuya2matter (Matter bridge) — local control without losing the cloud.
