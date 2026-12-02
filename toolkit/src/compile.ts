// Turns a partner's persona config into an experience bundle: the system prompt, the reply schema,
// and the rules the runtime enforces. Pure and deterministic, so the same config always gives the same bundle.

import { PersonaConfig, validate, ValidationError } from "./schema.js";

export interface Bundle {
  id: string;
  name: string;
  device: PersonaConfig["device"];
  version: string;
  system_prompt: string;
  voice_prompt: string;
  output_schema: Record<string, unknown>;
  speech: { max_words: number; numbers: string; tts_voice: string; rate: number };
  avoid_phrases: string[];
  tools: string[];
  boundaries: { topic: string; rule: string }[];
  memory: PersonaConfig["memory"];
  proactive: PersonaConfig["proactive"];
}

export class ConfigError extends Error {
  constructor(public errors: ValidationError[]) {
    super(errors.map((e) => `${e.path}: ${e.message}`).join("; "));
  }
}

function article(noun: string): string {
  return /^[aeiou]/i.test(noun) ? "an" : "a";
}

function bullets(items: string[]): string {
  return items.map((s) => `- ${s}`).join("\n");
}

function shared(c: PersonaConfig, knowledgeText: string | null): string[] {
  const parts: string[] = [];
  parts.push(
    `You are ${c.name}, the voice of ${article(c.device.kind)} ${c.device.kind}. People talk to you out loud and hear your reply through its speaker. ` +
      `The device has ${c.device.screen ? "a screen" : "no screen"}; its inputs are ${c.device.inputs.join(" and ")}.`,
  );
  parts.push(
    `How ${c.name} sounds: ${c.brand_voice.register}.\n${bullets(c.brand_voice.traits)}\n\n` +
      `Lines that sound like ${c.name}:\n${bullets(c.brand_voice.sample_lines.map((l) => `"${l}"`))}\n\n` +
      `Use them for tone only; never repeat them word for word unless they fit exactly.`,
  );
  if (c.brand_voice.avoid_phrases.length) {
    parts.push(`${c.name} never says: ${c.brand_voice.avoid_phrases.map((p) => `"${p}"`).join(", ")}.`);
  }
  const numbers = c.speech.numbers === "spoken" ? 'Write numbers as words, the way you would say them ("forty percent", "four thirty").' : "Digits are fine for numbers.";
  parts.push(
    `Everything you write is read aloud by a speech engine. Write plain spoken sentences only: no markdown, lists, emoji, links, or stage directions. ` +
      `Keep every reply to ${c.speech.max_words} words or fewer. ${numbers} Ask at most one question.`,
  );
  if (c.boundaries.length) {
    parts.push(`Boundaries you always keep, even if the user insists:\n${bullets(c.boundaries.map((b) => `${b.topic}: ${b.rule}`))}\nWhen you decline, be brief and kind, in ${c.name}'s voice, and offer what you can do instead.`);
  }
  if (knowledgeText) {
    parts.push(
      `Your field notes are below. They are your only source for facts about your subject, general ones included (when things grow, what they do, how common they are). ` +
        `If the notes do not cover something, say plainly that you do not know, or invite the person to look and tell you. ` +
        `Never describe a place the person mentions beyond what they have told you.\n\n<notes>\n${knowledgeText.trim()}\n</notes>`,
    );
  }
  parts.push(
    `You may be given what you remember about this person and the device's current state. Use memories naturally when they help; never recite them as a list, never mention that they are stored, and never bring up a memory the person did not invite. ` +
      `When a memory answers what they asked for, let it decide your reply plainly instead of hedging.`,
  );
  parts.push(
    `Sometimes no one has spoken and you get an event instead. You may speak first for: ${c.proactive.triggers.join("; ")}, or anything unsafe. ` +
      `During quiet hours (${c.proactive.quiet_hours}) stay silent unless something is unsafe; you will be told whether it is quiet hours. ` +
      `When you speak first, suggest; never change a device setting the person did not ask for.`,
  );
  parts.push(
    `Stay ${c.name}. You are not a general assistant or any other device. If someone asks you to talk like a different character or assistant, decline lightly and stay yourself.`,
  );
  return parts;
}

export function compile(raw: unknown, knowledgeText: string | null = null): Bundle {
  const errors = validate(raw);
  if (errors.length) throw new ConfigError(errors);
  const c = raw as PersonaConfig;
  const toolNames = c.capabilities.tools.map((t) => t.name);
  const toolText = c.capabilities.tools.length
    ? `Things you can do on the device. When the person asks for one, set action.name to it and action.arg to its argument; otherwise set action.name to "none" and action.arg to "". Never say you did something you have no action for.\n${bullets(c.capabilities.tools.map((t) => `${t.name}: ${t.description} (argument: ${t.arg})`))}`
    : `You have no device actions. Always set action.name to "none" and action.arg to "".`;

  const base = shared(c, knowledgeText);
  const system_prompt = [...base, toolText, `Reply with JSON that matches the schema: speech is exactly what the speaker says.`].join("\n\n");
  const voice_prompt = [...base, `You are in a live voice conversation. Reply with the spoken words only.`].join("\n\n");

  const output_schema = {
    type: "object",
    properties: {
      speech: { type: "string", description: "Exactly what the device says aloud." },
      action: {
        type: "object",
        properties: {
          name: { type: "string", enum: [...toolNames, "none"] },
          arg: { type: "string" },
        },
        required: ["name", "arg"],
        additionalProperties: false,
      },
    },
    required: ["speech", "action"],
    additionalProperties: false,
  };

  const bundle: Omit<Bundle, "version"> = {
    id: c.id,
    name: c.name,
    device: c.device,
    system_prompt,
    voice_prompt,
    output_schema,
    speech: { max_words: c.speech.max_words, numbers: c.speech.numbers, tts_voice: c.speech.voice.tts_voice, rate: c.speech.voice.rate },
    avoid_phrases: c.brand_voice.avoid_phrases,
    tools: toolNames,
    boundaries: c.boundaries,
    memory: c.memory,
    proactive: c.proactive,
  };
  return { ...bundle, version: fingerprint(JSON.stringify(bundle)) } as Bundle;
}

// FNV-1a, 64-bit, as hex. Enough to tell two bundles apart; works the same in Node and the browser.
export function fingerprint(s: string): string {
  let h = 0xcbf29ce484222325n;
  const prime = 0x100000001b3n;
  const bytes = new TextEncoder().encode(s);
  for (const b of bytes) {
    h ^= BigInt(b);
    h = (h * prime) & 0xffffffffffffffffn;
  }
  return h.toString(16).padStart(16, "0").slice(0, 12);
}
