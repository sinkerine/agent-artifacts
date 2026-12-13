import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readdir, readFile } from "node:fs/promises";
import { join } from "node:path";

const timing =
  "Run E2E tests when a feature is first added, including repairs and reruns needed for that initial feature. Future pushes and deployments do not require rerunning E2E tests. Existing unit tests must still be run, including for future pushes and deployments.";
assert((await readFile("AGENTS.md", "utf8")).includes(timing));
for (const [file, words] of Object.entries({
  "README.md": [
    "artifact_publish",
    "artifact_list",
    "artifact_get",
    "nix develop",
    "markdown",
    "react",
    "html",
    "Hermes",
    "SKILL.md",
  ],
  "docs/artifacts.md": ["requestId", "parentRevision", "getBranch()", "65536", "sandbox", "Hermes"],
  "docs/deployment.md": [
    "bindAddress",
    "serviceUrl",
    "publicUrl",
    "enablePiExtension",
    "enablePiSkill",
    "enableHermesPlugin",
  ],
  "docs/testing.md": [
    "test:discover",
    "test:coverage",
    "E1–E11/V1",
    "scripts/e2e.mjs",
    "Because Nous Research `hermes-agent` is not packaged in the pinned `nixpkgs` or `flake.lock`",
  ],
  "skills/agent-artifacts/SKILL.md": [
    "Pi",
    "Hermes",
    "workDir",
    "artifact_publish",
    "artifact_list",
    "artifact_get",
    "html",
    "react",
    "markdown",
    "archify",
    "restoreTo",
    "sandbox",
  ],
})) {
  const text = await readFile(file, "utf8");
  for (const word of words) assert(text.includes(word), `${file}: missing ${word}`);
}
const skillText = await readFile("skills/agent-artifacts/SKILL.md", "utf8");
assert(!/https?:\/\//i.test(skillText), "skills/agent-artifacts/SKILL.md must not contain hardcoded URLs");
const viewerMain = await readFile("src/viewer/main.ts", "utf8");
assert(
  !viewerMain.includes(".sandbox") && !viewerMain.includes('"sandbox"'),
  "src/viewer/main.ts must not sandbox preview iframes",
);
const piAdapter = await readFile("adapters/pi/artifacts.ts", "utf8");
assert(!piAdapter.includes("child_process"), "adapters/pi/artifacts.ts must not spawn processes");
const config = JSON.parse(await readFile("examples/config.json", "utf8"));
assert.equal(new URL(config.serviceUrl).pathname, new URL(config.publicUrl).pathname);
assert.equal(config.bindAddress, "127.0.0.1");
assert.equal(config.limits.maxFileBytes, 5242880);
assert(!("tokenFile" in config), "examples/config.json must not include tokenFile");

// Zero stale pi-artifacts / PI_ARTIFACTS guard across active files
const ignoredDirs = new Set([
  ".git",
  ".pi",
  "node_modules",
  "dist",
  "coverage",
  ".artifacts-checks",
  "test-results",
  "playwright-report",
  "__pycache__",
]);
const excludedFiles = new Set([
  "docs/features/artifacts-plan.md",
  "docs/features/agent-artifacts-plan.md",
  "package-lock.json",
  "scripts/doc-contract.mjs",
]);

/** @param {string} dir @returns {Promise<string[]>} */
async function walk(dir) {
  /** @type {string[]} */
  const out = [];
  for (const entry of await readdir(dir, { withFileTypes: true })) {
    if (ignoredDirs.has(entry.name)) continue;
    const rel = dir === "." ? entry.name : join(dir, entry.name);
    if (entry.isDirectory()) out.push(...(await walk(rel)));
    else if (!excludedFiles.has(rel)) out.push(rel);
  }
  return out;
}

const stale = [];
for (const file of await walk(".")) {
  const text = await readFile(file, "utf8");
  if (/pi-artifacts|PI_ARTIFACTS/i.test(text)) stale.push(file);
  if (file.startsWith("src/") && /@earendil-works\/pi-coding-agent|agent_artifacts|hermes/i.test(text)) {
    // Allow user-facing copy "Publish an artifact from Pi or Hermes" in src/viewer/main.ts, reject imports
    if (/^\s*(import|export)\b.*(@earendil-works\/pi-coding-agent|hermes)/m.test(text))
      throw Error(`src/ must not import agent SDKs: ${file}`);
  }
}
assert.deepEqual(stale, [], `Stale pi-artifacts/PI_ARTIFACTS references found in: ${stale.join(", ")}`);

// Python syntax and Hermes plugin manifest check
execFileSync(
  "python3",
  [
    "-c",
    [
      "import pathlib, py_compile, yaml",
      "for p in sorted(pathlib.Path('adapters/hermes/agent_artifacts').glob('*.py')) + sorted(pathlib.Path('tests/hermes').glob('*.py')):",
      "    py_compile.compile(str(p), doraise=True)",
      "manifest = yaml.safe_load(pathlib.Path('adapters/hermes/agent_artifacts/plugin.yaml').read_text())",
      "assert manifest['manifest_version'] == 2",
      "assert manifest['api_version'] == 1",
      "assert manifest['name'] == 'agent-artifacts'",
      "assert 'provides_toolset' not in manifest and 'settings' not in manifest",
      "assert manifest['provides_tools'] == ['artifact_publish', 'artifact_list', 'artifact_get']",
      "assert manifest['provides_hooks'] == ['pre_llm_call']",
      "assert isinstance(manifest.get('config_schema'), dict)",
      "assert manifest['config_schema']['config_path']['type'] == 'str'",
      "assert 'type' not in manifest['config_schema'] and 'additionalProperties' not in manifest['config_schema']",
      "assert manifest['python_dependencies'] == []",
    ].join("\n"),
  ],
  { stdio: "inherit" },
);

// Parse embedded Python scripts in tests/e2e/journey.spec.mjs so syntax errors fail lint before E2E
const journeySpec = await readFile("tests/e2e/journey.spec.mjs", "utf8");
for (const name of ["pyScript", "pyRev3"]) {
  const marker = `const ${name} = \``;
  const start = journeySpec.indexOf(marker);
  assert(start !== -1, `Missing embedded Python ${name} in tests/e2e/journey.spec.mjs`);
  const end = journeySpec.indexOf("`;", start + marker.length);
  assert(end !== -1, `Unterminated embedded Python ${name} in tests/e2e/journey.spec.mjs`);
  const rendered = journeySpec
    .slice(start + marker.length, end)
    .replace(/\$\{[^}]+\}/g, '"placeholder"')
    .replace(/\\\\/g, "\\");
  execFileSync("python3", ["-c", "import ast, sys; ast.parse(sys.stdin.read())"], {
    input: rendered,
    stdio: ["pipe", "inherit", "inherit"],
  });
}

console.log("Documentation/config contracts passed.");
