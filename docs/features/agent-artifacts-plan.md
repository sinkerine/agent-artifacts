# agent-artifacts feature plan

Status: APPROVED (rev 2) — explicitly approved by the user via `ask_user` ("Approve the plan (rev 2)").

Worktree: `/home/sinkerine/.paseo/worktrees/1vv1duoi/jittery-zebra`; branch: `jittery-zebra`; base: `refs/remotes/origin/main` @ `5211f89eb5de692f2a344b552b433351c6647037`.
Main checkout: `/home/sinkerine/dev/pi-artifacts`. Design edits only this plan; no implementation, test execution, commits, or subdelegation occur in the design tab.

## Problem, Scope, and Exclusions

### Problem
This repository currently ships `pi-artifacts`: an immutable HTML/React/Markdown artifact service, browser viewer, and Pi extension. Supporting Nous Research Hermes Agent alongside Pi requires:
1. Renaming the repository's package, CLI, systemd service, Home Manager module, environment variables, paths, and docs cleanly to `agent-artifacts`.
2. Sharing **one** HTTP service, build/store engine, and browser viewer frontend across both agent ecosystems without duplicating server or UI code.
3. Adding a native **Nous Research Hermes Agent** Python plugin (`plugin.yaml` + `__init__.py` `register(ctx)`) alongside the existing **Pi** TypeScript extension, plus a single bundled `skills/agent-artifacts/SKILL.md` shared by the repo, Hermes plugin, and optional Pi Home Manager wiring.
4. Updating `AGENTS.md`, `docs/testing.md`, Nix checks, unit/integration suites, and the isolated Playwright E2E journey (`E1–E11/V1`) to verify the renamed surfaces, both adapters, and cross-adapter sharing against the immutable packaged Nix build.

### Scope
- Clean cutover rename of all active surfaces from `pi-artifacts` to `agent-artifacts` (package name, CLI binary, systemd unit, Home Manager `services.agent-artifacts`, `AGENT_ARTIFACTS_CONFIG`, `AGENT_ARTIFACTS_MV`, `AGENT_ARTIFACTS_CHROMIUM`, default XDG paths, `.agent-artifacts-` reserved prefix, Pi custom entry types, viewer copy, runtime error element ID, docs, examples, tests).
- Shared core under `src/{shared,service,build,viewer}/` with zero Pi SDK or Hermes runtime dependencies.
- Pi adapter under `adapters/pi/` compiling to `dist/extensions/{artifacts.js,index.js}` (preserving `package.json` `pi.extensions` entry).
- Hermes native Python directory plugin under `adapters/hermes/agent_artifacts/` (stdlib-only, zero pip dependencies) implementing `plugin.yaml`, `__init__.py` (`register(ctx)`), `schemas.py`, `tools.py`, `client.py`, `config.py`, `files.py`, `refs.py`, and registering the bundled `skills/agent-artifacts/SKILL.md`.
- Single shared skill document at `skills/agent-artifacts/SKILL.md`, packaged in Nix for both Hermes (`hermes-plugin/skills/agent-artifacts/SKILL.md`) and Pi (`skills/agent-artifacts/SKILL.md`).
- Home Manager module `services.agent-artifacts` with opt-in toggles `enablePiExtension`, `enablePiSkill`, and `enableHermesPlugin` (all default `false`).
- Removal of built-in HTTP authentication: remove Bearer token checks (`401 UNAUTHORIZED`), `tokenFile` config/HM option, `publish-token` file generation, `readToken()`, and adapter `Authorization` headers. Default bind remains loopback (`127.0.0.1`); operators control network/proxy access policy externally.
- Consistent default `limits.maxFileBytes = 5242880` across `src/shared/config.ts`, `adapters/hermes/agent_artifacts/config.py`, `nix/home-manager.nix`, `flake.nix`, `examples/config.json`, and `docs/artifacts.md` (fixing pre-existing `flake.nix`/`examples/config.json` 2 MiB drift).
- Dynamic `<git dir>/e2e-feature-build.lock` lock path in `AGENTS.md` (replacing stale `feat-artifacts` path).

