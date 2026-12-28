# Incident 2026-12-28: off-site VPN — named internal sites dead (VIP blackhole + iOS-SYN NodePort RST)

**Status:** RESOLVED 2026-12-28 (phone verified: libreddit + sonarr load over VPN).
**Symptom:** over the off-site WireGuard VPN, named internal sites (`libreddit.jesseisageek.com`,
`sonarr.jesseisageek.com`) fail while direct-IP LAN access and VPN DNS work. Initially a silent
hang; after the first (NodePort) fix attempt, an instant "could not connect" in ~50 ms.
Companion doc: [`wireguard-offsite-vpn.md`](../wireguard-offsite-vpn.md) section
"The 2026-12-28 incident". This file is the session record: what was tried, what each
experiment proved, and what actually fixed it.

## Timeline / what was ruled out

| Step | Experiment | Result |
|------|-----------|--------|
| 1 | Phone client config (wg-easy DB + app UI) | Correct: `AllowedIPs = 10.8.0.0/24, 192.168.1.0/24`, `DNS = 192.168.1.10`, keepalive 25. Server peer entries correct. No per-client firewall. |
| 2 | DNS from the pod's identity (`10.42.1.25`, = phone after `masq_post`) via raw UDP to `.10` | Pi-hole answers correctly: libreddit→`.24`, sonarr→`.25`, apex→`.20`, rcode 0. **DNS ruled out.** (`.10` is Pi-hole v5 — admin at `/admin/`, API `/admin/api.php`; the nginx 404 was just the v6 path.) |
| 3 | Tunnel liveness | wg0 rx counters climbing; phone's 7 live llm-server (`192.168.1.127:8443`) connections observed in capture. **Tunnel ruled out.** |
| 4 | Unfiltered captures, worker + controller, phone retry | Phone DNS queries arrive at pod ✓; phone TCP SYN to VIPs **never reaches the backend** (controller capture: zero requests). Worker capture: SYN to `.24`/`.25` vanished at `from-veth` (November blocker A, still present for TCP to LBIPAM VIPs on Cilium 1.16.19 snat mode). |
| 5 | Live nft DNAT in pod netns: `.24:443 → 192.168.1.21:31101` (NodePort), `.25:443 → :30461` (+ :80) | NodePort path from the pod itself: TLS-OK (twice). Phone retry: **instant RST** — capture shows the phone's SYN (`Flags [SEW]`, mss 1380, wscale 6, `eol`) answered by a local `win 0` RST from `.21:31101` 45 µs later; controller never saw it. |
| 6 | Raw-socket repro of iOS-shaped vs plain SYN to the NodePort (pod netns, `IP_HDRINCL`) | Inconclusive — `sendto` returned 64 and tx counters moved, but the crafted packets never appeared on any interface (pod eth0, host, or capture). Kernel silently swallowed them; mechanism unresolved. |
| 7 | Live nft DNAT repointed to **backend pod IPs**: `.24:443/80 → 10.42.0.223`, `.25:443/80 → 10.42.0.145` | **Phone retry: libreddit + sonarr load.** ✓ |

## Root cause (two layers)

1. **VIP blackhole (primary):** forwarded tunnel traffic destined for the LBIPAM VIPs
   `192.168.1.24`/`.25` is silently dropped at the worker node's `from-veth` BPF hook. This is
   the same blackhole documented in the November 2026 incident; it persists on the current
   Cilium 1.16.19 + `bpf-lb-mode: snat` configuration for TCP to those VIPs. (UDP DNS to the
   `.23` VIP survived — open question; current clients use `.10` for DNS regardless.)
2. **NodePort RST (secondary, why the first fix failed):** DNAT-to-NodePort moves the packet
   off the blackholed VIP path, but the host's NodePort/snat-mode LB processing rejects
   **iOS-shaped SYNs** (ECE+CWR flags / `eol` option padding / wscale 6 / mss 1380) with an
   instant local RST, while node-shaped SYNs to the same NodePort handshake fine and
   iOS-shaped SYNs to non-service destinations (`.10`, `.127:8443`) work fine. Exact BPF
   mechanism unproven (see step 6).

## The fix

DNAT the VIPs to the **backend pod IPs** inside the wg-easy pod netns — plain pod→pod routing
with no LB processing on the host. Replies un-NAT in the netns and leave over `wg0` sourced
from the VIP, so client TLS/SNI stays consistent.

**Permanent form (commit `acb26c2b`):** `vipdnat.js` (ConfigMap `wg-easy-vipdnat`) runs from
the StatefulSet postStart loop every 5 s; it resolves the current ready endpoint IPs of
`network/nginx-external-controller` + `network/nginx-internal-controller` from the Kubernetes
Endpoints API (read-only ClusterRole `wg-easy-vipdnat-backend-reader`,
`automountServiceAccountToken: true`) and rewrites the `ip vipdnat` prerouting chain only when
rules are missing or stale. Pod IPs rotate on reschedule — hardcoding them would silently rot
(the November failure mode). Verified: fresh pod installs correct rules on first run; flushing
the chain live → rebuilt within one loop interval; steady state is a no-op.

## Lessons / gotchas

- **Test with the real client, not just from the pod.** Every pod-side test passed (TLS-OK to
  the NodePort) while the phone failed — the difference was the *client's packet shape*.
- **Capture filters must see post-translation traffic.** Several early greps missed the DNAT'd
  flows (dst became `:31101`/pod IP, not `:443`); unfiltered captures were the only reliable
  evidence.
- **`iptables-save`/`nft list` inside the pod netns are the source of truth** for what the
  kernel will actually do; the repo tree and HelmRelease status can both be correct while
  runtime state drifts.
- `.10` is Pi-hole **v5** (`/admin/login.php`, `/admin/api.php`); requests to `/` return the
  default nginx page and `/api/...` (v6 path) 404 — easy to misread as "not Pi-hole".
- Raw-socket packet injection from this environment was unreliable (packets never egressed);
  don't trust negative results from it.