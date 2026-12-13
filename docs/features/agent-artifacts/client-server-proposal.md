# Proposal: Multi-Host Client/Server Architecture for `agent-artifacts`

- **Status:** Proposal (Design discussion complete — follow-up feature after rev 2 merges)
- **Date:** 2026-12-12
- **Baseline:** `docs/features/agent-artifacts-plan.md` (rev 2, commit `598b520`, currently in implementation)
- **Scope Boundary:** Proposal only. Does **not** amend the in-flight rev 2 run, edit implementation/test files, or alter `/nixfiles`.

---

## 1. Decision Summary

All high-stakes architectural decisions were aligned with the user via `ask_user`:

| # | Topic | Decision | Key Trade-Off / Implication |
|---|---|---|---|
| **CS1** | Timing & relationship to rev 2 | **Follow-up feature after rev 2 merges** | Zero disruption to the in-flight rev 2 executor; builds cleanly on rev 2's already-HTTP adapter boundary. |
| **CS2** | Remote push authentication | **Network/proxy boundary only — no app auth (keeps D7)** | Simplest client/server contract; relies on Tailscale/LAN/Traefik access control and assumes all hosts able to reach `/api/artifacts/publish` are trusted publishers. |
| **CS3** | Multi-host identity & gallery | **Shared gallery + optional client provenance metadata** | UUIDv4 IDs remain globally unique; clients attach self-reported `provenance` (`host`, `agent`, optional `label`/`sessionId`) displayed and filterable in the shared web gallery. |
| **CS4** | Cross-host `artifact_get` & restore | **Allow `artifact_get`/restore by explicit ID across hosts** | `artifact_list` stays scoped to the current session; `artifact_get` (and `restoreTo`) can fetch any valid artifact UUID from the central server. |
| **CS5** | Offline / unreachable server | **Synchronous fail-fast + configurable retry/timeout** | Agents need immediate `previewUrl` and build diagnostics; no local offline queue or local-daemon fallback. |
| **CS6** | Nix & Home Manager split | **Single HM module (`services.agent-artifacts`) with `mode = "standalone" \| "server" \| "client"`** | Preserves one HM namespace; `"client"` disables the local systemd daemon and emits client-only config. |
| **CS7** | Config contract & migration | **Clean `schemaVersion: 2` split (breaking config migration)** | Separates `server` and `client` blocks cleanly; removes single-host coupling (`bindAddress`/`port`/`dataDir` on clients, `serviceUrl`/`publicUrl` prefix lock). Existing on-disk artifact store data remains compatible without migration. |

---

## 2. Current State (Rev 2) vs. Target Topology

### What rev 2 already provides
Rev 2 already separates the HTTP service (`src/service/`, `src/build/`, `src/viewer/`) from the Pi (`adapters/pi/`) and Hermes (`adapters/hermes/agent_artifacts/`) adapters over HTTP:
- Publishing captures local working files as base64 JSON and sends `POST <prefix>/api/artifacts/publish` to `config.serviceUrl` with an idempotent UUID `requestId`.
- Reading/restoring downloads source bytes via `GET <prefix>/api/artifacts/:id/revisions/:n/source/:path` and writes them atomically to the client's local filesystem.
- Artifact IDs are random UUIDv4s, so concurrent multi-host publishes cannot collide on IDs.

