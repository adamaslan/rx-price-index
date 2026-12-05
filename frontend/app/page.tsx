"use client";

import { useEffect, useState } from "react";
import { demoApi } from "./demo";

const DEMO = process.env.NEXT_PUBLIC_DEMO === "1"; // static Pages build: no backend, sample data in the browser
const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8104";
const ITEMS = ["primary care visit", "urgent care visit", "chest x-ray", "atorvastatin 20 mg"]; // match places.json
const PLANS = ["Sample Plan A", "Sample Plan B", "Sample Plan C"];
const JSON_POST = { method: "POST", headers: { "Content-Type": "application/json" } };

type Pair = { place: string; pharmacy: string; shared_plans: string[]; drug_price: number; miles: number };
type Place = { name: string; kind: string; price: number; miles: number; accepts: string[] };
type Result = { fired: boolean; steps: { action: string; ok: boolean; detail: string }[]; top: Place[]; pairs: Pair[]; summary: string };
type Run = { id: string; status: string; summary: string; created_at: string };

// Every call times out, and a non-2xx reply surfaces the server's own reason.
async function api<T>(path: string, init?: RequestInit): Promise<T> {
  if (DEMO) return (await demoApi(path, init)) as T;
  const res = await fetch(`${API_BASE}${path}`, { ...init, signal: AbortSignal.timeout(30000) });
  const body = await res.json().catch(() => null);
  if (res.ok) return body as T;
  const d = body?.detail;
  throw new Error((Array.isArray(d) ? d.map((e) => `${e.loc?.at(-1)}: ${e.msg}`).join("; ") : d) || `Request failed (${res.status})`);
}

const offline = (e: unknown) => e instanceof TypeError || (e instanceof DOMException && e.name === "TimeoutError");
const message = (e: unknown) => (offline(e) ? "Backend unavailable. Start it on port 8104." : (e as Error).message);
const field = "rounded-md border border-line bg-surface-2 px-3 py-2 text-sm text-ink placeholder:text-dim focus:border-neon-blue";
const card = "rounded-lg border border-line bg-surface p-5";
const row = "rounded-md border border-line bg-surface-2 p-3 text-sm";