### Exclusions
- No `pi-artifacts` backwards-compatibility shims, binary aliases, `PI_ARTIFACTS_CONFIG` fallback, `services.pi-artifacts` HM alias, `tokenFile` config field, or legacy `pi-artifacts.ref.v1` reader (explicit user choice: clean cutover + no HTTP auth).
- No live `/nixfiles` edits, no Home Manager activation, no Traefik reconfiguration, and no GitHub repository rename (handled separately after merge).
- No sandboxing (no iframe `sandbox`, microVM, or container isolation) and no Paseo plugin (preserved from v1 decisions).
- No editing historical `docs/features/artifacts-plan.md`.
- No installing software via `npm install`/`ci`, `pip install`, `npx`, or `playwright install`; Nix supplies Node, npm dependencies, Python + PyYAML (dev/test), Chromium, and Playwright browsers.

### Protected State
- Live user HOME, `~/.config`, `~/.local/{share,state}`, `~/.pi`, `~/.hermes`, running `pi-artifacts`/`agent-artifacts` systemd services, and `/nixfiles` must never be read, mutated, or activated during builds or tests.
- All test runs use disposable directories under ignored `.artifacts-checks/` and dynamic loopback ports (`127.0.0.1:0` / ephemeral ports).
- Live environment credentials (provider API keys, Pi/Paseo/Hermes secrets) are filtered from isolated test environments and must never appear in stdout, stderr, logs, API/viewer responses, or saved evidence.
- Project working directories must remain byte-for-byte unchanged (inventory + SHA256 digests) during guidance, authoring, publishing, and rejected restores.

## Acceptance

### Design Decisions (D)
- **D1 — Clean cutover to `agent-artifacts`.** Explicit user choice. Rename package, binary (`agent-artifacts`), systemd unit (`agent-artifacts`), Home Manager namespace (`services.agent-artifacts`), config env var (`AGENT_ARTIFACTS_CONFIG`), default XDG paths, reserved path prefix (`.agent-artifacts-`), Pi custom entries (`agent-artifacts.guidance`, `agent-artifacts.ref.v1`, `agent-artifacts.link`), viewer title/copy, and runtime error ID (`agent-artifacts-runtime-error`). No `pi-artifacts` shims.
- **D2 — Native Python Hermes Agent plugin (stdlib-only).** Explicit user choice. Target Nous Research `hermes-agent` directory plugin (`plugin.yaml` v2 + `__init__.py` `register(ctx)`). Uses only Python standard library (`urllib.request`, `sqlite3`, `json`, `pathlib`, `base64`, `hashlib`, `uuid`, `os`, `shutil`, `tempfile`) with `python_dependencies: []`. Talks directly over HTTP to the single shared `agent-artifacts` Node service using the same JSON config contract as Pi.
- **D3 — One shared HTTP service and browser frontend.** `src/service/` (`cli.ts`, `server.ts`, `store.ts`), `src/build/preview.ts`, `src/viewer/` (`index.html`, `main.ts`, `state.ts`, `viewer.css`), and `src/shared/` (`config.ts`, `contracts.ts`, `files.ts`) are the sole implementation of HTTP APIs, immutable revision storage, preview bundling, SSE streaming, and browser UI. `src/` must not import `@earendil-works/pi-coding-agent` or Hermes modules.
- **D4 — Single shared skill source.** Explicit user choice. Maintain one `skills/agent-artifacts/SKILL.md` in repo root covering both Pi and Hermes usage. Package it into `$out/lib/agent-artifacts/skills/agent-artifacts/SKILL.md` and `$out/lib/agent-artifacts/hermes-plugin/skills/agent-artifacts/SKILL.md`. The Hermes plugin registers it read-only via `ctx.register_skill("agent-artifacts", ...)`; Home Manager exposes opt-in `enablePiSkill` (default `false`) for Pi.
- **D5 — Agent-owned session/branch scoping.** The HTTP service stays agent-agnostic. Pi retains branch-aware reference tracking via `adapters/pi/refs.ts` (`ctx.sessionManager.getBranch()`). Hermes tracks per-session references in SQLite WAL under Hermes's durable plugin data directory (`plugins.plugin_storage.plugin_data_dir("agent-artifacts")` when available, else `$HERMES_HOME/plugin-data/agent-artifacts`, else `$XDG_STATE_HOME/agent-artifacts/hermes-refs`).
- **D6 — No sandbox, no daemon auto-start, opt-in HM adapter links.** Preserved from v1: previews run trusted code without iframe sandboxing; neither adapter spawns the HTTP daemon; Home Manager `enablePiExtension`, `enablePiSkill`, and `enableHermesPlugin` all default to `false` and link only their own subdirectory without modifying unrelated Pi/Hermes configs.
- **D7 — No built-in HTTP authentication.** Explicit user choice. Remove Bearer token auth (`401 UNAUTHORIZED`), `tokenFile`, `publish-token` generation, `readToken()`, and adapter `Authorization` headers. `POST <prefix>/api/artifacts/publish` accepts unauthenticated JSON requests. Default `bindAddress` remains loopback (`127.0.0.1`); operators exposing the service beyond loopback must enforce access control at the reverse proxy/network layer (and note that reachable clients can publish trusted-code previews).

