// The persona kit in the browser: edit a persona's YAML and see the validation errors or the compiled bundle at once.
// Bundled with esbuild into docs/kit.js; the page provides the three shipped personas as window.PERSONAS.

import { parse } from "yaml";
import { compile, ConfigError } from "./compile.js";

declare global {
  interface Window { PERSONAS: Record<string, string> }
}

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;

function render(text: string): void {
  const out = $("kit-out");
  const status = $("kit-status");
  let raw: unknown;
  try {
    raw = parse(text);
  } catch (err) {
    status.textContent = "YAML does not parse";
    status.className = "kit-status bad";
    out.innerHTML = `<pre class="kit-err">${esc(String((err as Error).message))}</pre>`;
    return;
  }
  try {
    const b = compile(raw, null);
    status.textContent = `Valid. Bundle version ${b.version}`;
    status.className = "kit-status ok";
    const actions = (b.output_schema as any).properties.action.properties.name.enum as string[];
    out.innerHTML =
      `<dl class="kit-facts"><div><dt>Words per reply</dt><dd>${b.speech.max_words}</dd></div>` +
      `<div><dt>Actions the reply schema allows</dt><dd>${actions.map(esc).join(", ")}</dd></div>` +
      `<div><dt>Shared across devices</dt><dd>${b.memory.share_across_devices.map(esc).join(", ") || "nothing"}</dd></div>` +
      `<div><dt>Never stored</dt><dd>${b.memory.never_store.map(esc).join(", ") || "nothing"}</dd></div></dl>` +
      `<h4>System prompt</h4><pre>${esc(b.system_prompt)}</pre>`;
  } catch (err) {
    if (!(err instanceof ConfigError)) throw err;
    status.textContent = `${err.errors.length} problem${err.errors.length === 1 ? "" : "s"} to fix`;
    status.className = "kit-status bad";
    out.innerHTML = `<ul class="kit-errs">${err.errors.map((e) => `<li><code>${esc(e.path)}</code> ${esc(e.message)}</li>`).join("")}</ul>`;
  }
}

function esc(s: string): string {
  return s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);
}

const area = $<HTMLTextAreaElement>("kit-yaml");
const buttons = [...document.querySelectorAll<HTMLButtonElement>("#kit-pick button")];
buttons.forEach((b) =>
  b.addEventListener("click", () => {
    buttons.forEach((x) => x.setAttribute("aria-checked", String(x === b)));
    area.value = window.PERSONAS[b.dataset.p!];
    render(area.value);
  }),
);
area.addEventListener("input", () => render(area.value));
area.value = window.PERSONAS.hush;
render(area.value);