### Single-host couplings remaining in rev 2
1. **Monolithic config (`schemaVersion: 1`):** `src/shared/config.ts` and `adapters/hermes/agent_artifacts/config.py` require a single flat object combining server fields (`bindAddress`, `port`, `dataDir`, `publicUrl`) and client fields (`serviceUrl`, `workDir`, `limits`), and enforce `new URL(serviceUrl).pathname === new URL(publicUrl).pathname`.
2. **Server reads client field:** `src/service/server.ts` uses `config.serviceUrl` as the dummy base URL when parsing `req.url` search params (`?download=1`).
3. **Monolithic Home Manager module (`nix/home-manager.nix`):** Enabling `services.agent-artifacts` always installs the full server package and enables `systemd.user.services.agent-artifacts`.
4. **Local-only `artifact_get`:** Both Pi (`referenced(ctx, input.id)`) and Hermes (`refs.get_ref(...)`) reject `artifact_get` for artifacts not recorded in the current session's local reference store, blocking direct cross-host restore by ID.
5. **No client provenance:** `ArtifactRevision` has no host/agent attribution, making a multi-host shared gallery hard to scan or filter.
6. **Hardcoded loopback-tuned HTTP timeout:** Both adapters hardcode a 35s timeout and 1 retry, with no config knob for slower remote/Tailscale links.

### Target topology

```mermaid
flowchart LR
  subgraph ClientA["Host A (e.g. sachi) — mode = client"]
    PiA["Pi adapter"]
    HermesA["Hermes plugin"]
    WorkA["Local workDir + project"]
    PiA --> WorkA
    HermesA --> WorkA
  end

  subgraph ClientB["Host B (e.g. laptop) — mode = client"]
    PiB["Pi adapter"]
    WorkB["Local workDir + project"]
    PiB --> WorkB
  end

  subgraph Central["Central Host (e.g. kazuki) — mode = standalone | server"]
    Proxy["Traefik / TLS\n(LAN / Tailscale allowlist)"]
    Svc["agent-artifacts serve\n127.0.0.1:4317"]
    Store["Immutable Store\n(dataDir)"]
    Viewer["Shared Web Viewer\n(SSE + provenance filters)"]
    LocalAgent["Local Pi / Hermes\n(optional, standalone mode)"]
    Proxy --> Svc
    Svc --> Store
    Svc --> Viewer
    LocalAgent -->|"http://127.0.0.1:4317"| Svc
  end

  Browser["User Browser\n(any host on LAN/Tailscale)"] -->|"HTTPS GET /a/:id, /preview/..., /api/events"| Proxy
  PiA -->|"HTTPS POST /api/artifacts/publish\nGET /api/artifacts/..."| Proxy
  HermesA -->|"HTTPS POST /api/artifacts/publish\nGET /api/artifacts/..."| Proxy
  PiB -->|"HTTPS POST /api/artifacts/publish\nGET /api/artifacts/..."| Proxy
```

---

## 3. Configuration Contract (`schemaVersion: 2`)

Breaking cutover to `schemaVersion: 2` with explicit `server` and `client` sub-objects in `config.json` (still resolved via `--config` > `AGENT_ARTIFACTS_CONFIG` > `$XDG_CONFIG_HOME/agent-artifacts/config.json` > `~/.config/agent-artifacts/config.json`, plus Hermes `config_path` plugin setting).

### Schema definition

```json
{
  "schemaVersion": 2,
  "server": {
    "bindAddress": "127.0.0.1",
    "port": 4317,
    "publicUrl": "https://artifacts.kazuki.example/",
    "dataDir": "/home/user/.local/share/agent-artifacts",
    "limits": {
      "maxFiles": 100,
      "maxTotalBytes": 10485760,
      "maxFileBytes": 5242880,
      "buildTimeoutMs": 30000
    }
  },
  "client": {
    "serviceUrl": "https://artifacts.kazuki.example/",
    "workDir": "/home/user/.local/state/agent-artifacts/work",
    "requestTimeoutMs": 60000,
    "publishRetries": 1,
    "limits": {
      "maxFiles": 100,
      "maxTotalBytes": 10485760,
      "maxFileBytes": 5242880
    },
    "provenance": {
      "host": "sachi",
      "label": "workstation"
    }
  }
}
```

### Role-specific validation rules