### Acceptance Criteria (AC)
- **AC1 — Clean rename across all active surfaces.** Package, CLI (`agent-artifacts serve [--config <path>]`), systemd unit (`agent-artifacts`), Home Manager module (`services.agent-artifacts`), env vars (`AGENT_ARTIFACTS_CONFIG`, `AGENT_ARTIFACTS_MV`, `AGENT_ARTIFACTS_CHROMIUM`), default XDG paths (`agent-artifacts`), reserved prefix (`.agent-artifacts-`), Pi custom entries (`agent-artifacts.*`), viewer copy/title (`Agent artifacts`), runtime error ID (`agent-artifacts-runtime-error`), examples, and docs use `agent-artifacts` with zero active `pi-artifacts`/`PI_ARTIFACTS` leftovers (excluding historical `docs/features/artifacts-plan.md`).
- **AC2 — Single shared HTTP service, builder, store, and viewer frontend.** `src/` contains the sole HTTP server, revision store, HTML/React/Markdown preview builder, and browser viewer; `src/` has zero Pi SDK or Hermes imports; both Pi and Hermes adapters publish to and read from the same running HTTP server and render in the same browser viewer.
- **AC3 — Pi adapter parity after rename.** Pi extension (`adapters/pi/artifacts.ts` -> `dist/extensions/{artifacts.js,index.js}`) registers `artifact_publish`, `artifact_list`, `artifact_get`, `/artifacts`, and `session_start`/`session_tree`/`before_agent_start` hooks; maintains branch-aware scoping (`agent-artifacts.ref.v1` + `artifact_publish` `toolResult`), external session workDir guidance, exact tool schemas/outputs, and Pi runtime replacement safety.
- **AC4 — Native Hermes Agent plugin registration and tools.** `adapters/hermes/agent_artifacts/` ships valid `plugin.yaml` (`manifest_version: 2`, `api_version: 1`, `name: agent-artifacts`, `provides_tools`, `provides_hooks`, `config_schema`, zero pip dependencies) and `__init__.py` exposing `register(ctx)` that registers `artifact_publish`, `artifact_list`, `artifact_get` (toolset `"agent-artifacts"`), `pre_llm_call` guidance hook, `/artifacts` slash command, and bundled skill via `ctx.register_skill("agent-artifacts", ...)`. Tool handlers accept `(args: dict, **kwargs)`, always return JSON strings (including structured error JSON), and never raise uncaught exceptions.
- **AC5 — Hermes file capture, restore, and validation parity.** Hermes plugin enforces identical validation to Pi: ordinary files only, symlink rejection across all path components, containment under `dirname(entrypoint)`, reserved path rejection (`manifest.json`, `.agent-artifacts-*`), duplicate path rejection, entrypoint inclusion, `maxFiles`/`maxFileBytes`/`maxTotalBytes` limits, idempotent retry on transient connection failure with preserved `requestId`, 65,536-byte text budget (`sourceTextTruncated`) with binary omission on `artifact_get`, and atomic restore into a nonexistent destination leaving rejected empty/non-empty destinations byte-for-byte unchanged.
- **AC6 — Hermes session scoping and durability.** Hermes session references (`refs.py` SQLite WAL) persist across reloads, isolate separate `session_id`s (fallback `conversation_id` -> `task_id` -> `"default"`), order newest reference first, deduplicate per artifact ID to latest referenced revision, supply `parentRevision` on update, reject unreferenced IDs on update/`artifact_get`/`/artifacts <id>`, and never write runtime state inside the plugin install tree.
- **AC7 — Immutable revisions, failure retention, concurrency, and crash recovery.** Preserved end-to-end on the shared service: HTML/React/Markdown builds (bundled `react`, `react-dom`, `lucide-react`, `recharts`, `@tailwindcss/browser`, `marked`, zero mandatory CDN), immutable revision storage, binary byte preservation, sanitized build diagnostics (no server paths), failed build/invalid write/abort/real filesystem write fault retaining prior revisions unchanged, concurrent publish serialization + `requestId` idempotency/conflict detection, interrupted staging cleanup, and `flock` crash ownership recovery.
- **AC8 — Shared browser viewer accessibility and cross-adapter catalog.** Viewer shows artifacts published from both Pi and Hermes in one gallery, supports Latest vs pinned revision switching, Source/Preview switching, stable DOM focus across SSE/metadata refreshes, stale-fetch guards, reverse-proxy URL prefixing, and disconnected/reconnecting banner while retaining last preview.
- **AC9 — Unauthenticated loopback HTTP, diagnostic hygiene, and project-tree protection.** `POST /api/artifacts/publish` succeeds without an `Authorization` header; `Store.start()` creates no `publish-token` file; `tokenFile` is rejected as an unknown config field; default `bindAddress` remains `127.0.0.1`; browser/tool diagnostics expose no server filesystem paths or live environment secrets. Guidance, writes, publishing, and rejected restores from both adapters leave tracked and untracked project files unchanged in inventory and SHA256 digests.
- **AC10 — Bundled shared skill.** `skills/agent-artifacts/SKILL.md` documents Pi and Hermes usage (workDir, `artifact_publish`/`artifact_list`/`artifact_get`, HTML/React/Markdown, Archify standalone HTML convention, update/restore, loopback/no-sandbox posture) without host-specific hardcoded URLs; packaged into Nix output and registered by Hermes plugin via `ctx.register_skill()`.
- **AC11 — Nix packaging and pure Home Manager verification.** `flake.nix` builds `packages.x86_64-linux.default` (`agent-artifacts`) containing `$out/bin/agent-artifacts`, `dist/{service,viewer,extensions}`, `hermes-plugin/` (with `skills/agent-artifacts/SKILL.md`), and `skills/agent-artifacts/SKILL.md`. `nix/home-manager.nix` defines `services.agent-artifacts` with `enable`, `package`, `bindAddress`, `port`, `publicUrl`, `serviceUrl`, `dataDir`, `workDir`, `limits` (`maxFileBytes = 5242880`), `enablePiExtension`, `enablePiSkill`, and `enableHermesPlugin` (all three default `false`, no `tokenFile` option). Pure `nix flake check` asserts disabled state, defaults, all option overrides, non-default `package` propagation across `ExecStart` and all three opt-in links, and packaged file presence.
- **AC12 — Documentation, AGENTS.md lock fix, and E2E journey.** `README.md`, `docs/artifacts.md`, `docs/deployment.md`, `docs/testing.md`, `examples/*`, and `AGENTS.md` reflect `agent-artifacts`, both adapters, shared skill, `E1–E11/V1`, dynamic `<git dir>/e2e-feature-build.lock` path, and preserve the required E2E timing policy verbatim. Full checks `C1`, `C2`, `U`, `B`, `I`, `CV`, `N1`, `N2`, `E1–E11/V1` pass with sanitized evidence and manual screenshot review.

