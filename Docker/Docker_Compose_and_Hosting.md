# Docker Compose Strategy & Container Hosting Guide

> **Parent Proposal:** [`README.md`](README.md) | [`Project.md`](Project.md) | [`Specifications.md`](Specifications.md) | [`Testing.md`](Testing.md)
> **Status:** Architecture & Planning Reference (No Dockerfile or container build yet)

---

## 1. Two Ways Docker Compose Applies to AI Primer Agent

When implementing **AI Primer Agent — Docker Web Edition**, Docker Compose is recommended in **two complementary roles**:

### A. Running *AI Primer Agent* via Docker Compose (Deployment Stack)
Shipping a standard `Docker/docker-compose.yml` is the cleanest way to launch and configure the application with `docker compose up -d`:
- **Bind Mounts & State:** Maps host projects (`/workspace`), GitHub repos (`/github`), and persistent runtime state (`/data` for `hub.db`, encrypted vault, isolated Cline/OpenCode config, and logs).
- **Secrets:** Uses Docker Secrets (`/run/secrets/ai_primer_vault_key`) rather than plaintext env vars.
- **Host GPU & LAN LLM Networking:** Configures `extra_hosts: ["host.docker.internal:host-gateway"]` so the container reaches host `LocalLLM` (`:8080`) and LAN Ollama (`192.168.0.16:11434`) without fragile GPU passthrough.
- **Optional `--profile` Add-Ons:**
  - `default` — Core `ai-primer-agent` Web UI + PTY + Auto-Router container.
  - `--profile wordpress` — Companion Linux PHP + Xdebug (`:9003`), MariaDB, and WP-CLI.
  - `--profile searxng` — Local private web-search backend when LAN SearXNG is not used.
  - `--profile lan-tls` — Reverse proxy (Caddy/Nginx + TLS) when exposing beyond `127.0.0.1`.

### B. Running `docker compose` *From Inside* the Container (AI Agent Builds & Tests Projects)
Bundling `docker-cli` + `docker-compose-plugin` inside the image (~30 MB, zero idle overhead) lets Cline or OpenCode run `docker compose up / down / logs / exec` on user projects. The daemon connection controls the security boundary:

| Approach | How It Works | Pros | Cons / Security Tradeoff |
| :--- | :--- | :--- | :--- |
| **1. Isolated `dind` Sidecar (`--profile docker-sandbox`)** *(Recommended)* | Companion `docker:dind` service; agent sets `DOCKER_HOST=tcp://dind:2375` | 100% sandboxed from host containers; zero Windows↔Linux path mismatch; safe for AI test stacks | `dind` requires `privileged: true`; separate image cache from host |
| **2. Host Socket via Socket Proxy (`DooD`)** *(Fastest / shares host images)* | `tecnativa/docker-socket-proxy` mediates `/var/run/docker.sock` (blocking privileged host mounts) | Reuses host Docker images directly; visible in Docker Desktop | Requires host-path awareness for bind mounts; raw socket without proxy is effectively host root |
| **3. Remote Docker Context (`DOCKER_HOST=ssh://...`)** | Agent targets a LAN Linux server (e.g., Dell-Xeon) over SSH | Zero Docker socket exposure on workstation; fits existing `SysAdmin` SSH model | Requires target SSH connectivity |

**Recommended Default:** Bundle `docker` CLI + `docker compose` plugin, **disconnected by default** (least privilege), with opt-in `--profile docker-sandbox` (`dind`) for safe testing and optional `socket-proxy` / `ssh://` for intentional host/LAN stack management. Keep startup **Plan Mode** active so destructive commands (e.g., `docker compose down -v`) require confirmation.

---

## 2. Where to Host the Container Image for Standard `docker-compose.yml`

A standard `docker-compose.yml` can pull from **any OCI container registry** or build locally with no registry:

| Option | Image Reference | Best For | Key Tradeoffs |
| :--- | :--- | :--- | :--- |
| **1. GitHub Container Registry (`ghcr.io`)** *(Best Overall Fit)* | `ghcr.io/downsway-uk/ai-primer-agent:latest` | Public or private hosting alongside `github.com/downsway-uk/AI-Primer-Agent` | Free for public images; private supported via PAT (`docker login ghcr.io`); auto-built via GitHub Actions on release tags |
| **2. Local Build Only (No Registry)** | `build: .` | Solo use / early development | Zero external hosting; users clone repo and run `docker compose up -d --build` |
| **3. Docker Hub (`docker.io`)** | `downswayuk/ai-primer-agent:latest` | Maximum public familiarity (default registry) | Separate Docker Hub account; free-tier anonymous pull rate limits apply |
| **4. Private LAN Registry (`registry:2`)** | `192.168.0.16:5000/ai-primer-agent:latest` | 100% air-gapped / internal LAN use (Dell-Xeon) | Zero cloud dependency & instant LAN pulls; requires running a small local registry container |

### Hybrid `docker-compose.yml` Pattern (Pull OR Local Build)
Including **both** `image:` and `build:` lets end-users pull instantly (`docker compose pull && docker compose up -d`) while developers build local edits (`docker compose up -d --build`):

```yaml
services:
  ai-primer-agent:
    image: ghcr.io/downsway-uk/ai-primer-agent:latest
    build:
      context: ..
      dockerfile: Docker/Dockerfile
    ports:
      - "127.0.0.1:8765:8765"
    extra_hosts:
      - "host.docker.internal:host-gateway"
    volumes:
      - ai_primer_data:/data
      - C:/Development:/workspace
      - C:/Development/GitHub:/github
```

---

## 3. Summary Recommendation
1. **Primary Hosting:** Publish prebuilt Linux images to **`ghcr.io/downsway-uk/ai-primer-agent`** via GitHub Actions (`.github/workflows/docker.yml`) on tagged releases, keeping `build:` in `docker-compose.yml` for local dev.
2. **Compose Profiles:** Use `Docker/docker-compose.yml` as the primary launcher with opt-in profiles (`--profile docker-sandbox`, `--profile wordpress`, `--profile searxng`, `--profile lan-tls`).
3. **Private / Air-Gapped Alternative:** Use a private `ghcr.io` package, local `build: .`, or a lightweight LAN `registry:2` container.