export default function Home() {
  const [form, setForm] = useState({ item: ITEMS[0], insurance: "", max_price: 150, radius_miles: 10 });
  const [text, setText] = useState("");
  const [note, setNote] = useState("");
  const [result, setResult] = useState<Result | null>(null);
  const [runs, setRuns] = useState<Run[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof form, v: string | number) => setForm((f) => ({ ...f, [k]: v }));
  const loadRuns = () => api<{ runs: Run[] }>("/api/runs").then((r) => setRuns(r.runs), () => setRuns([]));

  useEffect(() => { loadRuns(); }, []);

  async function fillFromText() {
    if (!text.trim()) return setError("Describe what you need first.");
    setError("");
    try {
      const out = await api<{ workflow: typeof form; source: string; note: string }>("/api/workflows/intake", { ...JSON_POST, body: JSON.stringify({ text }) });
      const w = out.workflow;
      setForm({ item: ITEMS.includes(w.item) ? w.item : form.item, insurance: PLANS.includes(w.insurance) ? w.insurance : "", max_price: w.max_price, radius_miles: w.radius_miles });
      setNote(`${out.source === "ai" ? "AI" : "Stub"}: ${out.note}`);
    } catch (e) {
      setError(message(e));
    }
  }

  async function saveAndRun() {
    if (busy) return;
    if (!(form.max_price >= 0) || !(form.radius_miles > 0)) return setError("Max price must be zero or more and radius more than zero.");
    setError("");
    setBusy(true);
    try {
      const wf = await api<{ id: string }>("/api/workflows", { ...JSON_POST, body: JSON.stringify(form) });
      setResult(await api<Result>(`/api/workflows/${wf.id}/fire`, { method: "POST" }));
      loadRuns();
    } catch (e) {
      setError(message(e));
    }
    setBusy(false);
  }

  return (
    <main className="mx-auto min-h-screen max-w-4xl px-6 py-10">
      <p className="text-xs font-semibold uppercase tracking-widest text-neon-blue">{DEMO ? "Static demo · runs in your browser · sample data only" : "Sample data only"}</p>
      <h1 className="mt-2 text-4xl font-black tracking-tight [text-shadow:var(--shadow-glow-blue)]">Care Price Index</h1>
      <p className="mt-2 text-dim">
        Find {form.item} at or under ${form.max_price} within {form.radius_miles} miles{form.insurance && `, taking ${form.insurance}`}.
      </p>

      <div className={`mt-6 grid gap-3 ${card}`}>
        <label className="text-xs font-semibold uppercase tracking-widest text-dim" htmlFor="intake">Describe what you need</label>
        <div className="flex flex-col gap-2 md:flex-row">
          <input id="intake" className={`${field} flex-1`} placeholder="e.g. urgent care visit under $100 within 5 miles, Sample Plan A"
            value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === "Enter" && fillFromText()} />
          <button type="button" onClick={fillFromText} className="rounded-md border border-neon-yellow px-4 py-2 text-sm font-bold text-neon-yellow hover:bg-neon-yellow/10">Fill the form</button>
        </div>
        {note && <p className="text-xs text-dim">{note}</p>}
      </div>

      <div className={`mt-4 grid gap-3 md:grid-cols-5 ${card}`}>
        <select aria-label="What you need" className={field} value={form.item} onChange={(e) => set("item", e.target.value)}>
          {ITEMS.map((i) => <option key={i}>{i}</option>)}
        </select>
        <select aria-label="Insurance plan" className={field} value={form.insurance} onChange={(e) => set("insurance", e.target.value)}>
          <option value="">Any plan or cash</option>
          {PLANS.map((p) => <option key={p}>{p}</option>)}
        </select>
        <input aria-label="Max price" type="number" min={0} className={field} value={form.max_price} onChange={(e) => set("max_price", Number(e.target.value))} />
        <input aria-label="Radius in miles" type="number" min={1} className={field} value={form.radius_miles} onChange={(e) => set("radius_miles", Number(e.target.value))} />
        <button onClick={saveAndRun} disabled={busy} className="rounded-md border border-neon-blue bg-neon-blue/10 px-5 py-2 text-sm font-bold text-neon-blue hover:shadow-glow-blue disabled:opacity-60">
          {busy ? "Running…" : "Save and run"}
        </button>
      </div>
      {error && <p role="alert" className="mt-3 text-sm font-semibold text-neon-red">{error}</p>}

      {result && (
        <div className={`mt-6 grid gap-3 ${card}`}>
          <p className={`text-sm font-bold ${result.fired ? "text-neon-blue" : "text-neon-yellow"}`}>{result.fired ? "Trigger met" : "Trigger not met. No actions ran."}</p>
          <ol className="grid gap-1 font-mono text-xs text-dim">
            {result.steps.map((s, i) => <li key={i}><span className={s.ok ? "text-neon-blue" : "text-neon-red"}>{s.ok ? "ok" : "failed"}</span> · {s.action} · {s.detail}</li>)}
          </ol>
          {result.top.map((p, i) => (
            <div key={i} className={`flex justify-between gap-3 ${row}`}>
              <span>{p.name} · {p.kind.replace("_", " ")} · {p.miles} mi · <span className="text-dim">takes {p.accepts.join(", ") || "cash only"}</span></span>
              <b className="text-neon-blue">${p.price.toFixed(2)}</b>
            </div>
          ))}
          {result.pairs.length > 0 && <h2 className="text-sm font-black text-neon-yellow">Pharmacy on a shared plan</h2>}
          {result.pairs.map((p, i) => (
            <div key={i} className={row}>
              {p.place} → {p.pharmacy} · <span className="text-dim">{p.shared_plans.join(", ")}</span> · <b className="text-neon-blue">${p.drug_price.toFixed(2)}</b> · {p.miles} mi
            </div>
          ))}
          <p className="text-sm text-dim">{result.summary}</p>
        </div>
      )}

      <h2 className="mt-8 text-lg font-black">Run history</h2>
      <ul className="mt-2 grid gap-2 text-sm">
        {runs.map((r) => (
          <li key={r.id} className="rounded-md border border-line bg-surface p-3">
            <span className={r.status === "failed" ? "text-neon-red" : "text-neon-blue"}>{r.status}</span> · {r.summary} · <span className="text-dim">{r.created_at}</span>
          </li>
        ))}
      </ul>
    </main>
  );
}
