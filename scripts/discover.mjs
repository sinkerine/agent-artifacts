import { readdir, readFile } from "node:fs/promises";

/** @type {Record<string, string[]>} */
const inventory = {};
for (const group of ["unit", "integration", "e2e", "hermes"]) {
  const files = (await readdir(`tests/${group}`)).filter(
    (f) => /\.(test|spec)\.(ts|mjs)$/.test(f) || /^test_.*\.py$/.test(f),
  );
  if (!files.length) throw Error(`Empty ${group} project`);
  inventory[group] = files;
}
const source = (
  await Promise.all(
    ["unit", "integration", "e2e", "hermes"].flatMap((group) =>
      inventory[group].map((file) => readFile(`tests/${group}/${file}`, "utf8")),
    ),
  )
).join("\n");
for (const [prefix, max] of /** @type {const} */ ([
  ["U", 11],
  ["I", 10],
  ["E", 11],
]))
  for (let i = 1; i <= max; i++)
    if (!new RegExp(`\\b${prefix}${i}\\b`).test(source)) throw Error(`Missing ${prefix}${i} discovery group`);
if (!source.includes("V1")) throw Error("Missing V1");
console.log(JSON.stringify(inventory, null, 2));
