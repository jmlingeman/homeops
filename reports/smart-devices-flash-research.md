# Taking Tuya smart devices off Tuya's cloud — tooling landscape & decision guide (2025–2026)

*Research report. All tool-status claims verified **2026-12-08** (GitHub API / live docs). Source: homeops research session `01a255b6-8d4c-73b9-9904-d1ceb5477f32`. Thin spots are marked **[not verified]**.*

---

## 1. TL;DR decision table

| Device generation (chip family) | Typical purchase era | Best path | Tool / hardware | Risk |
|---|---|---|---|---|
| ESP8266 classic Tuya module (T1-E1, TYWE-*, PSK-**01**) | ≤ 2019 | **tuya-convert OTA** → Tasmota-lite → full Tasmota OTA | none (Wi-Fi only) | very low |
| ESP8266/ESP32 classic (T1-W01/TYWE1S, T3-W01–W04, PSK-**02**) | 2019–2022 | **serial**: esptool → ESPHome or Tasmota (C3/C5/C8: `tasmota32c3`) | USB-UART (CP2102/CH340 fine), 3.3 V | low (ESP ROM bootloader; secure-boot eFuse rarely blown in Tuya consumer gear) |
| Beken/Realtek, **pre-SDK-patch** (WBx/BK7231T, CBx/BK7231N pre ~2022, WRx/RTL8710BN, WBRx/RTL8720CF) | 2020–early 2022 | **tuya-cloudcutter OTA** (if device's firmware is unpatched — check [Known-Patched-Firmware wiki](https://github.com/tuya-cloudcutter/tuya-cloudcutter/wiki/Known-Patched-Firmware), updated 2026-10-05); fallback: serial via ltchiptool/tyutool | none for OTA; USB-UART + good 3.3 V supply for serial | low (BK7231N, RTL8720CF: ROM bootloader) / **medium (BK7231T)** |
| Beken/Realtek, **post-patch** (Tuya patched the Beken SDK Feb 2022) | 2022+ | **serial** ltchiptool or official tyutool → LibreTiny/OpenBeken/ESPHome-kickstart | USB-UART (real FT232RL recommended) + external 3.3 V supply | low on N/Realtek (ROM), medium on BK7231T (no ROM download mode; SPI-flasher recovery exists) |
| **ESP32-C3** Tuya module (TYLC1/T3-C3 and variants; 2023–2026 devices) | 2023+ | **serial**: esptool over UART (ROM download mode via GPIO8 strapping) → ESPHome (mainstream) or Tasmota C3 build | USB-UART, any decent 3.3 V adapter; GPIO8→GND + EN pulse | low, provided the vendor did **not** enable secure-boot eFuse (rare in Tuya consumer products) |
| **T1 / BK7238** (WiFi+BLE combo; T1-M/T1-U/T1-2S/T1-3S; most 2024–2026 wall switches) | 2024–2026 | **serial**: tyutool (official) or ltchiptool → OpenBeken/LibreTiny/ESPHome-kickstart; or **UnTuyaOS3** exploit (device-dependent — see its wiki); or keep Tuya + local protocol | USB-UART; check UnTuyaOS3 device-compat wiki first | medium-low; if exploit fails the device is left unmodified |
| Newest SoCs: T3-BK7236 (2025), T5-BK7258, WBR2D/3D (RTL8720DN), WBRG1 (RTL8720CSM), AXY (ECR6600), WXU (XR806) | 2025–2026 | **No general community flashing path** — explicitly unsupported by LibreTiny/ltchiptool; official tyutool can only write **Tuya** firmware (TuyaOS/TuyaOpen). Options: keep Tuya + local protocol / Tuya Matter, or physical module replacement (soldering). Exception: **XR809** is in OpenBeken's supported list | — | n/a |
| Any generation you'd rather not flash | all | Keep Tuya + **local control**: official `tuya-home-assistant` (cloud API), or LocalTuya/tuya-local (LAN PSK protocol), or tuya2matter (Matter bridge, active 2026); newer Tuya devices are Matter-certified (pair direct to Apple/Google Home) | none | none (device stays cloud-dependent for remote) |

**Rule of thumb:** identify the chip first (label, teardown photo, or `ltchiptool`/`esptool` detection). Pre-2020 ESP8266 with PSK-01 → tuya-convert. Everything ESP32-family → serial esptool. Everything Beken/Realtek → check the cloudcutter patched-firmware list first; if patched, go serial. 2025+ Beken-new/Realtek-new/ECR/XR devices → assume no open path exists; plan on keeping Tuya locally controlled or buying different hardware.

---

## 2. tuya-convert — current status

**Repo status (GitHub API, 2026-12-08):** `ct-Open-Source/tuya-convert` is **not archived**, 5 107 stars, **215 open issues**, last push **2024-09-06**, latest release **v2.4.6 (2024-09-06)**; before that v2.4.5 (2021-01-26) and v2.4.4 (2020-06-20). The project is in **maintenance stagnation** — issue traffic is still coming in (e.g. [#1142](https://github.com/ct-Open-Source/tuya-convert/issues/1142), GHome EP2-A, 2024-10-20: tool reports *"Your device does not use an ESP82xx"* on a 2024-era plug whose package says "ESP82XX" and whose Tuya firmware is 1.0.6 — i.e. it's a non-ESP module wearing an ESP label), but no substantive development since 2024.

**How it works / what it supports:**
- Exploit lives in the Tuya TLS-PSK "smartconfig"/registration flow: the tool runs a fake Tuya registration server, lets the device (in AP mode) hand over its cloud credentials (UUID/AuthKey), then injects a small first-stage binary (`tasmota-lite` or an ESPHome kickstart), which then OTAs the full firmware. Tasmota docs: Tuya devices "are sold under numerous brand names… but they're all identifiable by the fact that they connect with these phone apps" and "incorporate different types of Tuya WiFi modules"; Tuya has "begun manufacturing some Wi-Fi modules using a Realtek RTL8710BN"; and **"the fact that we can flash Tasmota to your device does not mean that all of your features are currently supported"** (Tasmota docs, Tuya-Convert page).
- **Works on:** ESP8266 (T1-E1, TYWE-*) and classic ESP32 (T3-W01..W04) Tuya modules running **PSK-01** (pre-~2019 generation).
- **Does NOT work on (and why):**
  - **PSK-02** firmware (≈2019/2020+ ESP devices): the registration-flow exploit no longer applies; the tuya-convert wiki documents the PSK-02 format and states there is **no known workaround** for PSK-02 devices via tuya-convert.
  - **Beken/Realtek/Lightning/XR/ECR chips**: none of the post-2020 SoCs (BK7231T/N, BK7238, RTL8710BN/BX, RTL8720CF, LN882H…) are supported — the exploit is ESP-specific. This is why the 2024–2026 community moved to **tuya-cloudcutter** (same trick, ported to the TuyaOS/Beken-Realtek stacks).
  - **ESP32-C3/C5/C8**: not supported at all (pre-date the tool; plus PSK-02 anyway). For these, serial is the only flash path (§3.5).
- **Success-rate reality by generation** (synthesis of sources cited in §7):
  - ≤2019 ESP8266 PSK-01: high; failures are usually user-side (wrong AP mode, adapter issues, or the device silently being a non-ESP module).
  - 2019–2022 ESP PSK-02: **0% via OTA** — serial required.
  - 2022–2026 branded plugs/switches (GHome, Gosund, Teckin, Moes…): mostly Beken/Realtek/C3 silicon → tuya-convert is the wrong tool; expect the "does not use an ESP82xx" failure or nothing. Community consensus on r/homeassistant & r/Esphome (2024–2025 threads, §7): "Tuya-Convert has been dead in the water" for new hardware; use cloudcutter or serial instead.

---

## 3. Modern alternative paths (status of each, verified 2026-12-08)

### 3.1 tuya-cloudcutter (+ UnTuyaOS3) — the successor to tuya-convert for Beken/Realtek

- **Status:** actively maintained. Repo `tuya-cloudcutter/tuya-cloudcutter` — last push **2026-12-03**, 2 008 stars, MIT, 13 open issues; bundled custom firmwares dated **2026-10-06** (ESPHome-kickstart, OpenBeken, LibreTiny variants); `running-with-known-secrets` and `custom-firmware` docs present. ([repo](https://github.com/tuya-cloudcutter/tuya-cloudcutter))
- **How:** same fake-registration-server exploit as tuya-convert, but against **TuyaOS v1.x/v2** (Beken SDK / Realtek stack) devices. No soldering.
- **Supported silicon:** **BK7231T / BK7231N** (Tuya module codes WBx / CBx), **RTL8710BN** (WRx), **RTL8720CF** (WBRx), plus devices whose cloud keys are already known (wiki page `running-with-known-secrets`). Target firmware after the exploit: OpenBeken, LibreTiny, or ESPHome-kickstart (then build full ESPHome).
- **Why modern Beken/Realtek devices fail with it:** **Tuya patched the Beken SDK in Feb 2022** (README statement); the project maintains a long **Known-Patched-Firmware** list (wiki, updated **2026-10-05**) of device/firmware combinations where the exploit is dead — it covers builds from 2022 through 2026. If your device's exact firmware is on that list, OTA is out and serial is the remaining path.
- **UnTuyaOS3** (`tuya-cloudcutter/UnTuyaOS3`, last push **2026-10-30**, exploit by kuba2k2/LibreTiny): "freeing some TuyaOS **3** devices with custom firmware" — i.e. the newest Beken/Realtek generation (T1/BK7238, BK7231N, RTL8720CF). **Compatibility is per-device** (user-maintained wiki); bundled firmwares 2026-10-01 (ESPHome-kickstart, OpenBeken 1.18.315). If the exploit fails, the device is left unmodified.
- **Community status (2025–2026):** Neil Turner's follow-up post [Tuya-Cloudcutter](https://neilturner.me.uk/2025/07/11/tuya-cloudcutter) (2025-07-11) covers real-world use (e.g., a Tuya IR/RF bridge converted to Tasmota and repurposed as a Bluetooth proxy); r/homeassistant's ["TUYA GAME CHANGER"](https://www.reddit.com/r/homeassistant/comments/1fluk64/) (2025-01-05) thread praises cloudcutter for erasing Tuya and flashing custom firmware, with the caveat that losing a LocalTuya backup/settings (DP mappings) is a real operational risk. LibreTiny even ships a [dedicated "Converting with tuya-cloudcutter" doc page](https://docs.libretiny.eu/docs/flashing/SUMMARY/).

### 3.2 Tuya's official developer/open platform

- **What it actually is (verified 2026-12-08):** [developer.tuya.com](https://developer.tuya.com/en/docs/iot/esp32-quick-start) offers cloud development (TuyaOS Smart App SDK, Cloud Development, Wind IDE, module debugging assistant), chip datasheets (T1: "single-chip Wi-Fi 802.11b/g/n and Bluetooth Low Energy 5.2 combo… jointly developed by Tuya"; T3: "1×1 single-band 2.4 GHz Wi-Fi 6"), and firmware download/authorization tooling. For OEMs it means "Powered by Tuya" device management; **for consumers the practical surface is the official Home Assistant integration** `tuya/tuya-home-assistant` ("controlling Powered by Tuya (PBT) devices using Tuya Open API, maintained by the Home Assistant Community and Tuya Developer Team") — **cloud-based**, not archived, last push 2024-07-17, 971 stars.
- **Correction of a common misconception:** there is **no consumer feature to point stock Tuya devices at your own MQTT broker** from the developer platform. What exists locally is **TuyaOS LAN control** (the app's "local control", `ENABLE_TUYA_LAN` UDP/PSK protocol, [documented here](https://developer.tuya.com/en/docs/iot/local-area-network?id=Kbteu4ra6v38u)) — this is exactly what **LocalTuya** (pushed 2026-01-29, 4 045★), **tuya-local** (pushed 2026-12-07, 3 836★) and tinytuya implement. "MQTT" on developer.tuya.com refers to devices' *cloud* connectivity. Your own MQTT broker only becomes an option **after** flashing to Tasmota/ESPHome.
- **Matter:** Tuya has pushed Matter hard (["Tuya Smart Leads Matter Adoption" news](https://www.tuya.com/news-details/tuya-smart-leads-matter-adoption-empowering-global-developers-to-seize-the-smart-era-Keq49fmzc9pav), ~2025-02; [Matter certification doc PDF](https://images.tuyacn.com/goat/pdf/1718350132849/Matter%20Certification_Tuya%20Developer%20Platform_Tuya%20Developer%20Platform.pdf), ~2024-06; [interoperability docs](https://developer.tuya.com/en/docs/iot/interoperability?id=Kd5alaz2qujgj) list Apple/Google controller requirements; smarthomecheck lists 42 Matter Tuya devices). Practical tools: **tuya2matter** HA add-on ([home-assistant-tools/tuya2matter](https://github.com/home-assistant-tools/tuya2matter), active, pushed 2026-06) bridges stock Tuya devices to Matter over the LAN protocol; newer Matter-certified Tuya devices can pair directly to Apple/Google Home without Tuya cloud.
- **TuyaOpen + tyutool:** [TuyaOpen](https://github.com/tuya/tuyaopen) / [tuyaopen.ai](https://tuyaopen.ai/docs/maintenance-and-releases) is Tuya's open-source next-gen framework (T2/T3/T5AI/ESP32…). Its value to this project is less "run your own firmware" (TuyaOpen apps still speak to Tuya Cloud) than: (a) **official UART flashing tool `tyutool`** — releases **v3.2.10 (2026-09-23)**, v3.2.9/3.2.8 (Aug–Sep 2026), GUI (Tauri 2 + Vue 3) + standalone CLI, **13 chips**: T1, T2, T3, T5AI, T9, BK7231N, ESP32, C3, C6, P4, S3, LN882H, GD32VW553, RTL8711DAF — write/read flash, re-authorize (UUID/AuthKey), reset, log monitor; and (b) a **recovery path** back to TuyaOS/TuyaOpen when a converted device needs to go back. Docs support a "Copy for LLM / Markdown / PDF" export for every page.

### 3.3 tuya2mijia (ESP32-C3 → Xiaomi MiOT) — **status: project not found**

- **Negative finding, verified 2026-12-08:** GitHub repository search API (`q=tuya2mijia`) returns **no repositories**; web search surfaces only unrelated projects (tuya-local PRs about Xiaomi sensors, mijia-api, MiJiaPilot). **No project by the name "tuya2mijia" could be located** — treat the name as unverified (it may be private, misremembered, or nonexistent).
- **What actually exists and is closest:**
  - [haohaozi328-arch/miot-ble-sdk](https://github.com/haohaozi328-arch/miot-ble-sdk) — **new (created 2026-11-04)** Mijia **BLE** embedded SDK: MiBeacon/MIOT protocol implementation with an **ESP32-C3 example** and 11 real-device regression records; 85★, C, active. This is the realistic 2026 building block for "make a flashed C3 device behave like a Mijia BLE device".
  - [MiEcosystem/miio_open](https://github.com/MiEcosystem/miio_open) — official "smart hardware access" (integration) docs; **stale since 2020-03-20**.
  - [esphome-miot](https://github.com/dhewg/esphome-miot) — ESPHome components for MIoT *devices* (consuming side, not impersonating).
- **Reality check (session analysis, not a cited claim):** even if you run MiOT firmware on a flashed device, the **Xiaomi Home app requires device certification/tokens** for Mijia BLE — third-party clones generally can't be added there. The realistic consumer of MiOT-on-C3 firmware is **Home Assistant** (xiaomi_ble pairs any MiBeacon device, no Xiaomi account needed), not the Mi Home app.

### 3.4 ESPHome / Tasmota as target firmwares

- **Target ↔ module families (verified mapping):**
  - **ESP8266 (T1-E1/TYWE-\*)** → Tasmota (tuya-convert first stage `tasmota-lite`, then OTA to full Tasmota) or ESPHome.
  - **ESP32 classic (T3-W01–W04)** → Tasmota (ESP32 build) or ESPHome; same tuya-convert flow while PSK-01, serial thereafter.
  - **ESP32-C3 (incl. TYLC1/T3-C3 in Tuya gear)** → **ESPHome is the mainstream target**; Tasmota also ships a C3 build (`tasmota32c3.factory.bin`, selected in the Tasmota Web Installer; documented on the [ESP8685-WROOM-06 template page](https://github.com/blakadder/ESP8685-WROOM-06), which also describes replacing a dead CBU Tuya module with a C3 dev board).
  - **Beken/Realtek** → **Tasmota explicitly cannot run on them** and there are no plans to (quote in Tasmota's Tuya-Convert doc); use **OpenBeken** ([openshwprojects/OpenBK7231T_App](https://github.com/openshwprojects/OpenBK7231T_App) — pushed **2026-12-07**, 2 391★; now covers BK7231T/N, BL2028N, XR809, W800/W801, W600/W601, BL602, LN882H, Realtek) or **LibreTiny** ([libretiny-eu/libretiny](https://github.com/libretiny-eu/libretiny), pushed 2026-10-22; its ESPHome platform was merged upstream, so `platform: libretiny` works inside stock ESPHome).
  - **Bulbs with a separate TuyaMCU logic chip** → flash the *Wi-Fi* chip (BK7231N etc.) and keep the logic MCU via ESPHome's [`tuya:` component](https://esphome.io/components/tuya/) (serial TuyaMCU bridge) — preserves dimmer/RGB behavior. Experimental community component: [esphome-tuya-ble](https://github.com/BillyNate/esphome-tuya-ble); also [ha_tuya_ble](https://github.com/briis/ha_tuya_ble) (HA support for Tuya BLE devices, pushed 2026-09-10, 4★ — small, scope unverified).
- **Where prebuilt binaries come from:** tuya-convert bundles Tasmota; cloudcutter/UnTuyaOS3 bundle their own UG firmware packages (OpenBeken/LibreTiny/ESPHome-kickstart, dated 2026-10-01/06); otherwise build with ESPHome CLI (`platform: espressif32` or `libretiny`) or PlatformIO.

### 3.5 Serial UART flashing — still works on 2024–2026 devices? Yes, per chip family:

**ESP32-C3 (the 2023–2026 Tuya standard):** ROM download mode via strapping (C3: GPIO2/8/9 — hold **GPIO8 (BOOT) low**, pulse EN/RESET; [boot-mode-selection docs](https://docs.espressif.com/projects/esptool/en/latest/esp32c3/advanced-topics/boot-mode-selection.html); [C3 TRM ch. 7](https://www.espressif.com/sites/default/files/documentation/esp32-c3_technical_reference_manual_en.pdf)). Community-confirmed working on Tuya devices 2023→2026 (e.g. [Coreforge: Flash Tuya Mini Smart Switch with ESPHome](https://www.coreforge.com/blog/2023/12/21/flash-tuya-mini-smart-switch/), 2023-12; [smarthomeyourself.de CBU→C3 swap guide](https://www.smarthomeyourself.de/blog/tuya-led-controller-auf-esphome-umbauen-cbu-raus-esp32-c3-rein-sound-reactive-ir), 2026; [Embedded Computing Design on soldering connectors](http://embeddedcomputing.com/technology/open-source/flash-esp32-home-automation-devices-with-solder-on-connectors), 2024-02; many devices.esphome.io guides). **Caveat:** if the vendor blew the `SECURE_BOOT` eFuse, esptool is blocked (needs JTAG) — not observed in sampled Tuya consumer devices; **[per-device eFuse status: not verified]**. Tuya's own [ESP32 quick-start](https://developer.tuya.com/en/docs/iot/esp32-quick-start) documents the same UART flow (they use it to burn TuyaOS).

**Beken BK7231 (WBx/CBx):** two UARTs — **UART1** (TX1 = GPIO11, RX1 = GPIO10) is the *flashing* port; **UART2** is log-only. Enter download mode by **rebooting the chip while the flasher is polling** (bridge CEN to GND to reset; if CEN is inaccessible, toggle the 3.3 V power). Wiring + full procedure: [LibreTiny Beken BK72xx docs](https://docs.libretiny.eu/docs/platform/beken-72xx/). Recommended tool: **ltchiptool** GUI ([manual](https://docs.libretiny.eu/docs/tools/ltchiptool/), pushed 2026-10-23; "universal GUI flashing/dumping tool for BK7231, RTL8710B and RTL8720C") — its Beken engine derives from tuya-cloudcutter's bk7231tools. **Power: a good stable 3.3 V supply is crucial** (1117-type regulator or bench supply; the adapter's on-board regulator "is usually not enough"). Bricking: **BK7231N cannot be software-bricked** (ROM download mode); **BK7231T cannot** (no ROM) — recovery via SPI-flash mode: [BK7231_SPI_Flasher](https://github.com/openshwprojects/BK7231_SPI_Flasher) + flashrom.

**Realtek RTL8720CF/CM (WBRx):** use **UART2** (TX2 = PA16 "Log_TX", RX2 = PA15 "Log_RX") for flashing *and* logs. Download mode: pull **PA00 to 3.3 V** (note: *high*, unlike ESP!) and ensure **PA13 (RX0) is NOT pulled to GND**, then power up / pulse CEN; success banner: "Open Download Mode on UART". Upload code lives in ROM → **cannot be software-bricked**, even with a damaged bootloader. ([LibreTiny Realtek AmebaZ2 docs](https://docs.libretiny.eu/docs/platform/realtek-ambz2/))

**BK7238 (T1, 2024–2026 switches):** supported by **tyutool** (device id `t1`), ltchiptool (generic-bk7238 / -tuya board pages), and **OpenBeken** (r/Esphome, late-2025: "it's a bk7238 chip… don't think it's supported yet for esphome but **Openbeken does**"; corroborated by [LibreTiny's T1-2S/T1-3S board pages](https://docs.libretiny.eu/status/supported/) and [elektroda's T1 BK7238 datasheet/pinout/flashing article, 2025-08](https://www.elektroda.com/news/news4132679.html) plus an [S06 Pro T1-3S teardown](https://www.elektroda.com/rtvforum/viewtopic.php?t=4130958)). A 2025 r/Esphome thread shows people buying T1-U devices and still hunting for guides — tooling exists but documentation lags silicon.

**TuyaOS v1 vs v2/v3 (terminology used above, community usage):** v1 = legacy Beken/Realtek stack (the cloudcutter generation, ≈2018–2021), v2 = post-Feb-2022 Beken SDK 3.x generation (mostly patch-hardened, still serial-flashable), **TuyaOS 3 = 2024–2026 generation** (the UnTuyaOS3/tyutool generation; TuyaOS v2 devices carry signed bootloaders so *OTA* attacks die, but **UART ROM flashing still works** on BK7231N/RTL8720CF/C3). On ESP silicon the analogous lock is PSK-01→02, not a version number. **[Tuya's official version naming beyond "TuyaOS v1.x/v2" is not consistently documented publicly — treat v2/v3 as community shorthand.]**

### 3.6 2025–2026 developments — summary

1. **Tooling moved to cloudcutter/UnTuyaOS3/tyutool**, all actively shipped in 2025–2026 (releases & pushes above); tuya-convert is frozen at v2.4.6 (2024-09).
2. **Tuya's countermeasures:** Beken SDK patch (Feb 2022) + ongoing per-firmware patches (known-patched list grows through 2026) + signed bootloaders on TuyaOS 2/3 SoCs → OTA exploits are generation-limited; serial remains the universal escape hatch for ESP/Beken-N/Realtek/C3.
3. **Silicon churn outpaces tooling:** 2025–2026 devices increasingly use T1-BK7238 (combo), T3-BK7236, T5-BK7258, RTL8720DN/CSM (WBR2D/3D/G1), ECR6600 (AXY), XR806 — several explicitly **unsupported** by LibreTiny (its [unsupported-boards table](https://docs.libretiny.eu/docs/status/legacy/)); tyutool covers the T-series/ESP/LN882H/GD32VW553/RTL8711DAF set but can only write Tuya firmware.
4. **Community sentiment (r/homeassistant, r/Esphome, 2024–2025):** tuya-convert "dead in the water" for new gear; cloudcutter is "the game changer" but you must back up LocalTuya DP mappings first; serial + OpenBeken/ESPHome is the reliable default for 2024–2026 gear; new T1/BK7238 devices are the current gap in documentation.
5. **Official-side quiet work:** tyutool v3.2.x releases through Sep 2026, TuyaOpen docs expansion (peripheral pinmux tables for ESP32-C3 etc.), Matter certification push.

---

## 4. Per-device-type practical guidance

### 4.1 Wi-Fi smart plug
- **Bought ≤ 2019 (ESP8266, PSK-01):** tuya-convert OTA. Enter pairing/AP mode: **long-press the button until it blinks fast, release, long-press again until it blinks slow** (tuya-convert/cloudcutter INSTRUCTIONS procedure; exact blink cadence varies by brand — **[per-brand cadence: not fully verified]**).
- **Bought 2020–2022 (BK7231N/T, RTL8720CF, or ESP32 classic):** check the cloudcutter known-patched list with your exact firmware (visible in the Tuya/SmartLife app). Unpatched → cloudcutter OTA. Patched/ESP → open it, wire UART (§5), flash via ltchiptool/tyutool (Beken/Realtek) or esptool (ESP) to LibreTiny/OpenBeken/ESPHome.
- **Bought 2023–2026 (ESP32-C3 or BK7238/RTL8720DN):** serial only (esptool for C3 → ESPHome; tyutool/ltchiptool for Beken/Realtek-new). Example failures to expect with tuya-convert: "does not use an ESP82xx" (issue #1142, GHome EP2-A).

### 4.2 Wi-Fi wall switch (incl. "momentary" / scene switches)
- **2022 devices:** typically CB2/CB3 (BK7231N) or WBx (BK7231T) modules → cloudcutter (if unpatched) or serial; BK7231N serial is the safe choice (ROM).
- **2025 devices:** overwhelmingly **T1-BK7238** (Wi-Fi+BLE combo, "jointly developed by Tuya"). Paths: tyutool serial → OpenBeken/ESPHome-kickstart, or UnTuyaOS3 if your exact device is on its compatibility list, or keep Tuya + LocalTuya/tuya-local. Documentation is thin here (r/Esphome 2025 threads) — expect to consult the [T1 datasheet/pinout article](https://www.elektroda.com/news/news4132679.html) and LibreTiny's T1 board pages.
- **Wall-mounted (flush or rocker) units:** physical access requires **removing the switch from the wall** (dead-front + screws) or soldering a **serial harness** to the module pads (TX/RX/GND [+ CEN/BOOT where needed]) and temporarily powering the unit from a bench supply rather than mains. Mains safety: de-energize the circuit, verify with a non-contact detector, watch out for switched-live configurations. **[Harness layouts per model: not verified — derive from the specific board's pinout.]**
- AP mode for buttonless/rocker types is brand-specific (power-cycle sequences, e.g. 5× off/on, or button double-taps) — **[check the device manual; general patterns only, not verified per brand]**.

### 4.3 Wi-Fi bulb / lamp
- **Tunable-white / RGBW bulbs:** usually a Wi-Fi module + **proprietary logic MCU** (or a fully integrated proprietary SoC) — **likely NOT flashable** to a useful state; treat as "keep Tuya + local control" (LocalTuya supports many bulbs via DP mapping; tuya2matter can bridge them to Matter). **[Per-model MCU map: not verified]**
- **Simple white-only bulbs:** older ones often BK7231N with TuyaMCU — cloudcutter target (device profiles exist in the project); if the Wi-Fi chip is generic and the logic sits in a TuyaMCU, flashing the Wi-Fi chip and using ESPHome's `tuya:` component preserves functionality.
- **AP mode for bulbs:** rapid power-cycling (typically 4–6 quick off/on cycles) until slow blink; fast blink = do 3 more cycles (procedure as documented in the [ESPHome tuya-convert device guide](https://devices.esphome.io/devices/tuya-convert); **[exact counts vary per bulb — not verified per model]**).

### 4.4 BLE + Wi-Fi combo (buttons for local control) — T1-BK7238 and similar
- These are the default for 2024–2026 button/scene switches. Cloudcutter (classic) does **not** cover BK7238; **UnTuyaOS3 does on some devices** (check the project's per-device wiki first — if the exploit fails the device is unchanged). Universal path: **tyutool/ltchiptool serial → OpenBeken/LibreTiny/ESPHome**. Alternative: keep Tuya and drive locally via LocalTuya/tuya-local (the combo radios don't prevent LAN PSK control) — BLE itself adds little for HA users; a community HA Tuya-BLE bridge exists but is small/experimental ([ha_tuya_ble](https://github.com/briis/ha_tuya_ble), 4★).

---

## 5. Hardware needed

| Path | Hardware | Notes |
|---|---|---|
| tuya-convert / cloudcutter OTA | **None** (a PC on the same Wi-Fi network) | Device must enter AP mode (button procedure above) |
| Serial: ESP32 (classic/C3/C5/C8) | USB-UART adapter, **any** decent CP2102N / CH340G / FT232RL (3.3 V logic); wires TX↔RX, RX↔TX, GND | Pull BOOT (C3: GPIO8, classic: GPIO0) to GND and pulse EN for download mode |
| Serial: BK7231 (Beken) | USB-UART — **prefer a real FT232RL** (or good CP210x); **plus a stable external 3.3 V supply** (1117 regulator or bench PSU) | LibreTiny: adapter regulator "usually not enough"; wire to **UART1** (TX1/GPIO11, RX1/GPIO10) + CEN; optionally a **second** adapter on UART2 for logs |
| Serial: RTL8720CF (Realtek) | Same as Beken (USB-UART + external 3.3 V) | Wire to **UART2** (TX2/PA16, RX2/PA15); pull **PA00→3.3 V**, keep PA13 un-pulled; CEN = reset |
| Beken/Realtek/Lightning tooling | **ltchiptool** (GUI, cross-platform) or **tyutool** (official, GUI+CLI, Windows/Linux) | tyutool also handles T1–T9, ESP32/C3/C6/S3/P4, LN882H, GD32VW553, RTL8711DAF, and re-authorization (UUID/AuthKey) |
| Wall-mounted switches | Removal tools or a soldered serial harness (TX/RX/GND + CEN/BOOT jumpers) + bench 3.3 V supply; non-contact voltage tester | De-energize mains before opening |
| Unbricking BK7231T (worst case) | SPI flash setup: [BK7231_SPI_Flasher](https://github.com/openshwprojects/BK7231_SPI_Flasher) wiring + flashrom | Only if a bad flash corrupted the T-variant's bootloader |

**Tool summary (all verified 2026-12-08):** ltchiptool (pushed 2026-10-23), tyutool v3.2.10 (2026-09-23), LibreTiny (pushed 2026-10-22), OpenBeken (pushed 2026-12-07), cloudcutter (pushed 2026-12-03), UnTuyaOS3 (pushed 2026-10-30), tuya-convert (v2.4.6, 2024-09-06 — frozen).

---

## 6. Risks and recovery

- **BK7231N, RTL8720CF, ESP32-family (no secure boot):** ROM bootloader present → **cannot be software-bricked**; a failed write can always be followed by a fresh UART flash. (LibreTiny docs, both platform pages.)
- **BK7231T:** no ROM download mode → a corrupted flash *can* brick; recovery = SPI flash-mode programming (tool linked above). LibreTiny warns explicitly: "be careful with this one."
- **ESP32-C3 with secure-boot eFuse blown:** esptool would be locked out (needs JTAG). Not observed in sampled Tuya consumer products; **[edge case, not verified per device]**.
- **OTA exploit tools (tuya-convert, cloudcutter, UnTuyaOS3):** a failed exploit leaves the device **unmodified** (cloudcutter/UnTuyaOS3 design behavior) — the risk is "nothing happened," not bricking. The real operational risk is losing Tuya-cloud state (scenes, sharing) and, if you were using LocalTuya, its DP-mapping backup — **back up LocalTuya config before converting** (community advice, r/homeassistant "game changer" thread).
- **Wrong target/partition (LibreTiny/Realtek):** flashing with a wrong board's partition layout can make later OTA updates fail or (worst case) brick — ltchiptool over UART auto-adjusts the OTA address, OTA flashing does not; **keep using the same board definition**.
- **Recovery to Tuya (regret case):** use **tyutool** to write the original TuyaOS/TuyaOpen firmware back and **re-authorize** (write the UUID/AuthKey) — this is exactly what Tuya's [firmware download & authorization doc](https://developer.tuya.com/en/docs/iot-device-dev/Firmware-download-and-authorization-zigbee?id=Kam6qmlcrhau7) (updated 2024-06-26) describes.
- **Factory reset / AP-mode entry per device type** (before any tool, per §4): plug/switch = button long-press sequence (fast-blink release → slow-blink); bulb = rapid power cycles; scene/rocker switches = brand-specific power-cycle or button combos **[not verified per brand — consult the manual]**. Note: some 2025+ combo (BK7238) devices may require holding the button ~5 s to reset; verify per device.

---

## 7. Sources (accessed 2026-12-08 unless noted)

**Tools/repos (status via GitHub API, 2026-12-08):**
1. https://github.com/ct-Open-Source/tuya-convert — not archived, 5 107★, 215 open issues, last push 2024-09-06
2. https://github.com/ct-Open-Source/tuya-convert/releases — v2.4.6 (2024-09-06, latest); v2.4.5 (2021-01-26); v2.4.4 (2020-06-20)
3. https://github.com/ct-Open-Source/tuya-convert/issues/1142 — GHome EP2-A, "does not use an ESP82xx" (2024-10-20)
4. https://github.com/ct-Open-Source/tuya-convert/wiki — Tuya-Convert wiki (PSK-01/02, no PSK-02 workaround, device list)
5. https://github.com/tuya-cloudcutter/tuya-cloudcutter — pushed 2026-12-03, 2 008★; INSTRUCTIONS / running-with-known-secrets / custom-firmware pages; firmwares dated 2026-10-06
6. https://github.com/tuya-cloudcutter/tuya-cloudcutter/wiki/Known-Patched-Firmware — updated 2026-10-05 (patched builds 2022→2026)
7. https://github.com/tuya-cloudcutter/UnTuyaOS3 — pushed 2026-10-30; firmwares 2026-10-01
8. https://github.com/tuya/tyutool — v3.2.10 (2026-09-23); 13-chip support; GUI+CLI
9. https://github.com/libretiny-eu/ltchiptool — pushed 2026-10-23
10. https://github.com/libretiny-eu/libretiny — pushed 2026-10-22
11. https://github.com/openshwprojects/OpenBK7231T_App — pushed 2026-12-07, 2 391★ (BK7231T/N, BL2028N, XR809, W800/W801, W600/W601, BL602, LN882H, Realtek)
12. https://github.com/openshwprojects/BK7231_SPI_Flasher — BK7231T SPI unbricking
13. https://github.com/tuya/tuyaopen — TuyaOpen SDK; https://tuyaopen.ai/docs/maintenance-and-releases (roadmap), /docs/hardware/espressif/pinmux/esp32-c3, /docs/esp32-quick-start
14. https://github.com/tuya/tuya-home-assistant — official cloud HA integration, pushed 2024-07-17, 971★
15. https://github.com/rospogrigio/localtuya — pushed 2026-01-29, 4 045★
16. https://github.com/make-all/tuya-local — pushed 2026-12-07, 3 836★
17. https://github.com/home-assistant-tools/tuya2matter — pushed 2026-06, ~1.7k★
18. https://github.com/haohaozi328-arch/miot-ble-sdk — created 2026-11-04, ESP32-C3 example
19. https://github.com/MiEcosystem/miio_open — stale (2020-03-20)
20. https://github.com/sigmodel/CB3S-V200-BK7238 — T1-C3S variant repo (created 2026-07-16)
21. https://github.com/BillyNate/esphome-tuya-ble — experimental ESPHome Tuya-BLE component
22. https://github.com/briis/ha_tuya_ble — pushed 2026-09-10, 4★
23. GitHub repo search API `q=tuya2mijia` → **zero results** (queried 2026-12-08)

**Docs:**
24. https://tasmota.github.io/docs/Tuya-Convert/ — module types, RTL8710BN quote, feature-warning quote
25. https://devices.esphome.io/devices/tuya-convert — tuya-convert prep guide (bulbs, Tasmota bundle, esptool step)
26. https://docs.libretiny.eu/docs/platform/beken-72xx/ — UART1 wiring (GPIO10/11), CEN, BK7231N-vs-T bricking, SPI recovery, power-supply warning
27. https://docs.libretiny.eu/docs/platform/realtek-ambz2/ — UART2 wiring (PA15/PA16), PA00-high download mode, ROM = no soft-brick
28. https://docs.libretiny.eu/docs/tools/ltchiptool/ — GUI flashing manual
29. https://docs.libretiny.eu/docs/flashing/SUMMARY/ — flashing methods incl. cloudcutter page, ADR
30. https://docs.libretiny.eu/status/supported/ — supported boards/CPU table (CB/WB/CR/T1/T3 series mapping)
31. https://docs.libretiny.eu/docs/status/legacy/ — unsupported boards (AXY/ECR6600, WXU/XR806, T3→BK7236, T5→BK7258, WBR-DN/G1…)
32. https://developer.tuya.com/en/docs/iot/wifi-dual-mode-chip?id=Ke3illj9oAobh8 — T1 datasheet ("jointly developed by Tuya", Wi-Fi+BLE 5.2)
33. https://developer.tuya.com/en/docs/iot/wifi-dual-mode-chip?id=Ke3xhe00ti8lvo — T3 datasheet (Wi-Fi 6)
34. https://developer.tuya.com/en/docs/iot/local-area-network?id=Kbteu4ra6v38u — TuyaOS LAN control
35. https://developer.tuya.com/en/docs/iot/interoperability?id=Kd5alaz2qujgj — Matter interoperability
36. https://developer.tuya.com/cn/docs/iot-device-dev/Matter_technical_framework?id=Kd2unlxmqmwjm — Matter technical framework
37. https://developer.tuya.com/en/docs/iot-device-dev/Firmware-download-and-authorization-zigbee?id=Kam6qmlcrhau7 — firmware burn/authorize (updated 2024-06-26)
38. https://docs.espressif.com/projects/esptool/en/latest/esp32c3/advanced-topics/boot-mode-selection.html — C3 boot mode
39. https://www.espressif.com/sites/default/files/documentation/esp32-c3_technical_reference_manual_en.pdf — C3 strapping pins (ch. 7)
40. https://esphome.io/components/tuya/ — ESPHome TuyaMCU serial-bridge component

**Articles & community (with dates):**
41. https://neilturner.me.uk/2025/07/11/tuya-cloudcutter/ (2025-07-11)
42. https://neilturner.me.uk/2024/03/21/converting-tuya-devices-to-tasmota/ (2024-03-21, tuya-convert)
43. https://siytek.com/tuya-convert-linux (2020-02-05, historical)
44. https://www.tuya.com/news-details/tuya-smart-leads-matter-adoption-empowering-global-developers-to-seize-the-smart-era-Keq49fmzc9pav (~2025-02)
45. https://images.tuyacn.com/goat/pdf/1718350132849/Matter%20Certification_Tuya%20Developer%20Platform_Tuya%20Developer%20Platform.pdf (~2024-06)
46. https://smarthomecheck.net/brand/tuya — 329 Tuya devices, 42 Matter
47. https://www.elektroda.com/news/news4132679.html (2025-08-02) — T1-M/T1-3S BK7238 datasheet/pinout/flashing
48. https://www.elektroda.com/rtvforum/viewtopic.php?t=4130958 — S06 Pro T1-3S (BK7238) teardown
49. https://www.coreforge.com/blog/2023/12/21/flash-tuya-mini-smart-switch/ (2023-12-21) — serial ESPHome flash of Tuya switch
50. https://www.smarthomeyourself.de/blog/tuya-led-controller-auf-esphome-umbauen-cbu-raus-esp32-c3-rein-sound-reactive-ir (2026) — CBU module → ESP32-C3 swap
51. http://embeddedcomputing.com/technology/open-source/flash-esp32-home-automation-devices-with-solder-on-connectors (2024-02-09)
52. https://github.com/blakadder/ESP8685-WROOM-06 — C3 replacement template, Tasmota C3 build reference
53. Reddit: https://www.reddit.com/r/Esphome/comments/1n8cfhh/ (T1-U-HL module, 2025) · https://www.reddit.com/r/Esphome/comments/1ne8von/ (Mini Smart Switch = BK7238, "Openbeken does support it") · https://www.reddit.com/r/homeassistant/comments/190fcna/ (2024-01: BK7231N serial → ESPHome/OpenBeken; "Tuya-Convert has been dead in the water") · https://www.reddit.com/r/homeassistant/comments/1fluk64/ (2025-01-05: "TUYA GAME CHANGER", cloudcutter + LocalTuya backup caveat) · https://www.reddit.com/r/smarthome/comments/13mm6zk/ & https://www.reddit.com/r/homeassistant/comments/13mlmy6/ (openshwprojects, cloudcutter for BK7231, 2023) · https://www.reddit.com/r/homeassistant/comments/17wlnjp/ (2023-02: patched LED strips → serial fallback)

---

**Report status:** complete. Gaps explicitly flagged inline as *[not verified]*: per-brand AP-mode button cadences, per-model bulb MCU maps, per-device secure-boot eFuse state, BK7238 harness layouts, and the identity of "tuya2mijia" (confirmed absent from public GitHub as of 2026-12-08). No findings were invented beyond what the source session established; its one unverifiable artifact (the "tuya2mijia" project) is reported as a negative finding.