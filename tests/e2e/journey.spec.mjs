import { execFileSync } from "node:child_process";
import { cp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { expect, test } from "@playwright/test";
import { digestTree, journey } from "../fixtures/journey.mjs";
import { metadataFocus } from "./focus.mjs";

const svg =
  '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24"><rect width="24" height="24" fill="red"/></svg>';
/** @returns {Record<string, string>} */
const html = (label = "Count") => ({
  "index.html": `<!doctype html><html><head><link rel="stylesheet" href="style.css"></head><body><h1>${label}</h1><button id="counter">0</button><img alt="Local image" src="image.svg"><script src="app.js"></script></body></html>`,
  "style.css": "h1{color:rgb(120, 30, 40)}",
  "app.js":
    "document.querySelector('#counter').onclick=e=>e.target.textContent=String(Number(e.target.textContent)+1)",
  "image.svg": svg,
});
const react = (
  body = "<><h1 className='text-red-500'>React counter</h1><button onClick={()=>setCount(count+1)}>Count {count}</button><Heart aria-label='Heart icon'/><BarChart width={220} height={100} data={[{name:'a',value:3},{name:'b',value:5}]}><Bar dataKey='value'/></BarChart><img src={image} alt='React local image'/></>",
) => ({
  "main.tsx": `import React,{useState} from 'react';import {Heart} from 'lucide-react';import {BarChart,Bar} from 'recharts';import image from './image.svg';import './style.css';export default function App(){const [count,setCount]=useState(0);return ${body}}`,
  "style.css": "button{padding:12px}",
  "image.svg": svg,
});
/** @param {string} path @returns {Promise<string[]>} */
async function files(path) {
  const out = [];
  for (const e of await readdir(path, { withFileTypes: true })) {
    if (e.isDirectory()) out.push(...(await files(join(path, e.name))));
    else out.push(join(path, e.name));
  }
  return out;
}
/** @template {import("../fixtures/journey-types.ts").ToolName} N
 * @param {import("../fixtures/journey-types.ts").PiRecord[]} records @param {N} name
 * @returns {import("../fixtures/journey-types.ts").ToolEvent<N>} */
function tool(records, name) {
  const event = records.findLast((r) => r.type === "tool_execution_end" && r.toolName === name);
  expect(event, `actual ${name} tool event`).toBeTruthy();
  if (!event?.result) throw Error(`Missing ${name} result`);
  return /** @type {import("../fixtures/journey-types.ts").ToolEvent<N>} */ (event);
}
test("E1–E11 / V1 packaged agent-artifacts journey", async ({ browser }) => {
  /** @type {Awaited<ReturnType<typeof journey>>} */
  let harness;
  /** @type {{harness?: Awaited<ReturnType<typeof journey>>, context?: import("@playwright/test").BrowserContext}} */
  const resources = {};
  /** @type {{id: string, expected: string, actual: string, durationMs: number}[]} */
  const steps = [];
  /** @type {{url: string, resource: string, allowed: boolean}[]} */
  const network = [];
  /** @type {{type: string, text: string}[]} */
  const consoleLog = [];
  /** @param {string} id @param {string} expected @param {() => Promise<void>} fn */
  const step = async (id, expected, fn) =>
    test.step(id, async () => {
      const start = Date.now();
      try {
        await fn();
        steps.push({ id, expected, actual: "Assertions passed", durationMs: Date.now() - start });
      } catch (e) {
        steps.push({
          id,
          expected,
          actual: e instanceof Error ? e.message : String(e),
          durationMs: Date.now() - start,
        });
        throw e;
      } finally {
        if (harness) await writeFile(join(harness.root, "steps.json"), JSON.stringify(steps, null, 2));
      }
    });
  /** @type {import("@playwright/test").BrowserContext} */
  let context;
  /** @type {import("@playwright/test").Page} */
  let page;
  /** @type {import("@playwright/test").Page} */
  let pinned;
  /** @type {import("../../src/shared/contracts.ts").ArtifactRevision} */
  let htmlArtifact;
  /** @type {import("../../src/shared/contracts.ts").ArtifactRevision} */
  let reactArtifact;
  /** @type {import("../../src/shared/contracts.ts").ArtifactRevision} */
  let markdownArtifact;
  let sessionSnapshot = "";
  /** @type {Record<string, string>} */
  const knownDigests = {};
  /** @type {Record<string, string>} */
  let initialProjectA = {};
  /** @type {Record<string, string>} */
  let initialProjectB = {};
  /** @param {string} id @param {number} [revision] */
  const viewerUrl = (id, revision) =>
    revision ? `${harness.publicUrl}a/${id}?revision=${revision}` : `${harness.publicUrl}a/${id}`;
  /** @param {import("@playwright/test").Page} target */
  const frame = (target) => target.frameLocator("iframe");
  async function saved() {
    return digestTree(join(harness.config.dataDir, "artifacts"));
  }
  /** @param {Record<string, string>} previous */
  async function unchanged(previous) {
    const next = await saved();
    for (const [path, hash] of Object.entries(previous)) expect(next[path], path).toBe(hash);
  }
  try {
    await step("E1", "Isolated packaged service health and actual Pi extension loaded", async () => {
      harness = await journey();
      resources.harness = harness;
      context = await browser.newContext({ viewport: { width: 1440, height: 900 }, colorScheme: "light" });
      resources.context = context;
      await context.route("**/*", (route) => {
        const u = new URL(route.request().url());
        network.push({
          url: u.href,
          resource: route.request().resourceType(),
          allowed: u.hostname === "127.0.0.1",
        });
        if (u.hostname !== "127.0.0.1") return route.abort();
        return route.continue();
      });
      page = await context.newPage();
      context.on("page", (p) => p.on("console", (m) => consoleLog.push({ type: m.type(), text: m.text() })));
      page.on("console", (m) => consoleLog.push({ type: m.type(), text: m.text() }));
      expect((await (await fetch(`${harness.internal}health`)).json()).status).toBe("ok");
      initialProjectA = await digestTree(harness.projectA);
      initialProjectB = await digestTree(harness.projectB);
      const result = await harness.pi([{ name: "artifact_list", args: {} }]);
      expect(tool(result, "artifact_list").result.details).toEqual({ artifacts: [] });
    });
    await step("E2", "Empty/missing states and /artifacts command opens configured gallery", async () => {
      await page.goto(harness.publicUrl);
      await expect(
        page.getByText("No artifacts yet. Publish an artifact from Pi or Hermes to get started."),
      ).toBeVisible();
      const command = await harness.pi([], { prompt: "/artifacts" });
      expect(JSON.stringify(command)).toContain(harness.publicUrl);
      await page.goto(`${harness.publicUrl}a/00000000-0000-0000-0000-000000000000?revision=99`);
      await expect(page.getByRole("status").filter({ hasText: "not found" })).toBeVisible();
      await page.screenshot({ path: join(harness.root, "E2-missing.png") });
    });
    await step(
      "E3",
      "Real Pi write/publish yields immutable HTML, local styles/assets and interaction",
      async () => {
        const result = await harness.publish("html", "HTML counter", html());
        expect(result.isError).toBe(false);
        htmlArtifact = result.artifact;
        expect(htmlArtifact.revision).toBe(1);
        expect(tool(result.records, "write").isError).toBe(false);
        expect(
          result.records.some(
            (r) => r.type === "entry_appended" && r.entry?.customType === "agent-artifacts.ref.v1",
          ),
        ).toBe(true);
        const latestResp = await fetch(htmlArtifact.previewUrl, { redirect: "manual" });
        expect(latestResp.status).toBe(302);
        await page.goto(viewerUrl(htmlArtifact.id));
        await expect(frame(page).getByRole("heading", { name: "Count" })).toBeVisible();
        await frame(page).getByRole("button", { name: "0", exact: true }).click();
        await expect(frame(page).getByRole("button", { name: "1", exact: true })).toBeVisible();
        expect(
          await frame(page)
            .getByRole("img")
            .evaluate((img) => img instanceof HTMLImageElement && img.complete && img.naturalWidth > 0),
        ).toBe(true);
        await expect(frame(page).getByRole("heading")).toHaveCSS("color", "rgb(120, 30, 40)");
        await page.getByRole("button", { name: "Source", exact: true }).click();
        for (const file of ["index.html", "style.css", "app.js"]) {
          await page.getByRole("button", { name: file, exact: true }).click();
          await expect(page.locator("pre")).toHaveText(html()[file]);
        }
        await page.screenshot({ path: join(harness.root, "E3-source.png") });
        const source = (await files(join(harness.root, "state/sessions"))).find((p) =>
          p.endsWith("journey-A.jsonl"),
        );
        expect(source).toBeTruthy();
        if (!source) throw Error("Missing Pi session snapshot.");
        sessionSnapshot = join(harness.root, "session-at-revision-1.jsonl");
        await cp(source, sessionSnapshot);
        Object.assign(knownDigests, await saved());
      },
    );
    await step(
      "E4",
      "Latest refresh retains Source; pinned stays old; unpublished edits preserve saved bytes",
      async () => {
        pinned = await context.newPage();
        await pinned.goto(viewerUrl(htmlArtifact.id, 1));
        await expect(frame(pinned).getByRole("heading", { name: "Count" })).toBeVisible();
        const selectedFile = page.getByRole("button", { name: "index.html", exact: true });
        await selectedFile.click();
        const fileIdentity = await selectedFile.elementHandle();
        if (!fileIdentity) throw Error("Missing source file control before SSE publication.");
        const start = Date.now();
        const result = await harness.publish("html", "HTML counter", html("Updated"), htmlArtifact.id);
        expect(result.isError).toBe(false);
        expect(result.artifact.revision).toBe(2);
        await expect(page.locator("pre")).toContainText("Updated");
        expect(
          await fileIdentity.evaluate((node) => node.isConnected && document.activeElement === node),
          "SSE publication preserves the same focused source file control",
        ).toBe(true);
        await fileIdentity.dispose();
        await page.keyboard.press("Enter");
        await expect(selectedFile).toBeFocused();
        await page.getByRole("button", { name: "index.html", exact: true }).click();
        await expect(page.locator("pre")).toContainText("Updated");
        expect(Date.now() - start).toBeLessThan(5000);
        await expect(page.getByRole("button", { name: "Source", exact: true })).toHaveAttribute(
          "aria-pressed",
          "true",
        );
        await expect(pinned.getByText("New revision available")).toBeVisible();
        await expect(frame(pinned).getByRole("heading", { name: "Count" })).toBeVisible();
        await harness.pi([
          { name: "write", args: { path: join(result.work, "index.html"), content: "unpublished mutation" } },
        ]);
        await rm(join(result.work, "app.js"));
        await unchanged(knownDigests);
        await pinned.reload();
        await expect(frame(pinned).getByRole("heading", { name: "Count" })).toBeVisible();
        await page.getByRole("button", { name: "Preview", exact: true }).click();
        await expect(frame(page).getByRole("heading", { name: "Updated" })).toBeVisible();
        await page.screenshot({ path: join(harness.root, "E4-latest.png") });
      },
    );
    await step(
      "V1 focus regression",
      "Held metadata preserves control identity, focus and keyboard Source/revision/Preview/Reload/file/download actions",
      async () => metadataFocus(page, harness.publicUrl, htmlArtifact, html(), html("Updated")),
    );
    await step("E5", "Bundled React/lucide/recharts/Tailwind/local CSS and image work offline", async () => {
      const result = await harness.publish("react", "React libraries", react());
      expect(result.isError, JSON.stringify(result.result)).toBe(false);
      reactArtifact = result.artifact;
      await page.goto(viewerUrl(reactArtifact.id, 1));
      await expect(frame(page).getByRole("heading", { name: "React counter" })).toBeVisible();
      await frame(page).getByRole("button", { name: "Count 0", exact: true }).click();
      await expect(frame(page).getByRole("button", { name: "Count 1", exact: true })).toBeVisible();
      await expect(frame(page).locator("svg.lucide-heart")).toBeVisible();
      await expect(frame(page).locator(".recharts-bar-rectangle").first()).toBeVisible();
      await expect
        .poll(() =>
          frame(page)
            .getByRole("heading")
            .evaluate((e) => getComputedStyle(e).color),
        )
        .not.toBe("rgb(0, 0, 0)");
      expect(
        await frame(page)
          .locator("img")
          .evaluate((e) => e instanceof HTMLImageElement && e.complete && e.naturalWidth > 0),
      ).toBe(true);
      await page.getByRole("button", { name: "Source", exact: true }).click();
      await expect(page.locator("pre")).toHaveText(react()["main.tsx"]);
      await page.screenshot({ path: join(harness.root, "E5-react.png") });
    });
    await step("E6", "Markdown headings/list/code/image render and source remains text", async () => {
      const markdown =
        "# Markdown title\n\n- one\n- two\n\n```html\n<button>Source only</button>\n```\n\n![Markdown local](image.svg)";
      const result = await harness.publish("markdown", "Markdown example", {
        "index.md": markdown,
        "image.svg": svg,
      });
      expect(result.isError).toBe(false);
      markdownArtifact = result.artifact;
      await page.goto(viewerUrl(markdownArtifact.id));
      await expect(frame(page).getByRole("heading", { name: "Markdown title" })).toBeVisible();
      await expect(frame(page).locator("li")).toHaveCount(2);
      await expect(frame(page).locator("pre code")).toContainText("<button>Source only</button>");
      expect(
        await frame(page)
          .locator("img")
          .evaluate((e) => e instanceof HTMLImageElement && e.complete && e.naturalWidth > 0),
      ).toBe(true);
      await page.getByRole("button", { name: "Source", exact: true }).click();
      await expect(page.locator("pre")).toHaveText(markdown);
      await expect(page.getByRole("button", { name: "Source only" })).toHaveCount(0);
      await page.goto(harness.publicUrl);
      await expect(page.locator(".card")).toHaveCount(3);
      await page.screenshot({ path: join(harness.root, "E6-gallery.png") });
    });
    await step(
      "E7",
      "Restart/reconnect, real Pi resume/fork/restore preserve original refs and bytes",
      async () => {
        const before = await saved();
        await harness.stopService();
        await harness.start();
        await unchanged(before);
        await pinned.reload();
        await expect(frame(pinned).getByRole("heading", { name: "Count" })).toBeVisible();
        await page.goto(viewerUrl(reactArtifact.id, 1));
        await expect(frame(page).getByRole("heading", { name: "React counter" })).toBeVisible();
        await frame(page).getByRole("button", { name: "Count 0", exact: true }).click();
        await expect(frame(page).getByRole("button", { name: "Count 1", exact: true })).toBeVisible();
        const resumed = await harness.pi([{ name: "artifact_get", args: { id: htmlArtifact.id } }]);
        expect(tool(resumed, "artifact_get").result.details.artifact.revision).toBe(2);
        const destination = join(harness.config.workDir, "fork-restored");
        const fork = await harness.pi(
          [
            { name: "artifact_get", args: { id: htmlArtifact.id, revision: 1, restoreTo: destination } },
            {
              name: "write",
              args: { path: join(destination, "index.html"), content: html("Fork child")["index.html"] },
            },
            {
              name: "artifact_publish",
              args: {
                id: htmlArtifact.id,
                title: "Fork child",
                kind: "html",
                entrypoint: join(destination, "index.html"),
                files: Object.keys(html()).map((p) => join(destination, p)),
              },
            },
          ],
          { session: "journey-fork", fork: sessionSnapshot },
        );
        const child = tool(fork, "artifact_publish").result.details;
        expect(child.parentRevision).toBe(1);
        expect(tool(fork, "artifact_get").result.details.restoredTo).toBe(destination);
        for (const [path, content] of Object.entries(html()).filter(([p]) => p !== "index.html"))
          expect(await readFile(join(destination, path), "utf8")).toBe(content);
        const original = await harness.pi([
          { name: "artifact_list", args: {} },
          { name: "artifact_get", args: { id: htmlArtifact.id } },
        ]);
        expect(tool(original, "artifact_get").result.details.artifact.revision).toBe(2);
        const reject = await harness.pi([
          { name: "artifact_get", args: { id: htmlArtifact.id, restoreTo: destination } },
        ]);
        expect(tool(reject, "artifact_get").isError).toBe(true);
        expect(await digestTree(harness.projectA)).toEqual(initialProjectA);
        expect(await digestTree(harness.projectB)).toEqual(initialProjectB);
        await unchanged(before);
        // Miss a publish while offline, then reconcile from current state after reconnect.
        await page.goto(viewerUrl(htmlArtifact.id));
        await expect(frame(page).getByRole("heading", { name: "Fork child" })).toBeVisible();
        await context.setOffline(true);
        await expect(frame(page).getByRole("heading", { name: "Fork child" })).toBeVisible();
        await harness.publish("html", "HTML counter", html("After reconnect"), htmlArtifact.id);
        const start = Date.now();
        await context.setOffline(false);
        await expect(frame(page).getByRole("heading", { name: "After reconnect" })).toBeVisible({
          timeout: 10000,
        });
        expect(Date.now() - start).toBeLessThan(10000);
        await writeFile(
          join(harness.root, "source-preview-digests.json"),
          JSON.stringify(await saved(), null, 2),
        );
      },
    );
    await step(
      "E8",
      "Failed tool publications preserve Latest; corrected builds and visible runtime errors recover",
      async () => {
        const before = await saved();
        const invalid = await harness.publish(
          "react",
          "React libraries",
          { "main.tsx": "import x from 'not-allowed';export default x" },
          reactArtifact.id,
        );
        expect(invalid.isError).toBe(true);
        await unchanged(before);
        const corrected = await harness.publish("react", "React libraries", react(), reactArtifact.id);
        expect(corrected.isError).toBe(false);
        const runtime = await harness.publish(
          "react",
          "React libraries",
          {
            "main.tsx":
              "export default function App(){throw new Error('Intentional journey runtime exception')}",
          },
          reactArtifact.id,
        );
        expect(runtime.isError).toBe(false);
        await page.goto(viewerUrl(runtime.artifact.id));
        await expect(
          frame(page).getByText("Preview error: Intentional journey runtime exception"),
        ).toBeVisible();
        await frame(page).getByRole("button", { name: "Reload", exact: true }).click();
        await expect(
          frame(page).getByText("Preview error: Intentional journey runtime exception"),
        ).toBeVisible();
        await page.getByRole("button", { name: "Source", exact: true }).click();
        await expect(page.locator("pre")).toContainText("Intentional journey");
        await page.getByRole("button", { name: "Preview", exact: true }).click();
        await harness.stopService();
        await expect(page.locator("#connection")).toContainText(
          "Disconnected — reconnecting. Your last preview remains available.",
        );
        await expect(
          frame(page).getByText("Preview error: Intentional journey runtime exception"),
        ).toBeVisible();
        const unavailable = await harness.pi([
          { name: "artifact_get", args: { id: reactArtifact.id } },
          {
            name: "artifact_publish",
            args: {
              id: reactArtifact.id,
              title: "Unavailable",
              kind: "react",
              entrypoint: join(runtime.work, "main.tsx"),
              files: [join(runtime.work, "main.tsx")],
            },
          },
        ]);
        expect(tool(unavailable, "artifact_get").isError).toBe(true);
        expect(tool(unavailable, "artifact_publish").isError).toBe(true);
        await harness.start();
        await page.screenshot({ path: join(harness.root, "E8-runtime-source.png") });
      },
    );
    await step(
      "E9",
      "Second fixture provider/model and unrelated project/session have independent refs",
      async () => {
        const beforeA = await digestTree(harness.projectA),
          beforeB = await digestTree(harness.projectB);
        const empty = await harness.pi([{ name: "artifact_list", args: {} }], {
          session: "journey-B",
          provider: "fixture-b",
          project: harness.projectB,
        });
        expect(tool(empty, "artifact_list").result.details).toEqual({ artifacts: [] });
        await page.goto(harness.publicUrl);
        const galleryHome = page.getByRole("link", { name: "Artifacts", exact: true });
        await galleryHome.focus();
        const result = await harness.publish("html", "Provider B", html("Provider B"), undefined, {
          session: "journey-B",
          provider: "fixture-b",
          project: harness.projectB,
        });
        expect(result.isError).toBe(false);
        await expect(page.getByRole("link", { name: "Provider B", exact: true })).toBeVisible();
        await expect(galleryHome).toBeFocused();
        const read = await harness.pi([{ name: "artifact_get", args: { id: result.artifact.id } }], {
          session: "journey-B",
          provider: "fixture-b",
          project: harness.projectB,
        });
        expect(tool(read, "artifact_get").result.details.artifact.id).toBe(result.artifact.id);
        expect(await digestTree(harness.projectA)).toEqual(beforeA);
        expect(await digestTree(harness.projectB)).toEqual(beforeB);
        await writeFile(
          join(harness.root, "project-inventories.json"),
          JSON.stringify(
            {
              beforeA,
              beforeB,
              afterA: await digestTree(harness.projectA),
              afterB: await digestTree(harness.projectB),
            },
            null,
            2,
          ),
        );
      },
    );
    await step(
      "E10",
      "Public prefix links/assets/SSE, unauthenticated HTTP publish, and absence of publish-token",
      async () => {
        expect(await readdir(harness.config.dataDir)).not.toContain("publish-token");
        const badBody = await fetch(`${harness.internal}api/artifacts/publish`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: "{}",
        });
        expect(badBody.status).toBe(400);
        const headerlessOk = await fetch(`${harness.internal}api/artifacts/publish`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            requestId: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
            title: "Headerless direct",
            kind: "html",
            entrypoint: "index.html",
            parentRevision: null,
            files: [{ path: "index.html", base64: Buffer.from("<h1>Direct</h1>").toString("base64") }],
          }),
        });
        expect(headerlessOk.status).toBe(200);
        for (const artifact of [htmlArtifact, reactArtifact, markdownArtifact]) {
          expect(artifact.previewUrl.startsWith(harness.publicUrl)).toBe(true);
          const response = await fetch(
            `${harness.publicUrl}api/artifacts/${artifact.id}/revisions/1/source/${artifact.entrypoint}?download=1`,
          );
          expect(response.status).toBe(200);
          expect(response.headers.get("Content-Disposition")).toContain("attachment");
        }
        expect(network.filter((r) => !r.allowed)).toEqual([]);
      },
    );
    await step(
      "E11",
      "Packaged Hermes plugin lifecycle, session isolation, restore, and cross-adapter shared viewer",
      async () => {
        const hermesPluginDir = join(harness.packagePath, "lib/agent-artifacts/hermes-plugin");
        const restoreDir = join(harness.root, "hermes-restored");
        const existingDir = join(harness.root, "hermes-existing");
        const pyScript = `
import base64, hashlib, importlib.util, json, os, pathlib, re, sys, yaml

plugin_dir = pathlib.Path(${JSON.stringify(hermesPluginDir)})
manifest = yaml.safe_load((plugin_dir / "plugin.yaml").read_text())
assert manifest["manifest_version"] == 2
assert manifest["api_version"] == 1
assert manifest["name"] == "agent-artifacts"
assert "provides_toolset" not in manifest and "settings" not in manifest
assert manifest["provides_tools"] == ["artifact_publish", "artifact_list", "artifact_get"]
assert manifest["provides_hooks"] == ["pre_llm_call"]
assert isinstance(manifest["config_schema"], dict)
assert manifest["config_schema"]["config_path"]["type"] == "str"
assert manifest["python_dependencies"] == []

sys.path.insert(0, str(plugin_dir.parent))
spec = importlib.util.spec_from_file_location("agent_artifacts", plugin_dir / "__init__.py", submodule_search_locations=[str(plugin_dir)])
mod = importlib.util.module_from_spec(spec)
sys.modules["agent_artifacts"] = mod
spec.loader.exec_module(mod)

class FakeCtx:
    def __init__(self, session_id):
        self.session_id = session_id
        self.tools = {}
        self.hooks = {}
        self.commands = {}
        self.skills = {}
    def get_config(self, key, default=None):
        return default
    def register_tool(self, *, name, toolset, schema, handler, description=""):
        self.tools[name] = {"toolset": toolset, "schema": schema, "handler": handler, "description": description}
    def register_hook(self, name, handler):
        self.hooks[name] = handler
    def register_command(self, name, handler, description="", args_hint=""):
        self.commands[name] = handler
    def register_skill(self, name, path):
        self.skills[name] = path

ctx = FakeCtx("session-hermes-1")
mod.register(ctx)
assert set(ctx.tools) == {"artifact_publish", "artifact_list", "artifact_get"}
assert "pre_llm_call" in ctx.hooks
assert "artifacts" in ctx.commands
assert "agent-artifacts" in ctx.skills
assert pathlib.Path(ctx.skills["agent-artifacts"]).is_file()

guidance = ctx.hooks["pre_llm_call"](ctx=ctx)["context"]
work_match = re.search(r"under (\\S+)/<artifact-name>", guidance)
assert work_match is not None, f"Missing workDir in guidance: {guidance}"
work_root = pathlib.Path(work_match.group(1))
assert work_root.parent == pathlib.Path(${JSON.stringify(harness.config.workDir)})
assert re.match(r"^session-hermes-1-[0-9a-f]{12}$", work_root.name)

html_dir = work_root / "hermes-html"
html_dir.mkdir(parents=True, exist_ok=True)
assert work_root.is_dir()
(html_dir / "index.html").write_text("<h1>Hermes HTML</h1>")
html_art = json.loads(ctx.tools["artifact_publish"]["handler"](
    {"title": "Hermes HTML", "kind": "html", "entrypoint": str(html_dir / "index.html"), "files": [str(html_dir / "index.html")]},
    ctx=ctx,
))
assert html_art["revision"] == 1
assert [f["path"] for f in html_art["files"]] == ["index.html"]

react_dir = work_root / "hermes-react"
react_dir.mkdir(parents=True, exist_ok=True)
png_data = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII=")
(react_dir / "pixel.png").write_bytes(png_data)
(react_dir / "App.tsx").write_text(
    "import React, {useState} from 'react'; import {Sparkles} from 'lucide-react'; import {BarChart, Bar} from 'recharts'; import pixel from './pixel.png'; "
    "export default function App(){const [n,setN]=useState(0); return <div><h1 className='text-[rgb(37,99,235)] p-4'>Hermes React v1</h1><button onClick={()=>setN(n+1)}>Hermes Click {n}</button><Sparkles/><BarChart width={120} height={80} data={[{k:'a',v:2}]}><Bar dataKey='v'/></BarChart><img src={pixel} alt='Pixel'/></div>;}"
)
react_rev1 = json.loads(ctx.tools["artifact_publish"]["handler"](
    {"title": "Hermes React", "kind": "react", "entrypoint": str(react_dir / "App.tsx"), "files": [str(react_dir / "App.tsx"), str(react_dir / "pixel.png")]},
    ctx=ctx,
))
assert react_rev1["revision"] == 1

# Session isolation: session-hermes-2 sees empty list and cannot get session-hermes-1 artifact
ctx2 = FakeCtx("session-hermes-2")
list2 = json.loads(ctx.tools["artifact_list"]["handler"]({}, ctx=ctx2))
assert list2["artifacts"] == []
iso_err = json.loads(ctx.tools["artifact_get"]["handler"]({"id": react_rev1["id"]}, ctx=ctx2))
assert iso_err["error"]["code"] == "NOT_REFERENCED"

# Update to revision 2 (parentRevision=1)
(react_dir / "App.tsx").write_text(
    "import React, {useState} from 'react'; export default function App(){const [n,setN]=useState(0); return <div><h1>Hermes React v2</h1><button onClick={()=>setN(n+1)}>Hermes Click {n}</button></div>;}"
)
react_rev2 = json.loads(ctx.tools["artifact_publish"]["handler"](
    {"id": react_rev1["id"], "title": "Hermes React", "kind": "react", "entrypoint": str(react_dir / "App.tsx"), "files": [str(react_dir / "App.tsx"), str(react_dir / "pixel.png")]},
    ctx=ctx,
))
assert react_rev2["revision"] == 2
assert react_rev2["parentRevision"] == 1

# Failing build preserves revision 2 bytes and sanitizes diagnostics
rev2_dir = pathlib.Path(${JSON.stringify(harness.config.dataDir)}) / "artifacts" / react_rev1["id"] / "revisions" / "2"
rev2_before = {p.relative_to(rev2_dir).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(rev2_dir.rglob("*")) if p.is_file()}

(react_dir / "App.tsx").write_text("import bad from 'unapproved-pkg'; export default bad;")
build_err = json.loads(ctx.tools["artifact_publish"]["handler"](
    {"id": react_rev1["id"], "title": "Hermes React", "kind": "react", "entrypoint": str(react_dir / "App.tsx"), "files": [str(react_dir / "App.tsx")]},
    ctx=ctx,
))
assert build_err["error"]["code"] == "BUILD"
msg = build_err["error"]["message"]
assert "Unsupported import unapproved-pkg" in msg
assert "/nix/store/" not in msg
assert ${JSON.stringify(harness.root)} not in msg
assert ${JSON.stringify(process.cwd())} not in msg
assert os.environ["TEST_SECRET_SENTINEL"] not in msg
assert not re.search(r'''(?:^|[\\s"'(])(?:/|[A-Za-z]:[\\\\/])''', msg)

rev2_after = {p.relative_to(rev2_dir).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(rev2_dir.rglob("*")) if p.is_file()}
assert rev2_after == rev2_before

# /artifacts commands
assert ctx.commands["artifacts"]("", ctx=ctx) == ${JSON.stringify(harness.publicUrl)}
assert ctx.commands["artifacts"](react_rev1["id"], ctx=ctx) == react_rev2["revisionUrl"]

# Byte-exact restore + reject existing destination (preserving whole destination tree)
restored = json.loads(ctx.tools["artifact_get"]["handler"]({"id": react_rev1["id"], "restoreTo": ${JSON.stringify(restoreDir)}}, ctx=ctx))
assert restored["restoredTo"] == ${JSON.stringify(restoreDir)}
assert (pathlib.Path(${JSON.stringify(restoreDir)}) / "pixel.png").read_bytes() == png_data
os.makedirs(${JSON.stringify(existingDir)}, exist_ok=True)
existing_marker = pathlib.Path(${JSON.stringify(existingDir)}) / "keep.txt"
existing_marker.write_text("keep-me")
existing_path = pathlib.Path(${JSON.stringify(existingDir)})
existing_before = {
    p.relative_to(existing_path).as_posix(): ("<dir>" if p.is_dir() else hashlib.sha256(p.read_bytes()).hexdigest())
    for p in sorted(existing_path.rglob("*"))
}
restore_err = json.loads(ctx.tools["artifact_get"]["handler"]({"id": react_rev1["id"], "restoreTo": ${JSON.stringify(existingDir)}}, ctx=ctx))
assert restore_err["error"]["code"] == "RESTORE_EXISTS"
existing_after = {
    p.relative_to(existing_path).as_posix(): ("<dir>" if p.is_dir() else hashlib.sha256(p.read_bytes()).hexdigest())
    for p in sorted(existing_path.rglob("*"))
}
assert existing_after == existing_before

print(json.dumps({"html": html_art, "react1": react_rev1, "react2": react_rev2, "work_root": str(work_root)}))
`;
        const hermesOut = JSON.parse(
          execFileSync("python3", ["-c", pyScript], {
            env: { ...harness.env, TEST_SECRET_SENTINEL: "super-secret-sentinel-xyz" },
            cwd: harness.projectA,
            encoding: "utf8",
          }),
        );

        // Shared browser gallery shows both Pi and Hermes artifacts
        await page.setViewportSize({ width: 1440, height: 900 });
        await page.emulateMedia({ colorScheme: "light" });
        await page.goto(harness.publicUrl);
        await expect(page).toHaveTitle("Agent artifacts");
        await expect(page.getByRole("link", { name: "HTML counter", exact: true })).toBeVisible();
        await expect(page.getByRole("link", { name: "Hermes HTML", exact: true })).toBeVisible();
        await expect(page.getByRole("link", { name: "Hermes React", exact: true })).toBeVisible();
        await page.screenshot({ path: join(harness.root, "E11-shared-gallery.png") });

        // Open Hermes React artifact and verify interactive DOM + SSE live update + Source + Pinned
        await page.getByRole("link", { name: "Hermes React", exact: true }).click();
        await expect(frame(page).getByRole("heading", { name: "Hermes React v2" })).toBeVisible();
        await frame(page).getByRole("button", { name: "Hermes Click 0" }).click();
        await expect(frame(page).getByRole("button", { name: "Hermes Click 1" })).toBeVisible();

        // Pin revision 1 and verify v1 renders with Tailwind styling, Recharts chart, and local PNG image
        const select = page.getByRole("combobox", { name: "Revision" });
        await select.selectOption("1");
        await expect(frame(page).getByRole("heading", { name: "Hermes React v1" })).toBeVisible();
        await expect(frame(page).getByRole("heading", { name: "Hermes React v1" })).toHaveCSS(
          "color",
          "rgb(37, 99, 235)",
        );
        await expect(frame(page).getByRole("heading", { name: "Hermes React v1" })).toHaveCSS(
          "padding-top",
          "16px",
        );
        await expect(frame(page).locator(".recharts-bar-rectangle").first()).toBeVisible();
        expect(
          await frame(page)
            .locator("img[alt='Pixel']")
            .evaluate((e) => e instanceof HTMLImageElement && e.complete && e.naturalWidth > 0),
        ).toBe(true);

        // Stale-fetch guard: deterministically hold an older metadata fetch, select newer revision, then release stale
        /** @type {() => void} */
        let markIntercepted = () => {};
        const staleIntercepted = new Promise((resolve) => {
          markIntercepted = () => resolve(undefined);
        });
        /** @type {() => void} */
        let releaseStale = () => {};
        const staleHeld = new Promise((resolve) => {
          releaseStale = () => resolve(undefined);
        });
        let staleCaught = false;
        const apiPattern = new URL(`api/artifacts/${hermesOut.react2.id}`, harness.publicUrl).href;
        await page.route(apiPattern, async (route) => {
          if (!staleCaught) {
            staleCaught = true;
            const response = await route.fetch();
            const stalePayload = await response.json();
            for (const rev of stalePayload.revisions ?? []) rev.title = "Stale Overwrite";
            markIntercepted();
            await staleHeld;
            await route.fulfill({
              status: response.status(),
              headers: {
                ...response.headers(),
                "content-type": "application/json; charset=utf-8",
                "x-stale-marker": "1",
              },
              body: JSON.stringify(stalePayload),
            });
            return;
          }
          await route.continue();
        });
        try {
          const staleResponsePromise = page.waitForResponse(
            (res) => res.url() === apiPattern && res.headers()["x-stale-marker"] === "1",
          );
          await page.evaluate(() => {
            const rootEl = document.querySelector("#app");
            if (rootEl instanceof HTMLElement) delete rootEl.dataset.staleDiscarded;
          });
          await select.selectOption("latest");
          await staleIntercepted;
          await select.selectOption("1");
          await expect(frame(page).getByRole("heading", { name: "Hermes React v1" })).toBeVisible();
          await expect(select).toHaveValue("1");
          releaseStale();
          const staleResponse = await staleResponsePromise;
          await staleResponse.finished();
          await expect(page.locator("#app")).toHaveAttribute("data-stale-discarded", /\d+/);
          await expect(page.locator("header h1")).toHaveText("Hermes React");
          await expect(frame(page).getByRole("heading", { name: "Hermes React v1" })).toBeVisible();
          await expect(select).toHaveValue("1");
        } finally {
          releaseStale();
          await page.unroute(apiPattern);
        }

        // Switch to Source and verify App.tsx
        await page.getByRole("button", { name: "Source", exact: true }).click();
        await expect(page.locator("pre")).toContainText("Hermes React v1");

        // Switch back to Latest + Preview, then publish revision 3 from Hermes and observe live SSE update
        await page.getByRole("button", { name: "Preview", exact: true }).click();
        await select.selectOption("latest");
        await expect(frame(page).getByRole("heading", { name: "Hermes React v2" })).toBeVisible();

        const pyRev3 = `
import importlib.util, json, pathlib, re, sys
plugin_dir = pathlib.Path(${JSON.stringify(hermesPluginDir)})
sys.path.insert(0, str(plugin_dir.parent))
spec = importlib.util.spec_from_file_location("agent_artifacts", plugin_dir / "__init__.py", submodule_search_locations=[str(plugin_dir)])
mod = importlib.util.module_from_spec(spec)
sys.modules["agent_artifacts"] = mod
spec.loader.exec_module(mod)
class FakeCtx:
    session_id = "session-hermes-1"
    tools = {}
    hooks = {}
    def get_config(self): return {}
    def register_tool(self, *, name, toolset, schema, handler, description=""): self.tools[name] = handler
    def register_hook(self, name, handler): self.hooks[name] = handler
    def register_command(self, name, handler, description="", args_hint=""): pass
    def register_skill(self, name, path): pass
ctx = FakeCtx()
mod.register(ctx)
guidance = ctx.hooks["pre_llm_call"](ctx=ctx)["context"]
work_match = re.search(r"under (\\S+)/<artifact-name>", guidance)
assert work_match is not None
assert work_match.group(1) == ${JSON.stringify(hermesOut.work_root)}
work_dir = pathlib.Path(work_match.group(1)) / "hermes-react"
assert work_dir.is_dir()
(work_dir / "App.tsx").write_text("import React from 'react'; export default function App(){return <h1>Hermes React v3</h1>;}")
rev3 = json.loads(ctx.tools["artifact_publish"]({"id": ${JSON.stringify(hermesOut.react2.id)}, "title": "Hermes React", "kind": "react", "entrypoint": str(work_dir / "App.tsx"), "files": [str(work_dir / "App.tsx")]}, ctx=ctx))
assert rev3["revision"] == 3
`;
        execFileSync("python3", ["-c", pyRev3], {
          env: harness.env,
          cwd: harness.projectA,
          encoding: "utf8",
        });
        await expect(frame(page).getByRole("heading", { name: "Hermes React v3" })).toBeVisible({
          timeout: 10000,
        });
        expect(await digestTree(harness.projectA)).toEqual(initialProjectA);
        expect(await digestTree(harness.projectB)).toEqual(initialProjectB);
      },
    );
    await step(
      "V1",
      "Keyboard controls and visual layout at desktop and mobile viewports in light and dark themes",
      async () => {
        for (const viewport of [
          { width: 1440, height: 900 },
          { width: 390, height: 844 },
        ])
          for (const colorScheme of /** @type {const} */ (["light", "dark"])) {
            await page.setViewportSize(viewport);
            await page.emulateMedia({ colorScheme });
            await page.goto(harness.publicUrl);
            await expect(page.getByRole("heading", { name: "Artifact gallery" })).toBeVisible();
            await page.keyboard.press("Tab");
            await expect(page.getByRole("link", { name: "Artifacts", exact: true })).toBeFocused();
            await page.screenshot({
              path: join(harness.root, `V1-gallery-${viewport.width}-${colorScheme}.png`),
            });
            await page.getByRole("link", { name: "HTML counter", exact: true }).click();
            await expect(frame(page).getByRole("heading", { name: "After reconnect" })).toBeVisible();
            const select = page.getByRole("combobox", { name: "Revision" });
            await select.focus();
            await page.keyboard.press("ArrowDown");
            await page.keyboard.press("Enter");
            await expect(select).not.toHaveValue("latest");
            await page.getByRole("button", { name: "Source", exact: true }).focus();
            await page.keyboard.press("Enter");
            await expect(page.locator("pre")).toContainText("<html>");
            await page.screenshot({
              path: join(harness.root, `V1-source-${viewport.width}-${colorScheme}.png`),
            });
            await page.getByRole("button", { name: "Preview", exact: true }).focus();
            await page.keyboard.press("Enter");
            await page.getByRole("button", { name: "Reload", exact: true }).focus();
            await page.keyboard.press("Enter");
            await expect(frame(page).getByRole("heading", { name: "Count", exact: true })).toBeVisible();
            expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
            await page.screenshot({ path: join(harness.root, `V1-${viewport.width}-${colorScheme}.png`) });
          }
        await writeFile(
          join(harness.root, "visual-findings.md"),
          "Automated checks: keyboard activation and revision selection passed at 1440×900 and 390×844 in light/dark; no horizontal page overflow. Initial screenshots saved for human inspection; no baseline comparison claimed. Human visual review remains required.\n",
        );
      },
    );
  } finally {
    if (resources.harness) {
      await writeFile(join(resources.harness.root, "network.json"), JSON.stringify(network, null, 2));
      await writeFile(
        join(resources.harness.root, "browser-console.json"),
        JSON.stringify(consoleLog, null, 2),
      );
      await resources.context?.close();
      await resources.harness.close();
    }
  }
});
