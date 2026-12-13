import { writeFile } from "node:fs/promises";
import { join } from "node:path";
import {
  createEventBus,
  createExtensionRuntime,
  type ExtensionContext,
  SessionManager,
} from "@earendil-works/pi-coding-agent";
import { afterEach, describe, expect, it, vi } from "vitest";
import artifacts from "../../adapters/pi/artifacts";
import { loadExtensionFromFactory } from "../../node_modules/@earendil-works/pi-coding-agent/dist/core/extensions/loader.js";
import { configuration, root } from "../fixtures/helpers";

const originalConfig = process.env.AGENT_ARTIFACTS_CONFIG;
afterEach(() => {
  if (originalConfig === undefined) delete process.env.AGENT_ARTIFACTS_CONFIG;
  else process.env.AGENT_ARTIFACTS_CONFIG = originalConfig;
});
async function setup() {
  const dir = await root();
  const config = await configuration(dir);
  process.env.AGENT_ARTIFACTS_CONFIG = config.path;
  const session = SessionManager.create(dir, join(dir, "sessions"));
  session.appendMessage({ role: "user", content: "create an artifact", timestamp: Date.now() });
  return { dir, config, session };
}
type Guidance = { message: { customType: string; content: string; display: boolean } };
async function loadGuidance(dir: string) {
  const extension = await loadExtensionFromFactory(
    artifacts,
    dir,
    createEventBus(),
    createExtensionRuntime(),
  );
  const handler = extension.handlers.get("before_agent_start")![0];
  return async (session: SessionManager) => {
    const ctx = { cwd: dir, sessionManager: session } as unknown as ExtensionContext;
    return (await handler({}, ctx)) as Guidance | undefined;
  };
}
function persist(session: SessionManager, result: Guidance) {
  expect(result.message).toMatchObject({ customType: "agent-artifacts.guidance", display: false });
  return session.appendCustomMessageEntry(
    result.message.customType,
    result.message.content,
    result.message.display,
  );
}

