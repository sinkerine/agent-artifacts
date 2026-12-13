# Configuration and operation

Only x86_64-linux is verified by the package definition; other systems are unverified. Installation/build dependencies come through Nix. No activation, DNS/firewall changes, live profile edits or deployment is performed by this repository's tests.

One JSON file configures the service, Pi extension, and Hermes plugin. Selection precedence: service `--config <path>` (or Hermes `plugins.entries.agent-artifacts.settings.config_path`), `AGENT_ARTIFACTS_CONFIG`, then `$XDG_CONFIG_HOME/agent-artifacts/config.json` (fallback `~/.config/agent-artifacts/config.json`). Explicit/environment-selected missing files fail clearly; an absent default file uses defaults. File fields override defaults. Unknown/malformed fields fail.

| Field | Default |
| --- | --- |
| schemaVersion | 1 |
| bindAddress | 127.0.0.1; external/IPv6 binding requires explicit configuration |
| port | 4317; 0 binds a dynamic test port reported in ready JSON |
| publicUrl | http://127.0.0.1:4317; absolute HTTP(S) URL with optional prefix, normalized trailing slash |
| serviceUrl | derived loopback host, configured port and public prefix; may explicitly select another internal endpoint |
| dataDir | $XDG_DATA_HOME/agent-artifacts or ~/.local/share/agent-artifacts |
| workDir | $XDG_STATE_HOME/agent-artifacts/work or ~/.local/state/agent-artifacts/work |
| limits.maxFiles | 100 |
| limits.maxTotalBytes | 10485760 |
| limits.maxFileBytes | 5242880 |
| limits.buildTimeoutMs | 30000 |

Paths must be absolute. URLs cannot contain credentials/query/fragment. serviceUrl and publicUrl must have the same prefix. Adapters publish to serviceUrl; every viewer link uses publicUrl. Remote clients need a reachable public URL: client localhost refers to the client, not the remote service. There is no domain inference or hardcoded deployment hostname. Port 0 does not rewrite a separately configured public URL; a test harness reads readiness and writes its actual reachable addresses.

## Foreground and proxy

See [examples/config.json](../examples/config.json) and [examples/foreground.sh](../examples/foreground.sh). Replace paths, then run `agent-artifacts serve --config /absolute/config.json`; ensure Pi and Hermes have the same `AGENT_ARTIFACTS_CONFIG` (or Hermes `config_path` setting). No daemon starts from adapter registration. Occupied ports exit nonzero. SIGTERM/SIGINT finishes or cancels pre-commit work, closes HTTP/SSE and releases ownership.

A reverse proxy controls domain, TLS, authentication and access policy. Preserve the configured path prefix on upstream requests, including /preview, /api/events, source/download and shell asset routes. Disable SSE buffering and allow persistent event streams; do not cache shell/API/event responses. Preview/source revision bytes can be cached immutably. The [generic Traefik example](../examples/traefik.yaml) uses operator-supplied hostname/backend/prefix without changing any existing router. It has no strip-prefix middleware. Traefik flushes streaming responses immediately; response forwarding is configured explicitly.

Generated code is trusted browser content and runs in an ordinary unsandboxed iframe. No microVM/container/runtime sandbox exists. HTML/Markdown may include active markup. There is no built-in HTTP authentication: default bind is loopback (`127.0.0.1`), and operators exposing the service beyond loopback must enforce access control at a dedicated operator-controlled origin/access gateway appropriate to their trust policy.

## Home Manager

The flake exports packages.x86_64-linux.default, devShells.x86_64-linux.default, homeManagerModules.default and package/module checks. The package contains `bin/agent-artifacts`, `lib/agent-artifacts/dist/{service,viewer,extensions}`, `lib/agent-artifacts/hermes-plugin`, and `lib/agent-artifacts/skills/agent-artifacts/SKILL.md`, with immutable runtime libraries. Runtime Pi and Hermes peers remain host-provided.

[examples/home-manager.nix](../examples/home-manager.nix) shows importing the module. Options under `services.agent-artifacts` are `enable`, `mode`, `package`, `bindAddress`, `port`, `publicUrl`, `serviceUrl`, `dataDir`, `workDir`, `limits`, `enablePiExtension`, `enablePiSkill`, and `enableHermesPlugin` (the three adapter toggles are `false` by default). Defaults match the table; Home Manager expands user XDG paths. Enabling generates config, installs the package and, with `mode = "standalone"` (default) or `"server"`, adds a restart-on-failure user service. `mode = "client"` adds no service and requires `serviceUrl`: adapters on that host publish to a server on another host (set `publicUrl` and `serviceUrl` to the server's reachable URL, e.g. its HTTPS gateway). The server has no publish token, so restrict who can reach it at the network or proxy layer. Explicitly enabled adapter toggles link only `~/.pi/agent/extensions/agent-artifacts/`, `~/.pi/agent/skills/agent-artifacts/`, and `~/.hermes/plugins/agent-artifacts/`; they never own unrelated Pi or Hermes configuration files. `home.sessionVariables.AGENT_ARTIFACTS_CONFIG` points to the generated file. Restart Pi or Hermes after operator activation so both discover that path.

Pure module checks evaluate disabled, enabled, adapter-disabled and overridden options/config/command paths without activation. Applying a Home Manager configuration remains an operator step, outside this implementation. No /nixfiles or live profile changes are part of the feature.

For upgrades, stop the single writer, back up dataDir, review schema compatibility, switch package and restart. Schema version 1 reconstructs indexes from immutable manifests; there is no database migration or automatic deletion. Multi-writer and network-filesystem operation are unsupported. See [backup and recovery](artifacts.md).
