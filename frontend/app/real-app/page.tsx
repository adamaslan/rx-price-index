const base = process.env.NEXT_PUBLIC_BASE_PATH ?? "";
const card = "rounded-lg border border-line bg-surface p-5";

export default function RealApp() {
  return (
    <main className="px-6 py-12">
      <section className="mx-auto max-w-4xl">
        <p className="text-xs font-semibold uppercase tracking-widest text-neon-blue">Sample data only</p>
        <h1 className="mt-2 text-4xl font-black tracking-tight text-ink [text-shadow:var(--glow-blue)]">The real app</h1>
        <p className="mt-3 max-w-2xl text-dim">
          This site is a static copy: the ranking runs in your browser. The real app has the same screen, but the FastAPI backend does the work,
          saves each run, and can call a free OpenRouter model for the summary. Below is a run from the real stack (backend on port 8104, frontend on 3104).
        </p>

        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={`${base}/real-app/1-run-result.png`}
          alt="The Care Price Index screen after one run against the real backend: trigger met, five steps ok, one ranked place, a paired pharmacy, a summary and the run history."
          className="mt-6 w-full rounded-lg border border-line"
        />
        <p className="mt-2 text-xs text-dim">Screenshot of a local run, urgent care visit on Sample Plan A. No AI key was set, so the summary step says it was written without AI.</p>

        <h2 className="mt-10 text-lg font-black">What is different from the demo</h2>
        <ul className="mt-3 grid gap-3 md:grid-cols-2">
          {[
            ["Backend does the work", "Workflows, ranking and pharmacy matching run in FastAPI (backend/app/engine.py). The demo uses a browser port of the same logic."],
            ["Runs are saved", "Each run is recorded with its steps and shows in run history. The demo keeps them in memory until you reload."],
            ["Real AI summary", "With OPENROUTER_API_KEY in backend/.env, step 3 asks a free OpenRouter model (the id must end in :free). If it fails, the plain summary is used."],
            ["Ops views", "The backend has health and debug endpoints for logs and recent events. The static site has none."],
          ].map(([t, d]) => (
            <li key={t} className={card}>
              <b className="text-neon-blue">{t}</b>
              <p className="mt-2 text-sm text-dim">{d}</p>
            </li>
          ))}
        </ul>

        <h2 className="mt-10 text-lg font-black">Run it yourself</h2>
        <pre className="mt-3 overflow-x-auto rounded-lg border border-line bg-surface-2 p-4 text-xs text-ink">{`cd backend && pip install -r requirements.txt && python -m pytest -q
bash scripts/codespace-start.sh
# open http://localhost:3104/demo`}</pre>
        <p className="mt-2 text-xs text-dim">Or open the repo in a private Codespace; both servers start on their own.</p>
      </section>
    </main>
  );
}