describe("artifacts guidance in the active persisted context", () => {
  it("injects once across prompts, reload and resume while preserving publishing and security guidance", async () => {
    const f = await setup();
    const guidance = await loadGuidance(f.dir);
    const first = (await guidance(f.session))!;
    expect(first.message.content).toContain(
      join(f.config.data.workDir, f.session.getSessionId(), "<artifact-name>"),
    );
    for (const text of [
      "explicit file list including every local import/asset",
      "React/TSX default-exported components",
      "Published snapshots are immutable",
      "No sandbox: previews run trusted code",
      "No daemon is started",
      "In-memory sessions cannot resume",
    ])
      expect(first.message.content).toContain(text);
    persist(f.session, first);
    f.session.appendMessage({ role: "user", content: "next prompt", timestamp: Date.now() });
    expect(await guidance(f.session)).toBeUndefined();
    expect(await (await loadGuidance(f.dir))(f.session)).toBeUndefined();
    const resumed = SessionManager.open(f.session.getSessionFile()!);
    expect(await (await loadGuidance(f.dir))(resumed)).toBeUndefined();
  });

  it("uses the selected branch and session, including tree navigation, switching and forks", async () => {
    const f = await setup();
    const guidance = await loadGuidance(f.dir);
    const before = f.session.getLeafId()!;
    const first = (await guidance(f.session))!;
    const withGuidance = persist(f.session, first);
    const other = SessionManager.inMemory(f.dir);
    const otherFirst = (await guidance(other))!;
    expect(otherFirst.message.content).toContain(join(f.config.data.workDir, other.getSessionId()));
    persist(other, otherFirst);
    expect(await guidance(other)).toBeUndefined();
    expect(await guidance(f.session)).toBeUndefined();
    f.session.branch(before);
    expect(await guidance(f.session)).toEqual(first);
    f.session.branch(withGuidance);
    expect(await guidance(f.session)).toBeUndefined();
    const fork = SessionManager.forkFrom(f.session.getSessionFile()!, f.dir, join(f.dir, "forks"));
    const forkFirst = (await guidance(fork))!;
    expect(forkFirst.message.content).toContain(join(f.config.data.workDir, fork.getSessionId()));
    expect(forkFirst.message.content).not.toBe(first.message.content);
    persist(fork, forkFirst);
    expect(await guidance(fork)).toBeUndefined();
    expect(await guidance(f.session)).toBeUndefined();
  });

  it("reinjects after compaction loses guidance but skips it when compaction retains it", async () => {
    const f = await setup();
    const guidance = await loadGuidance(f.dir);
    const first = (await guidance(f.session))!;
    const kept = persist(f.session, first);
    f.session.appendCompaction("earlier summary", kept, 100);
    expect(await guidance(f.session)).toBeUndefined();
    const later = f.session.appendMessage({ role: "user", content: "later", timestamp: Date.now() });
    f.session.appendCompaction("artifact discussion summarized", later, 100);
    expect(f.session.getBranch().some((entry) => entry.id === kept)).toBe(true);
    expect(await guidance(f.session)).toEqual(first);
    persist(f.session, (await guidance(f.session))!);
    expect(await guidance(f.session)).toBeUndefined();
  });

  it("reinjects guidance omitted or replaced by persisted context edits", async () => {
    const f = await setup();
    const guidance = await loadGuidance(f.dir);
    const first = (await guidance(f.session))!;
    const id = persist(f.session, first);
    f.session.appendContextEdit(id, null);
    expect(await guidance(f.session)).toEqual(first);
    const replacement = persist(f.session, first);
    f.session.appendContextEdit(replacement, { content: "outdated guidance" });
    expect(await guidance(f.session)).toEqual(first);
  });

  it("refreshes a changed workDir and preserves missing/invalid config behavior", async () => {
    const f = await setup();
    const guidance = await loadGuidance(f.dir);
    const first = (await guidance(f.session))!;
    persist(f.session, first);
    const workDir = join(f.dir, "changed-work");
    await writeFile(f.config.path, JSON.stringify({ ...f.config.data, workDir }));
    const changed = (await guidance(f.session))!;
    expect(changed.message.content).toContain(join(workDir, f.session.getSessionId()));
    persist(f.session, changed);
    expect(await guidance(f.session)).toBeUndefined();
    delete process.env.AGENT_ARTIFACTS_CONFIG;
    const defaults = (await guidance(f.session))!;
    expect(defaults.message.content).toContain("agent-artifacts/work");
    persist(f.session, defaults);
    expect(await guidance(f.session)).toBeUndefined();
    process.env.AGENT_ARTIFACTS_CONFIG = join(f.dir, "missing-config.json");
    await expect(guidance(f.session)).rejects.toThrow();
    process.env.AGENT_ARTIFACTS_CONFIG = f.config.path;
    await writeFile(f.config.path, "{");
    await expect(guidance(f.session)).rejects.toThrow("Configuration contains invalid JSON");
  });

  it("never spawns a daemon when the artifact service is unreachable", async () => {
    const f = await setup();
    const src = join(f.dir, "index.html");
    await writeFile(src, "<h1>Hi</h1>");
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("connect ECONNREFUSED"));
    try {
      const extension = await loadExtensionFromFactory(
        artifacts,
        f.dir,
        createEventBus(),
        createExtensionRuntime(),
      );
      const publishTool = extension.tools.get("artifact_publish")!;
      const ctx = { cwd: f.dir, sessionManager: f.session } as unknown as ExtensionContext;
      await expect(
        publishTool.definition.execute(
          "call",
          { title: "Test", kind: "html", entrypoint: src, files: [src] },
          undefined,
          undefined,
          ctx as any,
        ),
      ).rejects.toThrow("Artifact service unavailable");
      expect(fetchSpy).toHaveBeenCalledTimes(2);
    } finally {
      fetchSpy.mockRestore();
    }
  });
});