| Entry point | Required section(s) | Ignored / optional section | Key invariants |
|---|---|---|---|
| `agent-artifacts serve` | `server` (required) | `client` (optional; ignored by daemon) | `server.bindAddress` non-empty, `server.port` 0–65535, `server.publicUrl` absolute `http(s)` URL without credentials/query/fragment, `server.dataDir` absolute path, `server.limits` positive safe integers (`maxFiles`, `maxTotalBytes`, `maxFileBytes`, `buildTimeoutMs`). |
| Pi & Hermes adapters | `client` (required) | `server` (optional; ignored by adapters) | `client.serviceUrl` absolute `http(s)` URL without credentials/query/fragment; `client.workDir` absolute path (default `$XDG_STATE_HOME/agent-artifacts/work`); `client.requestTimeoutMs` positive int (default `60000`, minimum `1000`); `client.publishRetries` non-negative int (default `1`, max `3`); `client.limits` (`maxFiles`, `maxTotalBytes`, `maxFileBytes`, matching server defaults); `client.provenance` optional object (`host` defaults to `os.hostname()` / `socket.gethostname()`, optional `label`). |

### Key cleanups unlocked by `schemaVersion: 2`
- **No `publicUrl` on client-only hosts:** Preview and revision links (`previewUrl`, `revisionUrl`) always come authoritatively from the server's HTTP JSON responses. Client error messages reference `client.serviceUrl` instead of a duplicated `publicUrl`.
- **No `serviceUrl`/`publicUrl` path-prefix lock:** Clients simply point `client.serviceUrl` at whatever URL reaches the central server (e.g., `http://127.0.0.1:4317/artifacts/` on the server host, or `https://artifacts.kazuki.ts.net/` on remote hosts) without needing to mirror server bind settings.
- **No `config.serviceUrl` inside `src/service/server.ts`:** Query-parameter parsing uses `config.server.publicUrl` (or a static loopback placeholder base), fully decoupling the HTTP server from client config.
- **Explicit migration error:** Passing `schemaVersion: 1` (or missing `schemaVersion: 2`) fails fast with a clear `CONFIG` error stating that `schemaVersion: 2` splits `server` and `client` blocks. No v1 compatibility shim is retained.
- **Zero-config fallback:** If no config file exists and neither `--config` nor `AGENT_ARTIFACTS_CONFIG` is set, standalone loopback defaults remain usable for local dev/testing (synthesizing both `server` and `client` with `127.0.0.1:4317`).

---

## 4. Multi-Host Provenance & Shared Gallery Organization

### Provenance schema
Add an optional `provenance` object to `PublishBody` and `ArtifactRevision` (`src/shared/contracts.ts`):

```ts
export const Provenance = Type.Object(
  {
    host: Type.Optional(Type.String({ minLength: 1, maxLength: 128 })),
    agent: Type.Optional(Type.String({ minLength: 1, maxLength: 64 })), // e.g. "pi" | "hermes"
    label: Type.Optional(Type.String({ minLength: 1, maxLength: 128 })), // optional operator tag
    sessionId: Type.Optional(Type.String({ minLength: 1, maxLength: 128 })), // sanitized client session key
  },
  { additionalProperties: false },
);
```

- **Populated automatically by adapters:**
  - `host`: `client.provenance.host` if configured, else local OS hostname (`os.hostname()` in Pi, `socket.gethostname()` in Hermes).
  - `agent`: `"pi"` in the Pi adapter, `"hermes"` in the Hermes plugin.
  - `label`: `client.provenance.label` if configured (omitted otherwise).
  - `sessionId`: current Pi session ID or sanitized Hermes session key (truncated to 128 chars).
- **Server handling:**
  - Validated by TypeBox on `POST <prefix>/api/artifacts/publish` and included in the idempotency payload digest (`canonicalJson` in `src/service/store.ts`) so mismatched retries still return `409 CONFLICT`.
  - Persisted verbatim inside `revision.provenance` in `manifest.json` (kept optional on read so existing rev 2 manifests without `provenance` continue to load cleanly with zero store migration).
  - `GET <prefix>/api/artifacts` supports optional query filters `?host=<host>&agent=<agent>` (exact match) and always returns full `provenance` on each revision object.
