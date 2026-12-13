---
name: agent-artifacts
description: Publish, inspect, and restore immutable HTML, React/TSX, and Markdown artifacts using the shared agent-artifacts service from Pi or Hermes Agent.
---

# agent-artifacts

Use `artifact_publish`, `artifact_list`, `artifact_get`, and `/artifacts [id]` to publish immutable HTML, React/TSX, and Markdown snapshots to the running `agent-artifacts` HTTP service and view them in a browser.

## Working Files

- Write new artifact working files under the session work directory provided in your runtime guidance (`<workDir>/<session>/<artifact-name>/`) so the user's project repository stays clean.
- Put Archify diagrams, explainers, and code-analysis workbenches under `~/.cache/archify/<project-name>/`, and publish any generated standalone HTML with `artifact_publish` (`kind: "html"`).
- Always pass an **explicit** `files` list to `artifact_publish` containing the `entrypoint` and every local CSS, JS/TS/TSX, image, or data asset it imports or references.
- Relative asset URLs resolve from the entrypoint's directory. Globs, symlinks, duplicate normalized paths, and paths escaping the entrypoint directory are rejected.
- Default limits: `100` files, `10 MiB` total decoded bytes, `5 MiB` per file, `30s` build timeout.

## Artifact Kinds

- **`html`**: Complete HTML/CSS/JS bundles with local relative assets.
- **`react`**: TSX/JSX entrypoint with a `export default` component. Allowed bare imports: `react`, `react-dom`, `lucide-react`, `recharts`, and their public subpaths. `@tailwindcss/browser` utilities are bundled automatically.
- **`markdown`**: CommonMark/GFM rendered with local typography styles and relative image assets; original Markdown remains available in Source view.

## Tools & Commands

- `artifact_publish({ id?, title, kind, entrypoint, files })`: Captures files once and publishes an immutable revision. Omit `id` for a new artifact; pass an active session/branch-referenced `id` to publish a new revision. Returns `previewUrl` (Latest redirect) and `revisionUrl` (pinned direct preview).
- `artifact_list({})`: Lists the active session/branch's referenced artifacts (newest reference first).
- `artifact_get({ id, revision?, restoreTo? })`: Reads saved source metadata and UTF-8 text (truncated at `65536` bytes total for text; binary files omit `text`). Pass `restoreTo` to atomically restore exact original bytes into a **non-existent** directory.
- `/artifacts [id]`: Prints the gallery URL or a pinned revision URL for a referenced artifact.

## Security & Operations

- Previews run **trusted code** without an iframe sandbox. Only publish code you trust.
- Neither the Pi extension nor the Hermes plugin starts the HTTP daemon automatically. Start `agent-artifacts serve` separately (or via Home Manager systemd user service) and configure `AGENT_ARTIFACTS_CONFIG` (or Hermes `plugins.entries.agent-artifacts.settings.config_path`).