## Architecture and Design

### Directory Layout
```text
src/
  shared/      config.ts, contracts.ts, files.ts        # Agent-neutral Node shared core
  service/     cli.ts, server.ts, store.ts              # Single HTTP server + immutable store + SSE
  build/       preview.ts                               # Single HTML/React/Markdown preview builder
  viewer/      index.html, main.ts, state.ts, viewer.css # Single browser frontend
adapters/
  pi/          artifacts.ts, refs.ts                    # Pi ExtensionAPI adapter -> dist/extensions/
  hermes/
    agent_artifacts/
      plugin.yaml                                       # Hermes manifest v2
      __init__.py                                       # register(ctx) wiring
      schemas.py                                        # Tool JSON schemas (artifact_publish/list/get)
      config.py                                         # Shared config.json loader (matches src/shared/config.ts)
      client.py                                         # Stdlib HTTP client + idempotent retry
      files.py                                          # Symlink-safe capture + atomic restore
      refs.py                                           # SQLite WAL per-session artifact reference store
      tools.py                                          # Tool handlers, pre_llm_call hook, /artifacts command
skills/
  agent-artifacts/
    SKILL.md                                            # Single shared skill source
nix/
  home-manager.nix                                      # services.agent-artifacts HM module
examples/      config.json, foreground.sh, home-manager.nix, traefik.yaml
scripts/       build.mjs, check-environment.mjs, discover.mjs, doc-contract.mjs, e2e.mjs, environment.mjs, test.mjs
tests/
  unit/        artifacts.test.ts, contracts.test.ts
  integration/ service.test.ts, extension.test.ts
  hermes/      test_plugin_unit.py, test_plugin_integration.py
  e2e/         focus.mjs, journey.spec.mjs, playwright.config.mjs
  fixtures/    filesystem-fault.mjs, helpers.ts, journey-types.ts, journey.mjs, service-process.ts
```