- **Viewer UX (`src/viewer/`):**
  - Gallery cards and artifact header show compact provenance badges when present (e.g., `sachi · hermes`, `kazuki · pi`, optional `label`).
  - Gallery toolbar gains stable, focus-preserving filter controls (`All hosts` / host list, `All agents` / agent list) populated dynamically from catalog metadata without tearing down focused `<select>`/`<button>` nodes on SSE refreshes.
  - Raw `sessionId` can appear in secondary metadata/tooltip rather than cluttering primary card titles.

---

## 5. Cross-Host `artifact_get`, Restore, and Revision Updates

### Tool contract updates

1. **`artifact_list` (unchanged scoping):**
   - Continues to list only artifacts referenced by the active local conversation (Pi active branch refs; Hermes local SQLite session refs). This keeps prompt context clean and branch-accurate on every host.

2. **`artifact_get` (cross-host enabled):**
   - Accepts `{ id, revision?, restoreTo? }` (schema unchanged).
   - **Resolution order:**
     - Look up `id` in the local session's ref store.
     - **Referenced locally:** fetch `revision ?? localRef.revision` (preserves exact branch-pinned behavior when switching Pi branches).
     - **Not referenced locally (cross-host / cross-session):**
       - If `revision` is provided, fetch `GET api/artifacts/:id/revisions/:revision`.
       - If `revision` is omitted, fetch `GET api/artifacts/:id` (`{ revisions }`) and select the latest revision (`revisions.at(-1)`).
   - Streams all source files over HTTP (`GET api/artifacts/:id/revisions/:n/source/:path`), builds the text preview up to the 64 KiB cap, and—if `restoreTo` is set—writes all files (including binaries) byte-for-byte into the new destination via atomic `restore()` (existing rejected-destination and project-tree invariance guarantees remain unchanged).
   - **Read-only on local refs:** `artifact_get` does **not** append a local session ref, avoiding accidental pollution of `artifact_list` when inspecting remote artifacts.

3. **`artifact_publish` (safe cross-host revision updates):**
   - Add optional `parentRevision?: number` to `Publish` tool input (only needed when explicitly appending a new revision to an artifact `id` not yet referenced in the current session):
     - **New artifact (`id` omitted):** `parentRevision = null` (unchanged).
     - **Locally referenced `id`:** `parentRevision = localRef.revision` (unless explicit `parentRevision` matches it; preserves branch-concurrency safety).
     - **Unreferenced remote `id`:** requires explicit `parentRevision` (typically the `artifact.revision` just returned by `artifact_get`), which the central server validates under its per-artifact lock (`409 CONFLICT` if another host published a newer revision in the meantime). On success, the adapter records the new `(id, revision)` in the local session's refs so subsequent updates in that session work seamlessly.

4. **`/artifacts` slash command:**
   - `/artifacts` lists current-session artifacts (unchanged).
   - `/artifacts <id>` works for both session-referenced and remote central-server artifact IDs (showing the latest revision link and provenance if not locally referenced).

---

## 6. Network Trust, Exposure & Security Posture (D7 Preserved)

Per **CS2**, built-in HTTP authentication remains absent (preserving rev 2 decision **D7**):

- **No `Authorization` headers, tokens, or `401` checks** in `src/service/server.ts`, Pi adapter, or Hermes plugin.
- **Explicit security boundary:**
  - Previews execute **unsandboxed** HTML/CSS/JS under the viewer's origin. Any host able to reach `POST <prefix>/api/artifacts/publish` can publish active web content viewable by anyone visiting the viewer.
  - Therefore, the central server **must not** be exposed to the public internet or untrusted networks without external network/proxy access control.
