// Runs after the bundle is made. Tells Python where workerd is and what the bundle was built from.
import { createHash } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";
import workerd from "workerd";

const inputs = ["src/index.ts", "wrangler.jsonc", "package-lock.json"];
const hash = createHash("sha256");
for (const name of inputs) hash.update(readFileSync(name));
const info = { workerd: workerd.default ?? workerd, inputs, sha256: hash.digest("hex") };
writeFileSync("dist/build.json", JSON.stringify(info));