### Entry Paths
1. **Service CLI:** `agent-artifacts serve [--config <path>]` (`dist/service/cli.js`) -> `loadConfig()` (`--config` > `AGENT_ARTIFACTS_CONFIG` > `$XDG_CONFIG_HOME/agent-artifacts/config.json` > `~/.config/agent-artifacts/config.json`) -> `startService()` -> binds `bindAddress:port`, acquires `flock` `.owner.lock`, cleans `staging/`, prints JSON `{event:"ready", address, publicUrl}`.
2. **Shared HTTP & Viewer Routes:**
   - `POST <prefix>/api/artifacts/publish` (JSON body, no HTTP auth)
   - `GET <prefix>/api/artifacts`
   - `GET <prefix>/api/artifacts/:id`
   - `GET <prefix>/api/artifacts/:id/revisions/:n`
   - `GET <prefix>/api/artifacts/:id/revisions/:n/source/:path` (`?download=1` or binary -> `Content-Disposition: attachment`)
   - `GET <prefix>/api/events` (SSE `ready`, `published`, `: heartbeat`)
   - `GET <prefix>/preview/:id/latest` (302 -> latest revision entrypoint, `no-store`)
   - `GET <prefix>/preview/:id/:n/:path` (immutable preview bytes)
   - `GET <prefix>/`, `GET <prefix>/a/:id`, `GET <prefix>/viewer.js`, `GET <prefix>/viewer.css`
3. **Pi Adapter:** `package.json` `pi.extensions: ["./dist/extensions/artifacts.js"]` and HM symlink `~/.pi/agent/extensions/agent-artifacts` -> `${pkg}/lib/agent-artifacts/dist/extensions` (`index.js` re-exports `artifacts.js`). Registers `artifact_publish`, `artifact_list`, `artifact_get`, `/artifacts`, and `session_start`/`session_tree`/`before_agent_start`.
4. **Hermes Adapter:** HM symlink `~/.hermes/plugins/agent-artifacts` -> `${pkg}/lib/agent-artifacts/hermes-plugin` (or manual drop-in copy). Hermes discovers `plugin.yaml` and calls `__init__.register(ctx)`:
   - `ctx.register_tool(name=..., toolset="agent-artifacts", schema=..., handler=...)` for `artifact_publish`, `artifact_list`, `artifact_get`.
   - `ctx.register_hook("pre_llm_call", _pre_llm_call)` returning `{"context": guidance}` with `<workDir>/<safeSessionKey>/<artifact-name>`.
   - `ctx.register_command("artifacts", handler=_artifacts_command, description=..., args_hint="[artifact-id]")`.
   - `ctx.register_skill("agent-artifacts", skill_md_path)` when `hasattr(ctx, "register_skill")` and `SKILL.md` exists (checking `Path(__file__).parent / "skills/agent-artifacts/SKILL.md"` first, then repo-relative `../../../skills/agent-artifacts/SKILL.md` for direct source runs).
   - Config path resolution in Hermes: `ctx.get_config().get("config_path")` (non-empty string from `plugins.entries.agent-artifacts.settings.config_path`) > `AGENT_ARTIFACTS_CONFIG` > `$XDG_CONFIG_HOME/agent-artifacts/config.json` > `~/.config/agent-artifacts/config.json`.

### State Transitions
- **Publication lifecycle (shared service):** `client capture (symlink/limit checks)` -> `POST /api/artifacts/publish` (`requestId`, `parentRevision`) -> `per-artifact serialized lock` -> `idempotency check (same requestId + same payload returns committed revision; same requestId + different payload returns 409 CONFLICT)` -> `stage under staging/<tmp>` -> `buildPreview()` (sanitized diagnostics, timeout) -> `atomic move into artifacts/<id>/revisions/<n>` -> `persist requestId record & catalog` -> `broadcast SSE published`. Any failure before atomic commit removes staging dir and leaves prior revisions/digests untouched.
- **Session/branch reference lifecycle:**
  - *Pi:* `artifact_publish` succeeds -> `pi.appendEntry("agent-artifacts.ref.v1", {id, revision})` + `toolResult.details` -> `branchReferences(ctx.sessionManager.getBranch())` reduces active branch entries newest-first, deduplicating per `id` to the active branch's latest revision (branch switches / forks / compaction automatically reflect only active branch refs).
  - *Hermes:* `artifact_publish` succeeds -> SQLite WAL `refs.sqlite3` upserts `(session_key, artifact_id, revision, seq)` in a transaction -> `list_refs(session_key)` orders by `seq DESC`; `get_ref(session_key, artifact_id)` resolves `parentRevision` and scopes `artifact_get`/`/artifacts <id>`. Separate sessions never see each other's unreferenced artifacts.
