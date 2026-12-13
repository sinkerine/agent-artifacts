import { spawn } from "node:child_process";
import { isolatedEnvironment } from "./environment.mjs";

const group = process.argv[2];
if (!group || !["unit", "integration", "coverage"].includes(group))
  throw Error("Expected unit, integration or coverage.");

/**
 * @param {string} command
 * @param {string[]} args
 * @param {Record<string, string>} env
 * @returns {Promise<number>}
 */
function run(command, args, env) {
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, { stdio: "inherit", env });
    child.on("error", reject);
    child.on("exit", (code) => resolve(code ?? 1));
  });
}

const env = await isolatedEnvironment(`.artifacts-checks/runner/${group}`);
const vitestArgs = ["node_modules/vitest/vitest.mjs", "run", "--configLoader", "runner"];
if (group === "coverage") vitestArgs.push("--project", "unit", "--project", "integration", "--coverage");
else vitestArgs.push("--project", group);

const vitestCode = await run(process.execPath, vitestArgs, env);
if (vitestCode !== 0) {
  process.exitCode = vitestCode;
} else {
  const pythonTests =
    group === "unit"
      ? ["tests/hermes/test_plugin_unit.py"]
      : group === "integration"
        ? ["tests/hermes/test_plugin_integration.py"]
        : ["tests/hermes/test_plugin_unit.py", "tests/hermes/test_plugin_integration.py"];
  const pyCode = await run("python3", ["-m", "unittest", "-v", ...pythonTests], env);
  process.exitCode = pyCode;
}