- **Recommended deployment pattern (e.g. kazuki + Traefik + Tailscale/LAN):**
  - Run `agent-artifacts serve` bound to `127.0.0.1:4317` (default) or a private Tailscale IP.
  - Terminate TLS in Traefik (`examples/traefik.yaml` updated for multi-host client/server):
    - Restrict access via Tailscale/LAN IP allowlist (or Tailscale-only entrypoint) so only trusted personal machines can reach the service.
    - Operators who ever want a wider read-only viewer audience can split Traefik routers by path/method (e.g. restricting `POST /api/artifacts/publish` to a Tailscale-only middleware/mTLS/basic-auth layer while serving `GET` routes more broadly).
    - Set proxy request body limit `>= 16 MiB` (to accommodate 10 MiB raw `maxTotalBytes` encoded as base64 JSON ~13.5 MiB + metadata), disable response buffering for `/api/events` (`flushInterval: -1` / `X-Accel-Buffering: no`), and set proxy read/write timeouts `>= server.limits.buildTimeoutMs + 15s`.

---

## 7. Connectivity, Retries & Failure Handling

Per **CS5**, publishing remains strictly **synchronous and fail-fast**:

- **No offline queue / local spool / local-daemon fallback:** Agents depend on immediate `previewUrl`/`revisionUrl` output and sanitized esbuild/TypeScript diagnostics to iterate on broken artifacts. Queuing or falling back to a local store would produce dead links or split-brain state.
- **Configurable timeouts & idempotent retries:**
  - `client.requestTimeoutMs` (default `60000` ms, up from hardcoded `35000` ms to cover remote TLS handshake, up to 13.5 MiB upload over LAN/Tailscale, and 30s server build).
  - `client.publishRetries` (default `1`, max `3`) applies only to transport/network failures and `502`/`503`/`504` gateway errors on `POST /api/artifacts/publish`, reusing the exact same `requestId` so server-side idempotency (`Store.publish()`) guarantees at-most-once revision creation.
  - `GET` requests (`artifact_list`, `artifact_get`, source downloads) perform at most 1 transport retry on transient connection reset.
- **Actionable failure messages:**
  - Transport failure reports the configured `client.serviceUrl`, distinguishes timeout vs connection failure, and reminds the caller that an interrupted publish may have committed on the server.
  - HTTP `413` / proxy body-limit errors surface a clear message pointing to `limits.maxTotalBytes` and reverse-proxy body limits.

---

## 8. Nix Packaging & Home Manager Split

### Home Manager module (`nix/home-manager.nix`)

Keep the single `services.agent-artifacts` namespace and add `mode`:

```nix
options.services.agent-artifacts = {
  enable = mkEnableOption "Agent artifacts";
  mode = mkOption {
    type = types.enum [ "standalone" "server" "client" ];
    default = "standalone";
    description = "standalone runs server + client config; server runs daemon only; client configures remote adapters without a local daemon.";
  };
  package = mkOption {
    type = types.package;
    default = self.packages.${pkgs.stdenv.hostPlatform.system}.default;
  };

  # Server options (used when mode is "standalone" or "server")
  bindAddress = mkOption { type = types.str; default = "127.0.0.1"; };
  port = mkOption { type = types.port; default = 4317; };
  publicUrl = mkOption { type = types.str; default = "http://127.0.0.1:4317"; };
  dataDir = mkOption { type = types.str; default = "${config.xdg.dataHome}/agent-artifacts"; };

  # Client options (used when mode is "standalone" or "client")
  serviceUrl = mkOption {
    type = types.nullOr types.str;
    default = null; # defaults to http://127.0.0.1:${port}${publicUrlPath} in standalone; required in client mode
  };
  workDir = mkOption { type = types.str; default = "${config.xdg.stateHome}/agent-artifacts/work"; };
  requestTimeoutMs = mkOption { type = types.ints.positive; default = 60000; };
  publishRetries = mkOption { type = types.ints.between 0 3; default = 1; };
  provenance = {
    host = mkOption { type = types.nullOr types.str; default = null; };
    label = mkOption { type = types.nullOr types.str; default = null; };
  };

  # Shared limits (server uses all 4; client emits maxFiles/maxTotalBytes/maxFileBytes)
  limits = mkOption {
    type = types.attrsOf types.ints.positive;
    default = { maxFiles = 100; maxTotalBytes = 10485760; maxFileBytes = 5242880; buildTimeoutMs = 30000; };
  };

  # Adapter links (all default false)
  enablePiExtension = mkEnableOption "link only the Pi artifacts extension";
  enablePiSkill = mkEnableOption "link only the shared agent-artifacts skill for Pi";
  enableHermesPlugin = mkEnableOption "link only the Hermes agent-artifacts plugin";
};
```