- **Restore lifecycle (both adapters):** validate target path (non-empty, no symlinks along existing ancestors, target must not exist) -> download exact source bytes from `/api/artifacts/:id/revisions/:n/source/:path` -> write into sibling temporary directory -> atomic rename (`mv -n` / `os.rename` with non-overwrite check) into `restoreTo`. Existing empty or non-empty target fails with `RESTORE_EXISTS` without mutating destination bytes or inventory.
- **Viewer state lifecycle (shared frontend):** `initial load` -> `SSE ready` -> `catalog or artifact view` -> `Latest` auto-advances on `published` SSE event while preserving `Preview`/`Source` tab, selected file (if still present), and stable toolbar DOM focus; `Pinned` stays on pinned revision and shows `Newer revision available` notice without shifting focus; `SSE error` shows reconnecting notice while keeping current preview mounted.

### Configuration Defaults & Limits Parity
Both `src/shared/config.ts` and `adapters/hermes/agent_artifacts/config.py` enforce identical validation and defaults:
- `schemaVersion`: `1`
- `bindAddress`: `"127.0.0.1"`, `port`: `4317`
- `publicUrl`: `"http://127.0.0.1:4317/"`, `serviceUrl`: `"http://127.0.0.1:<port><publicUrl.pathname>"` (path prefixes must match; no credentials/query/fragment)
- `dataDir`: `"$XDG_DATA_HOME/agent-artifacts"`, `workDir`: `"$XDG_STATE_HOME/agent-artifacts/work"` (both must be absolute paths; `tokenFile` removed and rejected as unknown)
- `limits`: `{ maxFiles: 100, maxTotalBytes: 10485760, maxFileBytes: 5242880, buildTimeoutMs: 30000 }`

## Criterion-to-Test Map

| Criterion | Unit | Integration | Nix / Static | E2E / Visual |
| --- | --- | --- | --- | --- |
| AC1 (Clean rename) | U1, U5, U10, U11 | I1, I9, I10 | C1 (`doc-contract` + zero stale `pi-artifacts` guard), C2, N1 | E1–E11 |
| AC2 (Shared server + viewer) | U2–U6, U9 | I2–I4, I10 | C2, B, N2 | E1–E11 |
| AC3 (Pi adapter parity) | U1, U7, U8 | I1, I7, I8 | C2, B | E1–E10 |
| AC4 (Hermes plugin & tools) | U11 (`test_plugin_unit.py`) | I10 (`test_plugin_integration.py`) | C1 (`py_compile` + manifest check), N1, N2 | E11 |
| AC5 (Hermes capture/restore/limits) | U11 | I10 | C1 | E11 |
| AC6 (Hermes session scoping/durability) | U11 | I10 | C1 | E11 |
| AC7 (Immutability/faults/concurrency/crash) | U2, U3, U5, U6 | I2, I3, I5, I6 | B | E2–E6 |
| AC8 (Shared viewer & cross-adapter catalog) | U4, U9 | I4, I9, I10 | B | E2–E5, E9, E11, V1 |
| AC9 (No HTTP auth, hygiene & project-tree safety) | U10, U11 | I8, I9, I10 | C1 | E8–E11 |
| AC10 (Shared skill) | U11 | I10 | C1 (`doc-contract`), N1, N2 | E11 |
| AC11 (Nix package & HM module) | — | — | N1 (`flake check`), N2 (`nix build`) | E1–E11 (runs N2 package) |
| AC12 (Docs, AGENTS.md lock fix, E2E) | — | — | C1, `test:discover` | E1–E11, V1 |

## Tasks

### Wave 1: T1 — Rename to agent-artifacts, share core, and add Hermes plugin

Single coherent task: the rename touches shared config/contracts/packaging/tests simultaneously, and both adapters + docs + E2E depend on the same renamed surface. Splitting would create broken intermediate states; one writer avoids merge conflicts and resource lock contention.

