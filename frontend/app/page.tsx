"use client";

import { useEffect, useRef, useState } from "react";
import { demoApi } from "./demo";

const DEMO = process.env.NEXT_PUBLIC_DEMO === "1"; // static Pages build: no backend, sample data in the browser
const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8104";
// These match the sample rows in backend/app/data/places.json.
const ITEMS = ["primary care visit", "urgent care visit", "chest x-ray", "atorvastatin 20 mg"];
const PLANS = ["Sample Plan A", "Sample Plan B", "Sample Plan C"];

type Step = { action: string; ok: boolean; detail: string };
type Place = { name: string; kind: string; price: number; miles: number; accepts: string[] };
type Pair = { place: string; pharmacy: string; shared_plans: string[]; drug_price: number; miles: number };
type Result = { run_id: string; fired: boolean; steps: Step[]; top: Place[]; pairs: Pair[]; summary: string };
type Run = { id: string; status: string; summary: string; created_at: string };

// Every call times out, and a non-2xx reply surfaces the server's own reason.
async function api<T>(path: string, init?: RequestInit): Promise<T> {
  if (DEMO) return (await demoApi(path, init)) as T;
  const timeout = AbortSignal.timeout(30000);
  const signal = init?.signal ? AbortSignal.any([init.signal, timeout]) : timeout; // caller can cancel, timeout still applies
  const response = await fetch(`${API_BASE}${path}`, { ...init, signal });
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = body?.detail;
    const reason = Array.isArray(detail) ? detail.map((d: { loc?: unknown[]; msg?: string }) => `${d.loc?.at(-1) ?? "input"}: ${d.msg}`).join("; ") : detail;
    throw new Error(reason || `Request failed (${response.status})`);
  }
  return body as T;
}