### Mode behavior & assertions

| Behavior | `standalone` (default) | `server` | `client` |
|---|---|---|---|
| `systemd.user.services.agent-artifacts` | Enabled | Enabled | **Not created** |
| `home.packages` includes `agent-artifacts` CLI | Yes | Yes | Optional / omitted (unless overridden) |
| `config.json` sections written | `server` + `client` | `server` only | `client` only |
| `serviceUrl` requirement | Optional (defaults to loopback + `publicUrl` path prefix) | Ignored | **Required** (`assertions` fail eval if `null`) |
| Adapter links (`enablePi*`, `enableHermesPlugin`) | Allowed (opt-in) | Disallowed via assertion (use `standalone` if running both) | Allowed (opt-in) |

### Lightweight Nix package outputs (`flake.nix`)
- Keep `packages.<system>.default` containing the full service, viewer, Pi extension, Hermes plugin, and shared skill.
- Add `packages.<system>.client` (or `packages.<system>.hermes-plugin` + `packages.<system>.pi-extension`) containing only the prebuilt adapter files (`dist/extensions`, `hermes-plugin`, `skills/agent-artifacts/SKILL.md`) without the server binary/runtime closure. In `mode = "client"`, Home Manager can default to the lightweight client package when the user hasn't set a custom `package`, avoiding unnecessary server dependencies on thin client machines while still honoring custom `package` overrides cleanly.
- *(Optional future note)* If the central service ever moves from a user unit on kazuki to a dedicated system service, a thin `nixosModules.default` wrapping the exact same `schemaVersion: 2` `server` config can be added later without changing client contracts.

---

## 9. Migration Plan (Rev 2 -> Client/Server)

### On-disk artifact store
- **Zero migration required.** Existing `<dataDir>/artifacts/<id>/revisions/<n>/manifest.json` files from rev 2 remain valid; `provenance` is optional when reading manifests.

### Config migration (`schemaVersion: 1` -> `schemaVersion: 2`)
Before (rev 2, `schemaVersion: 1`):
```json
{
  "schemaVersion": 1,
  "bindAddress": "127.0.0.1",
  "port": 4317,
  "publicUrl": "https://artifacts.kazuki.example/",
  "dataDir": "/home/sinkerine/.local/share/agent-artifacts",
  "workDir": "/home/sinkerine/.local/state/agent-artifacts/work",
  "limits": { "maxFiles": 100, "maxTotalBytes": 10485760, "maxFileBytes": 5242880, "buildTimeoutMs": 30000 }
}
```

After — Central host (e.g. `kazuki`, `mode = "standalone"` or `"server"`):
- Home Manager regenerates `schemaVersion: 2` `config.json` automatically once updated; no manual store steps needed.
- On `kazuki`, keep `mode = "standalone"` if local Pi/Hermes agents also publish there (pointing `client.serviceUrl` at `http://127.0.0.1:4317/`), or `mode = "server"` if no local agents run there.