- **Owned files (worktree only):**
  - `package.json`, `package-lock.json` (metadata-only update for `"name": "agent-artifacts"` / `"bin"`, via `npm install --package-lock-only --ignore-scripts` if needed), `tsconfig.json`, `vitest.config.ts`, `biome.json`, `.gitignore`
  - `flake.nix`, `nix/home-manager.nix`
  - `src/{shared,service,build,viewer}/**` (removing `src/shared/refs.ts` after moving to `adapters/pi/refs.ts`)
  - `adapters/pi/{artifacts.ts,refs.ts}` (replacing `extensions/artifacts.ts`)
  - `adapters/hermes/agent_artifacts/{plugin.yaml,__init__.py,schemas.py,config.py,client.py,files.py,refs.py,tools.py}`
  - `skills/agent-artifacts/SKILL.md`
  - `scripts/{build.mjs,check-environment.mjs,discover.mjs,doc-contract.mjs,e2e.mjs,environment.mjs,test.mjs}`
  - `tests/{unit,integration,hermes,e2e,fixtures}/**`
  - `examples/{config.json,foreground.sh,home-manager.nix,traefik.yaml}`
  - `README.md`, `AGENTS.md`, `docs/{artifacts.md,deployment.md,testing.md}`
  - Must NOT modify `docs/features/artifacts-plan.md`, `.pi/`, `/nixfiles`, or anything outside this worktree.
- **Consumes:** Existing Node/TS/Vitest/Playwright/Nix stack from pinned `flake.lock` + `package-lock.json`; Nix `python3` + `pyyaml` (for test/manifest parsing); Nous Research `hermes-agent` plugin v2 contract (`plugin.yaml`, `register(ctx)`, `ctx.register_tool`/`register_hook`/`register_command`/`register_skill`/`get_config`).
- **Produces:** Renamed `agent-artifacts` Nix package (`bin/agent-artifacts`, `lib/agent-artifacts/{dist,hermes-plugin,skills}`), `services.agent-artifacts` Home Manager module, Pi extension, native Python Hermes plugin, shared skill, updated docs/examples/`AGENTS.md`, deterministic unit/integration suites (`U1–U11`, `I1–I10`), and packaged E2E journey (`E1–E11/V1`).
- **Required unit gate:** `nix develop --command npm run test:unit` (runs all Vitest unit tests `U1–U10` AND Python Hermes unit tests `U11`).
- **Other required checks:** `C1`, `C2`, `B`, `I` (`I1–I10`), `CV`, `N1`, `N2`, `E` (`E1–E11`), `V1`.

## Verification, Commands, and Environment Recipe

### Environment Recipe
- **Nix devShell (`flake.nix`):** `pkgs.nodejs_22`, `pkgs.util-linux`, `pkgs.chromium`, `pkgs.playwright-driver.browsers`, `pkgs.dejavu_fonts`, and `pkgs.python3.withPackages (ps: [ ps.pyyaml ])`.
- **Env vars in devShell:** `PLAYWRIGHT_BROWSERS_PATH`, `PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD="1"`, `AGENT_ARTIFACTS_CHROMIUM="${pkgs.chromium}/bin/chromium"`.
- **Isolated test state (`scripts/environment.mjs`):** disposable `HOME`, `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`, `XDG_CACHE_HOME`, `PI_CODING_AGENT_DIR`, `PI_CODING_AGENT_SESSION_DIR`, and `HERMES_HOME` under `.artifacts-checks/`. Unsets any live `AGENT_ARTIFACTS_CONFIG`/`PI_ARTIFACTS_CONFIG`.
- **Build/check lock:** `flock "$(git rev-parse --git-dir)/e2e-feature-build.lock" <command>` (acquire once at top level; never nest).
- **Resource claim (if qex declared):** `2 CPU / 4 GiB RAM` max for the local isolated Nix + Playwright E2E stack (`workers: 1`, `maxWorkers: 1`).

### Exact Commands
Run each step from the worktree root under the shared worktree lock (without nesting):