export default function Home() {
  const [item, setItem] = useState(ITEMS[0]);
  const [insurance, setInsurance] = useState("");
  const [maxPrice, setMaxPrice] = useState(150);
  const [radius, setRadius] = useState(10);
  const [result, setResult] = useState<Result | null>(null);
  const [runs, setRuns] = useState<Run[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [text, setText] = useState("");
  const [intakeNote, setIntakeNote] = useState("");
  const [kind, setKind] = useState(""); // set by intake; sent with the workflow so "at a hospital" is honoured
  const [reading, setReading] = useState(false);
  const inflight = useRef<AbortController | null>(null);
  const [ai, setAi] = useState<"ok" | "timeout" | "off">("ok"); // demo only: how the mock AI call behaves

  async function loadRuns() {
    try {
      setRuns((await api<{ runs: Run[] }>("/api/runs")).runs ?? []);
    } catch {
      setRuns([]);
    }
  }

  useEffect(() => {
    loadRuns();
    return () => inflight.current?.abort(); // leaving the page cancels a run in flight
  }, []);

  function cancelRun() {
    inflight.current?.abort();
    setBusy(false);
  }

  async function fillFromText() {
    if (!text.trim()) return setError("Describe what you need first.");
    if (reading) return;
    setError("");
    setReading(true);
    try {
      const out = await api<{ workflow: { item: string; kind: string; insurance: string; max_price: number; radius_miles: number }; source: string; note: string }>(
        "/api/workflows/intake",
        { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }) },
      );
      const w = out.workflow;
      if (ITEMS.includes(w.item)) setItem(w.item);
      if (w.insurance === "" || PLANS.includes(w.insurance)) setInsurance(w.insurance);
      setMaxPrice(w.max_price);
      setRadius(w.radius_miles);
      setKind(w.kind ?? "");
      setIntakeNote(`${out.source === "ai" ? "AI" : "Stub"}: ${out.note}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not read that request.");
    } finally {
      setReading(false);
    }
  }

  async function createAndFire() {
    inflight.current?.abort(); // never two runs racing to set the result
    const ctl = new AbortController();
    inflight.current = ctl;
    if (!Number.isFinite(maxPrice) || maxPrice < 0) return setError("Max price must be zero or more.");
    if (!Number.isFinite(radius) || radius <= 0) return setError("Radius must be more than zero.");
    setError("");
    setBusy(true);
    try {
      const wf = await api<{ id: string }>("/api/workflows", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ item, kind, insurance, max_price: maxPrice, radius_miles: radius, ...(DEMO ? { ai } : {}) }),
        signal: ctl.signal,
      });
      const out = await api<Result>(`/api/workflows/${wf.id}/fire`, { method: "POST", signal: ctl.signal });
      if (ctl.signal.aborted) return;
      setResult(out);
      loadRuns();
    } catch (e) {
      if (ctl.signal.aborted) return; // cancelled or left the page: not an error
      setError(e instanceof TypeError || (e instanceof DOMException && e.name === "TimeoutError")
        ? "Backend unavailable. Start it on port 8104."
        : e instanceof Error ? e.message : "Something went wrong.");
    } finally {
      if (inflight.current === ctl) setBusy(false);
    }
  }

  const field = "rounded-md border border-line bg-surface-2 px-3 py-2 text-sm text-ink placeholder:text-dim focus:border-neon-blue";
  const card = "rounded-lg border border-line bg-surface p-5";

  return (
    <main className="min-h-screen px-6 py-10">
      <section className="mx-auto max-w-4xl">
        <p className="text-xs font-semibold uppercase tracking-widest text-neon-blue">{DEMO ? "Static demo · runs in your browser · sample data only" : "Sample data only"}</p>
        <h1 className="mt-2 text-4xl font-black tracking-tight text-ink [text-shadow:var(--glow-blue)]">Care Price Index</h1>
        <p className="mt-2 text-dim">
          Find {item} at or under ${maxPrice} within {radius} miles{insurance ? `, taking ${insurance}` : ""}.
        </p>

        <div className={`mt-6 grid gap-3 ${card}`}>
          <label className="text-xs font-semibold uppercase tracking-widest text-dim" htmlFor="intake">Describe what you need</label>
          <div className="flex flex-col gap-2 md:flex-row">
            <input
              id="intake"
              className={`${field} flex-1`}
              placeholder="e.g. urgent care visit under $100 within 5 miles, Sample Plan A"
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter") fillFromText(); }}
            />
            <button type="button" onClick={fillFromText} disabled={reading} className="rounded-md border border-neon-yellow px-4 py-2 text-sm font-bold text-neon-yellow transition hover:bg-neon-yellow/10">
              {reading ? "Reading…" : "Fill the form"}
            </button>
          </div>
          {intakeNote && <p className="text-xs text-dim">{intakeNote}{kind ? ` · only ${kind.replace("_", " ")}` : ""}</p>}
        </div>

        <div className={`mt-4 grid gap-3 md:grid-cols-5 ${card}`}>
          <select aria-label="What you need" className={field} value={item} onChange={(e) => { setItem(e.target.value); setKind(""); }}>
            {ITEMS.map((i) => <option key={i}>{i}</option>)}
          </select>
          <select aria-label="Insurance plan" className={field} value={insurance} onChange={(e) => setInsurance(e.target.value)}>
            <option value="">Any plan or cash</option>
            {PLANS.map((p) => <option key={p}>{p}</option>)}
          </select>
          <input aria-label="Max price" type="number" min={0} className={field} value={maxPrice} onChange={(e) => setMaxPrice(Number(e.target.value))} />
          <input aria-label="Radius in miles" type="number" min={1} className={field} value={radius} onChange={(e) => setRadius(Number(e.target.value))} />
          <button
            onClick={busy ? cancelRun : createAndFire}
            className="rounded-md border border-neon-blue bg-neon-blue/10 px-5 py-2 text-sm font-bold text-neon-blue transition hover:bg-neon-blue/20 hover:shadow-glow-blue disabled:opacity-60 disabled:hover:shadow-none"
          >
            {busy ? "Running… cancel" : "Save and run"}
          </button>
        </div>
        {DEMO && (
          <label className="mt-3 flex items-center gap-2 text-xs text-dim">
            Mock AI summary
            <select aria-label="Mock AI mode" className={field} value={ai} onChange={(e) => setAi(e.target.value as typeof ai)}>
              <option value="ok">works (about 1 s)</option>
              <option value="timeout">times out, falls back to plain text</option>
              <option value="off">off</option>
            </select>
          </label>
        )}
        {error && <p role="alert" className="mt-3 text-sm font-semibold text-neon-red">{error}</p>}

        {result && (
          <div className={`mt-6 ${card}`} aria-live="polite">
            <p className={`text-sm font-bold ${result.fired ? "text-neon-blue" : "text-neon-yellow"}`}>
              {result.fired ? "Trigger met" : "Trigger not met. No actions ran."}
            </p>
            <ol className="mt-2 grid gap-1 font-mono text-xs text-dim">
              {result.steps.map((s, i) => (
                <li key={i}>
                  <span className={s.ok ? "text-neon-blue" : "text-neon-red"}>{s.ok ? "ok" : "failed"}</span> · {s.action} · {s.detail}
                </li>
              ))}
            </ol>
            <ul className="mt-4 grid gap-2">
              {result.top.map((p, i) => (
                <li key={i} className="flex justify-between gap-3 rounded-md border border-line bg-surface-2 p-3 text-sm">
                  <span>{p.name} · {p.kind.replace("_", " ")} · {p.miles} mi · <span className="text-dim">takes {p.accepts.join(", ") || "cash only"}</span></span>
                  <b className="text-neon-blue">${p.price.toFixed(2)}</b>
                </li>
              ))}
            </ul>
            {result.pairs.length > 0 && (
              <>
                <h2 className="mt-4 text-sm font-black text-neon-yellow">Pharmacy on a shared plan</h2>
                <ul className="mt-2 grid gap-2">
                  {result.pairs.map((p, i) => (
                    <li key={i} className="rounded-md border border-line bg-surface-2 p-3 text-sm">
                      {p.place} → {p.pharmacy} · <span className="text-dim">{p.shared_plans.join(", ")}</span> · <b className="text-neon-blue">${p.drug_price.toFixed(2)}</b> · {p.miles} mi
                    </li>
                  ))}
                </ul>
              </>
            )}
            <p className="mt-4 text-sm text-dim">{result.summary}</p>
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
      </section>
    </main>
  );
}
