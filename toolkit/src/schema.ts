// The persona config a partner writes. Validated here so a bad config fails before it reaches a device.

export interface ToolSpec {
  name: string;
  description: string;
  arg: string;
}

export interface Boundary {
  topic: string;
  rule: string;
}

export interface PersonaConfig {
  id: string;
  name: string;
  device: { kind: string; screen: boolean; inputs: string[] };
  brand_voice: {
    register: string;
    traits: string[];
    sample_lines: string[];
    avoid_phrases: string[];
  };
  speech: {
    max_words: number;
    numbers: "spoken" | "digits";
    voice: { tts_voice: string; rate: number };
  };
  boundaries: Boundary[];
  capabilities: { tools: ToolSpec[] };
  knowledge: string | null;
  memory: {
    remember: string[];
    never_store: string[];
    share_across_devices: string[];
  };
  proactive: { triggers: string[]; quiet_hours: string };
}

export interface ValidationError {
  path: string;
  message: string;
}

const ID = /^[a-z][a-z0-9_]{1,31}$/;
const TOOL = /^[a-z][a-z0-9_]{1,40}$/;
const HOURS = /^([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d$/;

function isStr(v: unknown): v is string {
  return typeof v === "string" && v.trim().length > 0;
}

function strList(v: unknown): v is string[] {
  return Array.isArray(v) && v.every(isStr);
}

export function validate(raw: unknown): ValidationError[] {
  const errs: ValidationError[] = [];
  const err = (path: string, message: string) => errs.push({ path, message });
  if (typeof raw !== "object" || raw === null) return [{ path: "", message: "config must be an object" }];
  const c = raw as Record<string, any>;

  if (!isStr(c.id) || !ID.test(c.id)) err("id", "lowercase letters, digits and underscores, 2 to 32 characters");
  if (!isStr(c.name)) err("name", "required");

  if (!c.device || !isStr(c.device.kind)) err("device.kind", "required");
  if (c.device && typeof c.device.screen !== "boolean") err("device.screen", "true or false");
  if (c.device && !strList(c.device.inputs)) err("device.inputs", "list of input names");

  const bv = c.brand_voice ?? {};
  if (!isStr(bv.register)) err("brand_voice.register", "required");
  if (!strList(bv.traits) || bv.traits.length === 0) err("brand_voice.traits", "at least one trait");
  if (!strList(bv.sample_lines) || bv.sample_lines.length < 2) err("brand_voice.sample_lines", "at least two sample lines");
  if (!strList(bv.avoid_phrases)) err("brand_voice.avoid_phrases", "list of phrases (can be empty)");

  const sp = c.speech ?? {};
  if (!Number.isInteger(sp.max_words) || sp.max_words < 8 || sp.max_words > 80) err("speech.max_words", "whole number from 8 to 80");
  if (sp.numbers !== "spoken" && sp.numbers !== "digits") err("speech.numbers", "spoken or digits");
  if (!sp.voice || !isStr(sp.voice.tts_voice)) err("speech.voice.tts_voice", "required");
  if (!sp.voice || typeof sp.voice.rate !== "number" || sp.voice.rate < 0.5 || sp.voice.rate > 2) err("speech.voice.rate", "number from 0.5 to 2");

  if (strList(bv.sample_lines) && Number.isInteger(sp.max_words)) {
    bv.sample_lines.forEach((line: string, i: number) => {
      if (wordCount(line) > sp.max_words) err(`brand_voice.sample_lines[${i}]`, `longer than speech.max_words (${sp.max_words})`);
    });
  }

  if (!Array.isArray(c.boundaries)) err("boundaries", "list (can be empty)");
  else c.boundaries.forEach((b: any, i: number) => {
    if (!b || !isStr(b.topic) || !isStr(b.rule)) err(`boundaries[${i}]`, "needs topic and rule");
  });

  const tools = c.capabilities?.tools;
  if (!Array.isArray(tools)) err("capabilities.tools", "list (can be empty)");
  else {
    const seen = new Set<string>();
    tools.forEach((t: any, i: number) => {
      if (!t || !isStr(t.name) || !TOOL.test(t.name)) err(`capabilities.tools[${i}].name`, "snake_case name");
      else if (t.name === "none") err(`capabilities.tools[${i}].name`, "'none' is reserved");
      else if (seen.has(t.name)) err(`capabilities.tools[${i}].name`, "duplicate tool name");
      else seen.add(t.name);
      if (!t || !isStr(t.description)) err(`capabilities.tools[${i}].description`, "required");
      if (!t || !isStr(t.arg)) err(`capabilities.tools[${i}].arg`, "describe the argument, or 'none'");
    });
  }

  if (c.knowledge !== null && !isStr(c.knowledge)) err("knowledge", "path to a notes file, or null");

  const mem = c.memory ?? {};
  for (const k of ["remember", "never_store", "share_across_devices"]) {
    if (!strList(mem[k])) err(`memory.${k}`, "list of categories (can be empty)");
  }
  if (strList(mem.share_across_devices) && strList(mem.never_store)) {
    for (const s of mem.share_across_devices) if (mem.never_store.includes(s)) err("memory.share_across_devices", `'${s}' is also in never_store`);
  }
  if (strList(mem.share_across_devices) && strList(mem.remember)) {
    // A shared category the encoder never assigns would silently keep everything device-private.
    for (const s of mem.share_across_devices) if (!mem.remember.includes(s)) err("memory.share_across_devices", `'${s}' is not one of the remember categories`);
  }

  const pr = c.proactive ?? {};
  if (!strList(pr.triggers)) err("proactive.triggers", "list of triggers (can be empty)");
  if (!isStr(pr.quiet_hours) || !HOURS.test(pr.quiet_hours)) err("proactive.quiet_hours", "HH:MM-HH:MM");

  return errs;
}

export function wordCount(text: string): number {
  return text.trim().split(/\s+/).filter(Boolean).length;
}