```bash
# Setup & discovery (verifies Nix store node_modules, Chromium, Playwright, python3+yaml, and U1-U11/I1-I10/E1-E11/V1)
nix develop --command node scripts/check-environment.mjs
nix develop --command npm run test:discover

# C1: Biome lint/format + doc/rename contract checks + Python syntax/manifest checks (no writes)
nix develop --command npm run lint

# C2: TypeScript typecheck covering src/, adapters/pi/, scripts/**/*.mjs, tests/, vitest.config.ts
nix develop --command npm run typecheck

# U: All unit tests (Vitest U1–U10 + Python Hermes U11)
nix develop --command npm run test:unit

# B: Build dist/{service,viewer,extensions} and stage/verify Hermes plugin assets
nix develop --command npm run build

# I: All deterministic integration tests (Vitest I1–I9 + Python Hermes I10 against real HTTP service)
nix develop --command npm run test:integration

# CV: Full coverage run (Vitest U+I with V8 coverage over src/ and adapters/pi/ + Python Hermes U11+I10)
nix develop --command npm run test:coverage

# N1: Pure Nix flake checks (package build + Home Manager module evaluation assertions)
nix flake check --print-build-logs

# N2: Pin immutable Nix package for E2E journey
nix build .#default --out-link .artifacts-checks/package --print-build-logs

# E + V1: Full isolated packaged E2E journey (E1–E11 + screenshot inspection V1)
nix develop --command node scripts/e2e.mjs --package .artifacts-checks/package --evidence .artifacts-checks/e2e
```

### E2E Journey Windows (`E1–E11 / V1`)
1. **Window 1 — Packaging & startup (`E1`):** Verify immutable `/nix/store/` package identity (`bin/agent-artifacts`, `lib/agent-artifacts/dist/extensions`, `lib/agent-artifacts/hermes-plugin`, `lib/agent-artifacts/skills/agent-artifacts/SKILL.md`) before and after run; start packaged `agent-artifacts serve --config ...` on dynamic loopback port with isolated `HOME`/`XDG_*`/`PI_*`/`HERMES_HOME`.
2. **Window 2 — Pi adapter & shared viewer lifecycle (`E2–E10`):** Preserve all existing E2–E10 assertions against the renamed `agent-artifacts` service and Pi extension (adapted for unauthenticated HTTP publish): HTML/React/Markdown publish with local assets & binaries, live SSE refresh while preserving toolbar focus, pinned vs Latest navigation, build failure retaining prior revision, source/preview switching, Pi session branching + fresh Pi runtime replacement, atomic restore + rejected destination preservation, reverse proxy with path prefix, unauthenticated `POST /api/artifacts/publish` + absence of `publish-token`, and project-tree digest invariance.
3. **Window 3 — Hermes adapter & cross-adapter shared viewer (`E11`):** Inside the same isolated E2E run against the **same running packaged HTTP service**:
   - Load `<package>/lib/agent-artifacts/hermes-plugin` via Nix `python3`, parse `plugin.yaml`, run `register(ctx)`, verify `artifact_publish`/`artifact_list`/`artifact_get`, `pre_llm_call`, `/artifacts`, and bundled `SKILL.md` registration.
   - Invoke `pre_llm_call` for `session-hermes-1`, write working files under the returned session workDir (leaving project dir untouched), publish an HTML artifact and a React/TSX artifact (using `lucide-react`/`recharts`/Tailwind + local binary image) via `artifact_publish`.
   - Verify `artifact_list` and `artifact_get` isolation between `session-hermes-1` and `session-hermes-2`, update revision 2 (`parentRevision: 1`), trigger a failing build and confirm revision 2 stays intact, run `/artifacts` and `/artifacts <id>`, and verify byte-exact restore + rejected existing destination preservation.
   - Open the shared browser gallery in Chromium Playwright and assert BOTH Pi-published and Hermes-published artifacts appear in the same viewer (`Agent artifacts`), open the Hermes React artifact, verify rendered DOM + interactive state + live SSE update on a new Hermes publish + Source/Preview switch + pinned revision, and assert sanitized error diagnostics without server path leakage.
4. **Window 4 — Visual inspection (`V1`):** Capture desktop and narrow/mobile screenshots of the renamed `Agent artifacts` gallery (showing Pi + Hermes artifacts) and artifact view (Preview & Source); manually inspect for clipped controls and unreadable text and record findings in evidence.

## Approval

- **Status:** APPROVED by the user.
- **Revision:** rev 2
- **Prior design decisions answered via `ask_user`:**
  1. Hermes plugin target & architecture: `Nous Research Hermes Agent — native Python plugin (Recommended)`
  2. Rename backwards compatibility: `Clean cutover to agent-artifacts (Recommended)`
  3. Bundled shared skill: `Bundle shared agent-artifacts skill in repo + Hermes plugin (Recommended)`
  4. User revision directive after rev 1: `remove auth from the http serve` (incorporated as D7 in rev 2).
- **Approval question:** `Do you approve docs/features/agent-artifacts-plan.md (rev 2) for implementation handoff?`
- **Explicit user answer:** `Approve the plan (rev 2)`
