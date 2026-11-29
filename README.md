# Shared-Infra

The local development stack and shared Python package behind all of my apps (Job Hunt
Assistant, Recipe Organizer, CostcoPrices, STFC Rep Tracker and others). It's checked
out as `infra/` next to those projects, and it gives each of them:

- **A stable URL.** Every app gets its own `http://<app>.localhost` through one Caddy
  reverse proxy, even though app ports are assigned at random on each launch.
- **Shared services.** Redis, MailHog and S3-compatible storage (MinIO) run once for
  every app, so each app doesn't need its own copy.
- **`zt-common`.** A small package of code that used to be copied, with small
  differences, into every project: Caddy route registration, dev-runner helpers and
  SMTP sending. Now a fix lands in one place and reaches every app.

---

## The dev stack

`docker compose up -d` starts:

| Service | Container | Host access | Used for |
|---|---|---|---|
| Caddy | `dev_caddy` | `http://*.localhost` (port 80); admin API on `127.0.0.1:7019` | Routes each `<app>.localhost` to that app's current port |
| Redis 7 | `dev_redis` | `127.0.0.1:16379` | Celery broker, caching, rate limiting |
| MailHog | `dev_mailhog` | SMTP `127.0.0.1:11025`, UI at `http://mailhog.localhost` | Catches all outgoing dev email; nothing is really delivered |
| MinIO | `dev_minio` | S3 API `127.0.0.1:9000`, console at `http://minio.localhost` | Object storage for uploaded images |

How the stack is set up:

- **Loopback only.** Every port is published on `127.0.0.1`, so nothing is exposed to
  the network.
- **Locked-down Caddy admin API.** It's reachable only on the loopback admin port, with
  an origin check, and is never proxied through port 80.
- **Pinned images.** Every image is pinned by digest, so the stack doesn't change under
  you.
- **Odd ports on purpose.** Some host ports are unusual because Windows Hyper-V reserves
  ranges that include the defaults; the reasons are commented in `docker-compose.yml`.
- **One shared network.** Containers share the `dev_infra` Docker network, so an app's
  own compose file can join it and reach `dev_redis` and the others by name.

### Setup

```bash
cp .env.example .env    # set MINIO_ROOT_USER / MINIO_ROOT_PASSWORD; REDIS_PASSWORD is optional
docker compose up -d
```

---

## zt-common

A dependency-free Python package (`zt-common/`) that apps install as an editable path
dependency:

```toml
[project]
dependencies = ["zt-common"]

[tool.uv.sources]
zt-common = { path = "../infra/zt-common", editable = true }
```

An app that ships somewhere `../infra` doesn't exist, such as a Windows installer built
with `--no-dev`, puts it in its `dev` dependency group instead. Docker builds get it
through `--build-context zt-common=../infra/zt-common`.

| Module | What it provides |
|---|---|
| `caddy_registry` | `register(name, port)` and `deregister(name)` for `name.localhost`, finding the admin port on its own; `register_route()` for custom routes such as path-based frontend/backend splits; and `RouteReconciler`, a background thread that re-registers an app's routes if Caddy restarts and drops them |
| `devrun` | Helpers for app launcher scripts: `free_port`, `wait_for_port`, `read_env_file`, `kill_process_tree`, `npm_install_needed` |
| `smtp` | `send_email(SmtpConfig, ...)` for the email an app sends on its own behalf (verification, password resets, digests). STARTTLS verifies the relay's certificate and hostname, and errors never include the password. |

A typical app launcher:

```python
from zt_common.caddy_registry import register, deregister
from zt_common.devrun import free_port

port = free_port()
# ... start the server on `port` ...
register("myapp", port)          # now at http://myapp.localhost
# ... on shutdown:
deregister("myapp")
```

### Tests

```bash
cd zt-common
uv run pytest
```

---

## License

Source-available under the [PolyForm Strict License 1.0.0](LICENSE). Copyright © 2026
ZombieTech LLC.
