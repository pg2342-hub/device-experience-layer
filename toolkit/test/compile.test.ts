import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { parse } from "yaml";
import { compile, ConfigError } from "../src/compile.js";
import { validate, wordCount } from "../src/schema.js";

const load = (id: string) => parse(readFileSync(new URL(`../../../personas/${id}.yaml`, import.meta.url), "utf8"));

test("all three shipped personas validate", () => {
  for (const id of ["hush", "lark", "moss"]) assert.deepEqual(validate(load(id)), [], id);
});

test("compile is deterministic and versions change with the config", () => {
  const a = compile(load("hush"));
  const b = compile(load("hush"));
  assert.equal(a.version, b.version);
  const changed = load("hush");
  changed.speech.max_words = 25;
  assert.notEqual(compile(changed).version, a.version);
});

test("reply schema only allows the persona's own actions", () => {
  const b = compile(load("lark"));
  const names = (b.output_schema as any).properties.action.properties.name.enum;
  assert.deepEqual(names, ["weather", "set_reminder", "save_look", "none"]);
  assert.equal((b.output_schema as any).additionalProperties, false);
});

test("the prompt carries the speech budget, boundaries, and avoid list", () => {
  const b = compile(load("hush"));
  assert.match(b.system_prompt, /30 words or fewer/);
  assert.match(b.system_prompt, /audiologist/);
  assert.match(b.system_prompt, /"great question"/);
  assert.doesNotMatch(b.voice_prompt, /JSON/);
});

test("knowledge text goes into the prompt only when given", () => {
  const withNotes = compile(load("moss"), "Lichens are partnerships.");
  assert.match(withNotes.system_prompt, /<notes>\nLichens are partnerships\.\n<\/notes>/);
  assert.doesNotMatch(compile(load("hush")).system_prompt, /<notes>/);
});

test("bad configs fail with paths a partner can fix", () => {
  const c = load("hush");
  c.speech.max_words = 200;
  c.capabilities.tools.push({ name: "play_pause", description: "dup", arg: "none" });
  c.memory.share_across_devices.push("finances");
  c.proactive.quiet_hours = "late";
  c.brand_voice.sample_lines = ["one"];
  const paths = validate(c).map((e) => e.path);
  for (const p of ["speech.max_words", "capabilities.tools[4].name", "memory.share_across_devices", "proactive.quiet_hours", "brand_voice.sample_lines"]) {
    assert.ok(paths.includes(p), `${p} missing from ${paths.join(", ")}`);
  }
  assert.throws(() => compile(c), ConfigError);
});

test("sample lines longer than the speech budget are caught", () => {
  const c = load("lark");
  c.speech.max_words = 8;
  assert.ok(validate(c).some((e) => e.path.startsWith("brand_voice.sample_lines[")));
  assert.equal(wordCount("  Rain at four.  "), 3);
});

test("a shared category must be one the encoder can assign", () => {
  const c = load("lark");
  c.memory.share_across_devices = ["upcoming events"];
  const errs = validate(c);
  assert.ok(errs.some((e) => e.path === "memory.share_across_devices" && e.message.includes("not one of the remember")), JSON.stringify(errs));
});
