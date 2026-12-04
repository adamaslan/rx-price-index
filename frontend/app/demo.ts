// Browser-side stand-in for the FastAPI backend, used by the static GitHub Pages build.
// Mirrors backend/app/engine.py (distance, plan filter, rank, pharmacy match, plain summary).
// Sample data only. State lives in memory, so a reload clears the run history.
import rows from "./places.json";

type P = { name: string; kind: string; lat: number; lon: number; item: string; price: number; accepts: string[] };
type Ranked = P & { miles: number; score: number };
type AiMode = "ok" | "timeout" | "off" | "live";
type Wf = { id: string; item: string; insurance: string; max_price: number; radius_miles: number; ai: AiMode };
type Pair = { place: string; pharmacy: string; shared_plans: string[]; drug_price: number; miles: number };

const PLACES = rows as P[];
const MILE_COST = 0.4;
const HOME = { lat: 40.7128, lon: -74.006 };
const DRUG = "atorvastatin 20 mg";
const clean = (s: string) => s.split(/\s+/).filter(Boolean).join(" ").toLowerCase();
const newId = () => Math.random().toString(16).slice(2, 10);

// Free OpenRouter model (id must end in ":free"). Checked against https://openrouter.ai/api/v1/models?max_price=0 on 2026-12-03.
// The free list changes; if this id is retired the live call fails and the summary falls back to plain text.
export const OPENROUTER_FREE_MODEL = "google/gemma-4-31b-it:free";
const LIVE_CAP_MS = 20_000;
const keys = new Map<string, string>(); // workflow id -> visitor's own key; in memory only, never put in a response or the build

const AI_CAP_MS = 3000; // the real backend caps at 20 s; shortened so the demo fallback is quick to see
const wait = (ms: number, signal: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    const timer = setTimeout(resolve, ms);
    signal.addEventListener("abort", () => {
      clearTimeout(timer);
      reject(new Error("aborted"));
    });
  });

// Fake provider call: same shape as backend generate_text(prompt) -> text, with latency and no network.
// The "model" only restates numbers from the data it was given, like the real prompt asks it to.
async function mockGenerateText(top: Ranked[], pairs: Pair[], item: string, mode: AiMode, signal: AbortSignal): Promise<string> {
  await wait(mode === "timeout" ? 60_000 : 700 + Math.random() * 500, signal);
  const [a, b] = top;
  const s1 = `${a.name} is the lowest total for ${item} at $${a.price.toFixed(2)}, ${a.miles} miles away.`;
  const s2 = b ? `${b.name} follows at $${b.price.toFixed(2)}, ${b.miles} miles away.` : "No other place within range lists it.";
  const s3 = pairs[0]
    ? `${pairs[0].pharmacy} shares ${pairs[0].shared_plans.join(", ")} and lists ${DRUG} at $${pairs[0].drug_price.toFixed(2)}.`
    : "No pharmacy on a shared plan was found.";
  return `${s1} ${s2} ${s3}`;
}

// Real call, straight from the browser to OpenRouter, with the visitor's own key. Free model only.
async function liveGenerateText(top: Ranked[], pairs: Pair[], item: string, key: string, signal: AbortSignal): Promise<string> {
  if (!OPENROUTER_FREE_MODEL.endsWith(":free")) throw new Error("refusing a non-free model");
  const facts = JSON.stringify({ item, top: top.map(({ name, kind, price, miles }) => ({ name, kind, price, miles })), pairs });
  const prompt = `Write exactly three plain sentences summarizing these sample price results. Use only the numbers given. Do not give medical advice.\n${facts}`;
  const r = await fetch("https://openrouter.ai/api/v1/chat/completions", {
    method: "POST",
    signal,
    headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" },
    body: JSON.stringify({ model: OPENROUTER_FREE_MODEL, messages: [{ role: "user", content: prompt }], max_tokens: 300 }),
  });
  if (!r.ok) throw new Error(`OpenRouter ${r.status}`);
  const body = await r.json();
  return String(body?.choices?.[0]?.message?.content ?? "");
}

// Mirrors engine.ai_summary: any AI failure (error, timeout, blank reply) falls back to the plain summary.
async function aiSummary(top: Ranked[], pairs: Pair[], item: string, mode: AiMode, plain: string, key = ""): Promise<{ text: string; detail: string }> {
  if (mode === "off") return { text: plain, detail: "summary written without AI (AI off)" };
  if (mode === "live" && !key) return { text: plain, detail: "summary written without AI (no OpenRouter key entered)" };
  const ctl = new AbortController();
  const cap = setTimeout(() => ctl.abort(), mode === "live" ? LIVE_CAP_MS : AI_CAP_MS);
  try {
    const raw = mode === "live" ? await liveGenerateText(top, pairs, item, key, ctl.signal) : await mockGenerateText(top, pairs, item, mode, ctl.signal);
    const text = raw.trim();
    if (!text) return { text: plain, detail: "summary written without AI (AI reply was empty)" };
    return { text, detail: mode === "live" ? `summary written by AI (OpenRouter free model ${OPENROUTER_FREE_MODEL})` : "summary written by AI (mock model, no network call)" };
  } catch (e) {
    const why = mode === "live" && e instanceof Error && e.message.startsWith("OpenRouter") ? e.message : "AI timed out";
    return { text: plain, detail: `summary written without AI (${why})` };
  } finally {
    clearTimeout(cap);
  }
}

