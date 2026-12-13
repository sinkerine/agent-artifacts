import { execFileSync } from "node:child_process";
import { readFile, realpath } from "node:fs/promises";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const modules = await realpath("node_modules");
if (!modules.startsWith("/nix/store/")) throw Error("node_modules must be an immutable Nix output.");
if (!process.env.PLAYWRIGHT_BROWSERS_PATH?.startsWith("/nix/store/"))
  throw Error("Nix Playwright browsers are required.");
const playwright = require("@playwright/test/package.json").version;
const nixDriver = JSON.parse(
  await readFile(`${process.env.PLAYWRIGHT_BROWSERS_PATH}/../package/package.json`, "utf8").catch(
    () => '{"version":"unknown"}',
  ),
);
const executable = process.env.AGENT_ARTIFACTS_CHROMIUM;
if (!executable) throw Error("Nix Chromium executable is required.");
const chromium = execFileSync(executable, ["--version"], { encoding: "utf8" }).trim();
const python = execFileSync("python3", ["-c", "import sys, yaml; print(sys.version.split()[0])"], {
  encoding: "utf8",
}).trim();
console.log(
  JSON.stringify(
    {
      node: process.version,
      python,
      modules,
      playwright,
      nixDriver: nixDriver.version,
      browsers: process.env.PLAYWRIGHT_BROWSERS_PATH,
      chromiumExecutable: process.env.AGENT_ARTIFACTS_CHROMIUM,
      chromium,
    },
    null,
    2,
  ),
);
