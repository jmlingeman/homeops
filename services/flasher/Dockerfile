# flasher — smart-device detect/classify/flash service image.
# Base: python slim + the two LAN tools the scanner shells out to
# (iputils-ping for the ICMP sweep, avahi-utils for avahi-browse/mDNS).
FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends iputils-ping avahi-utils iproute2 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY flasher.py /app/flasher.py
RUN chmod +x /app/flasher.py

# State (inventory.json / jobs.json) lives on a PVC mounted at /state.
ENV FLASH_STATE_DIR=/state \
    FLASH_KB=/kb/kb.json \
    PYTHONUNBUFFERED=1

VOLUME /state
EXPOSE 8686

# Service mode: HTTP API + periodic LAN scan. Override via env/args in the
# Deployment (FLASH_SCAN_CIDR / FLASH_SCAN_INTERVAL are read by the entrypoint
# below). Flashing itself is NEVER automatic — see docs/97.
ENTRYPOINT ["/bin/sh", "-c", "exec python3 /app/flasher.py serve --port 8686 --scan-cidr ${FLASH_SCAN_CIDR:-192.168.1.0/24} --scan-interval ${FLASH_SCAN_INTERVAL:-900}"]
