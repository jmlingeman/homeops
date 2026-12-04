# Incident 2026-12-04: `ssh jesseisageek.com` dark — apex never existed in the split zone

**Status:** RESOLVED 2026-12-04 (verified from the Linux VM:
`ssh -o ConnectTimeout=6 jesseisageek.com 'hostname'` → `kube-controller`).

**Symptom:** ping and HTTPS to `jesseisageek.com` worked from the VM;
TCP 22 was black-holed. No sshd/firewall problem on the server side.

## Root cause

Not a firewall or sshd issue at all — a **DNS gap in the split zone**:

- The k8s-gateway CoreDNS plugin (`k8s_gateway`) answers only names backed by
  an Ingress or LoadBalancer Service — **the zone apex itself has no record**.
- With `fallthrough: jesseisageek.com` (commit `784ba2f8`, added 2026-10-27 so
  *public* subdomain names work on-LAN), every apex query fell through to
  upstream: Pi-hole → gateway → node resolv.conf → Cloudflare.
- The apex is a **proxied** (orange-cloud) CF record: A/AAAA resolve to CF
  anycast (104.21.x / 172.67.x). CF proxies 80/443 only — it **never
  forwards TCP 22** — so the name "worked" for ping/HTTPS (CF edge answers)
  while SSH to it silently went to Cloudflare, not to the home network.
- Server audit (both k3s nodes): sshd active, ufw not installed, only standard
  k8s nftables tables, no package/firewall activity since early October →
  nothing changed server-side. The name simply pointed somewhere that can't
  carry SSH.

## Fix

`bootstrap/templates/kubernetes/apps/network/k8s-gateway/app/helmrelease.yaml.j2`:
added two `template` blocks to `extraZonePlugins` (rendered into the Corefile
AFTER `k8s_gateway`, BEFORE `forward`):

- `template IN A` with anchored `match ^${SECRET_DOMAIN}\.$` answers the apex
  with the kube-controller IP (`bootstrap_nodes.master[0].address`,
  192.168.1.20) — sshd runs there, workstation keys are authorized;
- `template IN AAAA` with the same match returns an empty NOERROR, so clients
  stop chasing CF's v6 anycast.

Both blocks end with `fallthrough` — see gotcha below.

Commits: `34a12fdf` (apex blocks), `f3494178` (fallthrough repair), plus this
doc. Release `k8s-gateway.v16` rolled ~30 s after push; old pod kept serving
during rollout (zero-downtime).

## Gotcha found mid-deploy (worth remembering)

The first push broke *subdomain fallthrough*: every in-zone name the
k8s_gateway plugin passed through (unknown/missing ingress hosts, e.g.
`bogus.jesseisageek.com`) started answering instantly-empty (~50 µs, no
upstream trip). Cause: **CoreDNS 1.11's `template` plugin** (`plugin/template/
template.go` ServeDNS) treats a directive that matches zone+qtype but whose
`match` regex misses as *handling* the query — and without a `fallthrough`
action in the block it answers **SERVFAIL** instead of passing on. The chart's
own `dnsChallenge` block already carries `fallthrough` for exactly this reason.
Lesson: any `template` directive scoped to a zone with a narrow `match` must
declare `fallthrough`.

Verified end-to-end in a stock `coredns:1.11.1` container (same CoreDNS as the
gateway image) before shipping: apex A → .20, apex AAAA → empty NOERROR,
subdomains → plugin/upstream, unknowns → upstream (NXDOMAIN, not SERVFAIL).

## Verification matrix (post-fix, 2026-12-04)

| Query | @ .23 direct | @ .10 (Pi-hole) |
|---|---|---|
| jesseisageek.com A | 192.168.1.20 | 192.168.1.20 |
| jesseisageek.com AAAA | empty NOERROR | empty |
| homarr/home .jesseisageek.com | 192.168.1.25 | 192.168.1.25 |
| gitea.jesseisageek.com | 192.168.1.24 | 192.168.1.24 |
| nextcloud.jesseisageek.com | CF anycast (upstream ✓) | — |
| vpn.jesseisageek.com | 72.226.17.9 | 72.226.17.9 |

- host key of `jesseisageek.com` == host key of `192.168.1.20` (ed25519,
  compared before trusting); stale known_hosts entry on the VM removed.
- `ssh -o ConnectTimeout=6 jesseisageek.com 'hostname'` → `kube-controller` ✓
- Offsite (tunnel) clients use the same Pi-hole → gateway → .23 path, so the
  apex is fixed there too; worth a 30-second check from the phone when handy.

## Side findings (separate work)

- `task configure` currently aborts on the **dashboard M2 secret template**
  (`bootstrap/templates/kubernetes/apps/home/dashboard/app/secret.sops.yaml.j2`):
  it uses Go-template `{{ .secrets.* }}` syntax that ansible-jinja rejects, and
  the referenced vars (`dashboard_truenas_api_key`, `dashboard_ompweb_*`) don't
  exist in `bootstrap/vars`. Needs real values + jinja syntax before the next
  full configure; manual `git commit && git push` works around it (deploy.sh's
  reconfigure step will hit the same error).
- `~/.local/bin/age` on the VM was a *directory* (stale tarball extraction),
  hiding the age binary from `task configure`'s tool checks — restored as a
  symlink to the extracted binary (`~/.local/share/age-dist/`).
