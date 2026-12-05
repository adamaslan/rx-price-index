// Browser stand-in for the FastAPI backend, used by the static GitHub Pages build.
// Mirrors backend/app/engine.py with the stub model. Sample data only; a reload clears the history.
import rows from "./places.json";

type P = { name: string; kind: string; lat: number; lon: number; item: string; price: number; accepts: string[] };
type Wf = { item: string; insurance: string; max_price: number; radius_miles: number };

const PLACES = rows as P[];
const HOME = { lat: 40.7128, lon: -74.006 };
const DRUG = "atorvastatin 20 mg";
const clean = (s: string) => s.trim().split(/\s+/).join(" ").toLowerCase();
const takes = (p: P, plan: string) => p.accepts.some((a) => clean(a) === clean(plan));
const workflows = new Map<string, Wf>();
const runs: { id: string; status: string; summary: string; created_at: string }[] = [];

function rank(list: P[], maxPrice: number, radius: number) {
  const rad = (d: number) => (d * Math.PI) / 180;
  return list
    .map((p) => {
      const h = Math.sin(rad(p.lat - HOME.lat) / 2) ** 2 + Math.cos(rad(HOME.lat)) * Math.cos(rad(p.lat)) * Math.sin(rad(p.lon - HOME.lon) / 2) ** 2;
      const d = 2 * 3958.8 * Math.asin(Math.min(1, Math.sqrt(h)));
      return { ...p, d, miles: Math.round(d * 10) / 10, score: Math.round((p.price + 0.4 * d) * 100) / 100 };
    })
    .filter((p) => p.price <= maxPrice && p.d <= radius)
    .sort((a, b) => a.score - b.score || a.name.localeCompare(b.name));
}

function intake(text: string) {
  const t = clean(text);
  const longest = (xs: string[]) => [...new Set(xs)].sort((a, b) => b.length - a.length).find((x) => t.includes(clean(x)));
  const price = t.match(/(?:under|below|at most|up to|max(?:imum)?|less than)\s*\$?\s*(\d+(?:\.\d+)?)/);
  const radius = t.match(/(\d+(?:\.\d+)?)\s*(?:miles?|mi)\b/);
  if (radius && !(Number(radius[1]) > 0)) throw new Error("radius_miles: must be more than 0");
  const f = { item: longest(PLACES.map((p) => p.item)), insurance: longest(PLACES.flatMap((p) => p.accepts)), max_price: price && Number(price[1]), radius_miles: radius && Number(radius[1]) };
  const found = Object.fromEntries(Object.entries(f).filter(([, v]) => v));
  return { workflow: { item: "primary care visit", insurance: "", max_price: 150, radius_miles: 10, ...found }, source: "stub", note: "stub model used (demo, keyword match)" };
}

function fire(wf: Wf) {
  const top = rank(PLACES.filter((p) => clean(p.item) === clean(wf.item) && (!wf.insurance || takes(p, wf.insurance))), wf.max_price, wf.radius_miles).slice(0, 3);
  const pairs = top.filter((t) => t.kind !== "pharmacy").flatMap((t) => {
    const shared = (ph: P) => t.accepts.filter((a) => takes(ph, a) && (!wf.insurance || clean(a) === clean(wf.insurance)));
    const best = rank(PLACES.filter((ph) => ph.kind === "pharmacy" && ph.item === DRUG && shared(ph).length), Infinity, wf.radius_miles)[0];
    return best ? [{ place: t.name, pharmacy: best.name, shared_plans: shared(best), drug_price: best.price, miles: best.miles }] : [];
  });
  const lines = top.slice(0, 2).map((p, i) => `${p.name} is ${i ? "next" : "the lowest total"} for ${wf.item} at $${p.price.toFixed(2)}, ${p.miles} miles away.`);
  if (pairs.length) lines.push(`${pairs[0].pharmacy} shares ${pairs[0].shared_plans.join(", ")} and lists ${DRUG} at $${pairs[0].drug_price.toFixed(2)}.`);
  const limit = `$${wf.max_price.toFixed(2)}`;
  const steps = top.length
    ? [["trigger", `a price is at or under ${limit}`], ["rank", `${top.length} within ${wf.radius_miles} mi`], ["match_pharmacy", `${pairs.length} paired with a pharmacy on a shared plan`], ["summarize", "summary from stub model (demo)"]]
    : [["trigger", `no price at or under ${limit}`]];
  const id = Math.random().toString(16).slice(2, 10);
  runs.push({ id, status: top.length ? "completed" : "skipped", summary: lines.join(" ") || steps[0][1], created_at: new Date().toISOString() });
  return { run_id: id, fired: top.length > 0, top, pairs, summary: lines.join(" "), steps: steps.map(([action, detail]) => ({ action, ok: true, detail })) };
}

export async function demoApi(path: string, init?: RequestInit): Promise<unknown> {
  const body = init?.body ? JSON.parse(String(init.body)) : {};
  if (path === "/api/runs") return { runs: [...runs].reverse() };
  if (path === "/api/workflows/intake") return intake(body.text);
  if (path === "/api/workflows") {
    const id = Math.random().toString(16).slice(2, 10);
    workflows.set(id, body);
    return { id, ...body };
  }
  const wf = workflows.get(path.match(/^\/api\/workflows\/(\w+)\/fire$/)?.[1] ?? "");
  if (!wf) throw new Error("Not available in the demo");
  return fire(wf);
}