After — Remote client host (e.g. `sachi`, `mode = "client"`):
```nix
services.agent-artifacts = {
  enable = true;
  mode = "client";
  serviceUrl = "https://artifacts.kazuki.example/";
  provenance.host = "sachi";
  enablePiExtension = true;
  enablePiSkill = true;
  enableHermesPlugin = true;
};
```

### Rollout order (separate authorized deployment after feature merges)
1. Merge the follow-up client/server PR into `main` after full verification.
2. Update `/nixfiles` (separate user-approved step):
   - Bump flake input on `kazuki` first (`mode = "standalone"`, verify Traefik routes + body limit `>= 16 MiB` + LAN/Tailscale allowlist).
   - Enable `mode = "client"` on remote hosts (`sachi`, etc.) pointing `serviceUrl` to `kazuki`'s HTTPS URL.
3. Verify a remote publish from a client host appears in the shared gallery with provenance badge and can be restored from another host.

---

## 10. Follow-Up Implementation & Verification Outline

When scheduled as a follow-up feature after rev 2 merges, implementation touches:

1. **Shared contracts & config (`src/shared/`):**
   - `config.ts`: `schemaVersion: 2` parser (`parseServerConfig`, `parseClientConfig`, `parseConfig`), explicit v1 rejection, `requestTimeoutMs`, `publishRetries`, `provenance`.
   - `contracts.ts`: optional `Provenance` schema on `PublishBody` and `ArtifactRevision`; optional `parentRevision` on `Publish`.
2. **Service & viewer (`src/service/`, `src/viewer/`):**
   - `server.ts`: use `server` config only, remove `config.serviceUrl` dependency, add optional `?host=&agent=` filtering on `GET /api/artifacts`.
   - `store.ts`: persist optional `provenance` in manifest and include in idempotency digest; keep backward-compatible read for manifests lacking `provenance`.
   - `viewer/{main.ts,state.ts,viewer.css}`: render provenance badges and focus-safe host/agent filter controls.
3. **Adapters (`adapters/pi/`, `adapters/hermes/agent_artifacts/`):**
   - Mirror `schemaVersion: 2` client config parsing in `config.py`.
   - Attach default `provenance` (`host`, `agent`, optional `label`, `sessionId`) on publish.
   - Configurable timeout + idempotent retry on transport/502/503/504 errors.
   - Allow cross-host `artifact_get` / `restoreTo` by explicit ID (preserving local session ref scoping for `artifact_list`) and explicit `parentRevision` for cross-host updates.
   - Update `skills/agent-artifacts/SKILL.md` to document cross-host `artifact_get`/`restoreTo` and remote-server failure handling.
4. **Nix, docs, examples (`flake.nix`, `nix/home-manager.nix`, `examples/`, `docs/`):**
   - Add `mode = "standalone" | "server" | "client"`, client-mode assertions, lightweight client package output, and updated `examples/{config.json,home-manager.nix,traefik.yaml}` + `docs/artifacts.md`.
5. **Verification:**
   - **Unit tests:** `schemaVersion: 2` server/client/standalone validation + v1 rejection (TS & Python), provenance validation, timeout/retry logic, cross-host `artifact_get` & `parentRevision` handling.
   - **Integration tests:** two distinct client configs (simulating `host-a` Pi and `host-b` Hermes) pushing to one server, `?host=&agent=` filtering, cross-host `artifact_get` + byte-exact `restoreTo`, cross-host update + `409 CONFLICT` on stale `parentRevision`, unreachable server fail-fast, legacy rev 2 manifest compatibility.
   - **Nix flake checks:** HM evaluation tests for `mode = "standalone"`, `mode = "server"`, `mode = "client"` (confirming no systemd unit in client mode, assertion failure when `serviceUrl = null` in client mode, assertion failure when adapters enabled in server mode, and custom `package` propagation).
   - **Packaged E2E:** verify multi-client push into one central packaged server, provenance badges/filtering + focus preservation under live SSE in Chromium, and cross-host restore end to end.