function miles(a: { lat: number; lon: number }, b: { lat: number; lon: number }) {
  const r = (d: number) => (d * Math.PI) / 180;
  const dp = r(b.lat - a.lat), dl = r(b.lon - a.lon);
  const h = Math.sin(dp / 2) ** 2 + Math.cos(r(a.lat)) * Math.cos(r(b.lat)) * Math.sin(dl / 2) ** 2;
  return 2 * 3958.8 * Math.asin(Math.min(1, Math.sqrt(h)));
}

function rank(list: P[], maxPrice: number, radius: number): Ranked[] {
  return list
    .filter((p) => p.price <= maxPrice)
    .map((p) => ({ ...p, d: miles(HOME, p) }))
    .filter((p) => p.d <= radius)
    .map((p) => ({ ...p, miles: Math.round(p.d * 10) / 10, score: Math.round((p.price + MILE_COST * p.d) * 100) / 100 }))
    .sort((a, b) => a.score - b.score || a.name.localeCompare(b.name));
}

const workflows = new Map<string, Wf>();
const runs: { id: string; status: string; summary: string; created_at: string }[] = [];

export async function demoApi(path: string, init?: RequestInit): Promise<unknown> {
  if (path === "/api/runs") return { runs: [...runs].reverse() };
  if (path === "/api/workflows" && init?.method === "POST") {
    const b = JSON.parse(String(init.body));
    const wf: Wf = { id: newId(), item: b.item, insurance: b.insurance ?? "", max_price: b.max_price, radius_miles: b.radius_miles, ai: b.ai ?? "ok" };
    workflows.set(wf.id, wf);
    if (wf.ai === "live" && typeof b.openrouter_key === "string" && b.openrouter_key.trim()) keys.set(wf.id, b.openrouter_key.trim());
    return wf;
  }
  const fire = path.match(/^\/api\/workflows\/(\w+)\/fire$/);
  if (fire) {
    const wf = workflows.get(fire[1]);
    if (!wf) throw new Error("workflow not found");
    const found = PLACES.filter(
      (p) => clean(p.item) === clean(wf.item) && (!wf.insurance || p.accepts.some((a) => clean(a) === clean(wf.insurance))),
    );
    const all = rank(found, wf.max_price, wf.radius_miles);
    const id = newId();
    const created_at = new Date().toISOString();
    if (!all.length) {
      const summary = `Nothing within ${wf.radius_miles} miles lists ${wf.item}${wf.insurance ? ` for ${wf.insurance}.` : "."}`;
      runs.push({ id, status: "completed", summary, created_at });
      return {
        run_id: id, fired: false, top: [], pairs: [], summary: "",
        steps: [{ action: "trigger", ok: true, detail: `no price at or under $${wf.max_price.toFixed(2)}` }],
      };
    }
    const top = all.slice(0, 3);
    const pharmacies = PLACES.filter((p) => p.kind === "pharmacy" && clean(p.item) === clean(DRUG));
    const pairs = top.flatMap((t) => {
      if (t.kind === "pharmacy") return [];
      const shared = (ph: P) =>
        t.accepts.filter((a) => ph.accepts.some((b) => clean(b) === clean(a)) && (!wf.insurance || clean(a) === clean(wf.insurance)));
      const best = rank(pharmacies.filter((ph) => shared(ph).length > 0), Infinity, wf.radius_miles)[0];
      return best ? [{ place: t.name, pharmacy: best.name, shared_plans: shared(best), drug_price: best.price, miles: best.miles }] : [];
    });
    let plain = `Best total for ${wf.item}: ${top[0].name} at $${top[0].price.toFixed(2)}, ${top[0].miles} mi away.`;
    if (pairs.length) {
      plain += ` It shares ${pairs[0].shared_plans.join(", ")} with ${pairs[0].pharmacy}, which lists ${DRUG} at $${pairs[0].drug_price.toFixed(2)}.`;
    }
    const ai = await aiSummary(top, pairs, wf.item, wf.ai, plain, keys.get(wf.id) ?? "");
    keys.delete(wf.id);
    const summary = ai.text;
    runs.push({ id, status: "completed", summary, created_at });
    return {
      run_id: id, fired: true, top, pairs, summary,
      steps: [
        { action: "trigger", ok: true, detail: `a price is at or under $${wf.max_price.toFixed(2)}` },
        { action: "rank", ok: true, detail: `${top.length} within ${wf.radius_miles} mi` },
        { action: "match_pharmacy", ok: true, detail: `${pairs.length} paired with a pharmacy on a shared plan` },
        { action: "summarize", ok: true, detail: ai.detail },
        { action: "notify", ok: true, detail: "alert logged (demo, nothing sent)" },
      ],
    };
  }
  throw new Error("Not available in the demo");
}
