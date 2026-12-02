// persona-kit: validate persona configs and compile them into bundles the runtime loads.
//   node dist/src/cli.js check personas/*.yaml
//   node dist/src/cli.js build personas/*.yaml --out bundles
//   node dist/src/cli.js build ... --check   (fails if a committed bundle is out of date)

import { readFileSync, writeFileSync, mkdirSync, existsSync } from "node:fs";
import { basename, dirname, join, resolve } from "node:path";
import { parse } from "yaml";
import { compile, ConfigError } from "./compile.js";
import { validate } from "./schema.js";

function load(path: string): { raw: unknown; knowledge: string | null } {
  const raw = parse(readFileSync(path, "utf8"));
  let knowledge: string | null = null;
  const k = (raw as any)?.knowledge;
  if (typeof k === "string") {
    const root = resolve(dirname(path), "..");
    knowledge = readFileSync(join(root, k), "utf8");
  }
  return { raw, knowledge };
}

function main(argv: string[]): number {
  const [cmd, ...rest] = argv;
  const files = rest.filter((a) => a.endsWith(".yaml") || a.endsWith(".yml"));
  const outIdx = rest.indexOf("--out");
  const out = outIdx >= 0 ? rest[outIdx + 1] : "bundles";
  const checkOnly = rest.includes("--check");
  let failed = 0;
  for (const f of files) {
    const { raw, knowledge } = load(f);
    if (cmd === "check") {
      const errs = validate(raw);
      if (errs.length) {
        failed++;
        for (const e of errs) console.error(`${f}: ${e.path}: ${e.message}`);
      } else console.log(`${f}: ok`);
      continue;
    }
    if (cmd !== "build") {
      console.error("usage: cli.js check|build <persona.yaml...> [--out dir] [--check]");
      return 2;
    }
    try {
      const bundle = compile(raw, knowledge);
      const target = join(out, `${basename(f).replace(/\.ya?ml$/, "")}.json`);
      const text = JSON.stringify(bundle, null, 2) + "\n";
      if (checkOnly) {
        if (!existsSync(target) || readFileSync(target, "utf8") !== text) {
          failed++;
          console.error(`${target} is out of date; run the build`);
        } else console.log(`${target}: up to date (${bundle.version})`);
      } else {
        mkdirSync(out, { recursive: true });
        writeFileSync(target, text);
        console.log(`${target}: ${bundle.version}`);
      }
    } catch (e) {
      failed++;
      if (e instanceof ConfigError) for (const x of e.errors) console.error(`${f}: ${x.path}: ${x.message}`);
      else throw e;
    }
  }
  return failed ? 1 : 0;
}

process.exit(main(process.argv.slice(2)));
