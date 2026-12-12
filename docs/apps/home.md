# home

Personal/family apps. Mostly internal; gitea + grocy are public.

## actual

[Actual Budget](https://actual.co) server (image `actualbudget/actual-server:24.2.0-alpine`,
port 5006). Data 4Gi longhorn at `/data`. Internal ingress `actual.${SECRET_DOMAIN}`.
(No sops secret — the API key is set in the app UI, not env.)

## firefly-iii (+ importer)

[Firefly III](https://firefly-iii.org) double-entry personal finance
(image `fireflyiii/core`, port 8080). Kustomization `cluster-apps-firefly-iii`
(dependsOn `postgresql`) + a second Kustomization for `importer/`.

- **Secrets**: `firefly-iii-secrets` (sops: `API_KEY`, `APP_KEY`, `POSTGRES_DB`,
  `POSTGRES_HOST`, `POSTGRES_PASS`, `POSTGRES_USER`) — used via `secretKeyRef` /
  `envFrom` (note: the sops file is **commented out of the kustomization**; the
  Secret must exist in-cluster from an earlier apply — same situation as `piped`).
- **Storage**: `existingClaim` `fireflyiii-config-v1` (1Gi longhorn, RWO) at
  `/var/www/html/firefly-iii/storage/upload`.
- **Ingress**: `firefly.${SECRET_DOMAIN}` internal. `TRUSTED_PROXIES: "**"` with a
  TODO comment (bypasses the internal ingress' real-IP check — fine behind the
  internal nginx, tighten if you expose it).
- **`importer/`**: `firefly-iii-importer` (regular controller) +
  `firefly-iii-importer-cba` (**cronjob** controller, `0 17 * * *`,
  `ttlSecondsAfterFinished: 86400`), both `fireflyiii/data-importer`, both with
  an internal ingress on `firefly-importer.${SECRET_DOMAIN}` — nightly import of
  transactions.

## gitea

[Self-hosted Git](https://gitea.io) (official chart 12.7.0, dl.gitea.io; app image
pinned to Gitea **28.4.0** — chart 13 for the 28.x line is still RC, so chart 12
+ image bump, #26) with its bundled PostgreSQL subchart (bitnamilegacy PG 16.3,
frozen repo — patch bump #27, CNPG migration #28). **Public**:
`gitea.${SECRET_DOMAIN}` external + external-dns target. Chart-default persistence
(no size/storageClass override). No sops secret in the dir (admin user configured
in-app / first boot). Git LFS enabled on the `/data` PVC.

## grocy

[grocy](https://grocy.info) garden management (k8s-at-home chart 8.5.2).
**Public**: `grocy.${SECRET_DOMAIN}` external + external-dns target. Config 1Gi
longhorn.

## homarr

[Homarr](https://homarr.lol) dashboard (homarr-labs chart 5.7.0, bundled
PostgreSQL). Internal `homarr.${SECRET_DOMAIN}`.
⚠ carries a `internal-dns.alpha.kubernetes.io/target` annotation — a **nonstandard
prefix** (the real one is `external-dns.alpha.kubernetes.io/…`); it's a no-op
typo.

## joplin

[Joplin](https://joplin.app) **sync server** (image `joplin/server`, port 22300)
— the backend for the Joplin desktop/mobile apps. Data 4Gi longhorn at
`/app/data`. Internal ingress. (No sops secret — the Joplin app connects with
the URL only; no auth configured in the manifests.)

## mealie

[Mealie](https://mealie.io) recipe manager (image `hkotel/mealie:v1.10.2`, port
9000). Data 4Gi longhorn. Internal ingress. (Probe block commented out; no sops
secret.)

## tautulli

[Tautulli](https://tautulli.com) Plex watch-history companion (image
`docker.io/tautulli/tautulli:v2.19.2`, app-template, port 8181) — added
2026-12-11 so the dashboard can query Plex history. Config 2Gi
`openebs-hostpath` at `/config` (**not** longhorn — see below). Internal
ingress `tautulli.${SECRET_DOMAIN}` + ClusterIP service.

- **Storage**: `openebs-hostpath` because longhorn replica scheduling is
  stuck cluster-wide since ~2026-09 (precheck "insufficient storage" on both
  disks; same root cause as `youtarr-config` degraded 1/2) — no NEW longhorn
  volume can schedule a replica. hostpath is the established fallback (shared
  postgres, grafana, prometheus); single-node, does not survive loss of that
  node, but the app is fully re-configurable from git. TODO: move back to
  longhorn once replica scheduling is fixed.
- **No setup wizard**: fully pre-configured via Tautulli's `TAUTULLI_*` env
  overrides (`plexpy/config.py` `get_setting()` checks `TAUTULLI_<KEY>` before
  `config.ini`): `TAUTULLI_FIRST_RUN_COMPLETE=1`, `TAUTULLI_PMS_IP=192.168.1.211`,
  `TAUTULLI_PMS_PORT=32400`, `TAUTULLI_HTTP_USERNAME=tautulli`.
- **Secrets**: `tautulli-secrets` (sops) — `PLEX_TOKEN` (same token as the
  dashboard's `dashboard-secrets`, from bootstrap var `plex_token`),
  `API_KEY` (pinned 32-char web-API key, bootstrap var
  `home_tautulli_api_key`; api2.py rejects other lengths),
  `HTTP_PASSWORD_HASH` (PBKDF2$sha256$600000 hash of the web-UI password,
  bootstrap var `home_tautulli_web_password_hash`; plaintext
  `home_tautulli_web_password` in `bootstrap/vars/config.yaml`).
- Env overrides are **not** written back to `config.ini` (by design) — the
  Deployment is the source of truth; the PVC holds the DB/logs/cache.
- **API**: the v1 `/api` endpoint was removed in 2.19.x ("Please use the
  /api/v2 endpoint"). Use `/api/v2?cmd=<cmd>&apikey=<API_KEY>`; the legacy UI
  commands (`get_history`, `get_server_info`, …) are attached to the v2
  dispatcher and accept the apikey (no web session needed). The dashboard
  queries watch history with `cmd=get_history`.
- **plex.tv caveat**: plex.tv's account API rejects the local `PLEX_TOKEN`
  (401/422 errors in the pod logs) -> friendly user/library *enrichment*
  (`refresh users/libraries`) is unavailable. History ingestion itself runs
  against the local PMS websocket and works; the token is valid there (the
  dashboard uses the same one against `192.168.1.211:32400`).

## transiter ⚠️ ORPHANED

`transiter/ks.yaml` is a **verbatim copy of `media/overseerr/ks.yaml`** (Kustomization
named `cluster-apps-overseerr`, path `./kubernetes/apps/media/overseerr/app`) and
the dir is **not listed in `home/kustomization.yaml`** → never applied. The
HelmRelease inside declares `namespace: media` too. If you want this app
(`jamespfennell/transiter`), rewrite the ks to point at its own `app/` dir, name
it `cluster-apps-transiter`, set `namespace: home`, and register it in
`home/kustomization.yaml`.
