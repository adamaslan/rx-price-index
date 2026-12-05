import Link from "next/link";

const card = "border-2 border-line bg-surface p-5";

export default function Landing() {
  return (
    <main className="px-6 py-12">
      <section className="mx-auto max-w-4xl">
        <p className="text-xs font-bold uppercase tracking-[0.1em] text-dim">Sample data only</p>
        <h1 className="mt-6 text-5xl font-black tracking-tight text-ink">Care Price Index</h1>
        <p className="mt-4 max-w-2xl text-lg text-dim">
          Find the cheapest nearby place for a doctor visit, urgent care, an x-ray or a prescription. It ranks by price plus distance,
          keeps only places that take your insurance plan, and pairs each with a pharmacy on the same plan.
        </p>
        <div className="mt-6 flex flex-wrap gap-3">
          <Link href="/demo" className="border-2 border-line bg-ink px-5 py-2 text-sm font-bold text-bg hover:bg-bg hover:text-ink">
            Try the demo
          </Link>
          <Link href="/real-app" className="border border-line bg-bg px-5 py-2 text-sm font-bold text-ink hover:bg-surface-2">
            See the real app
          </Link>
        </div>

        <h2 className="mt-12 border-t-4 border-line pt-8 text-lg font-black">How it works</h2>
        <ol className="mt-3 grid gap-3 md:grid-cols-3">
          {[
            ["1. Ask", "Pick what you need, your plan, a max price and a radius. Or describe it in a sentence."],
            ["2. Rank", "Each place gets a total: price plus 40 cents per mile. Places over your limit or outside the radius drop out."],
            ["3. Pair and summarize", "Each pick is matched with a pharmacy on a shared plan. A short summary is written by a free AI model, or by plain rules if AI is off."],
          ].map(([t, d]) => (
            <li key={t} className={card}>
              <b className="text-ink">{t}</b>
              <p className="mt-2 text-sm text-dim">{d}</p>
            </li>
          ))}
        </ol>

        <h2 className="mt-12 text-lg font-black">Two demos, one real app</h2>
        <div className="mt-3 grid gap-3 md:grid-cols-3">
          <Link href="/demo" className={`${card} hover:bg-surface-2`}>
            <b className="text-ink">Demo</b>
            <p className="mt-2 text-sm text-dim">The full workflow in your browser: filters, trigger, ranked results, pharmacy pairing, run history, and an optional real free-model summary with your own OpenRouter key.</p>
          </Link>
          <Link href="/lite" className={`${card} hover:bg-surface-2`}>
            <b className="text-ink">Lite demo</b>
            <p className="mt-2 text-sm text-dim">A smaller version: ask a plain question, watch three job steps run. Keyword rules in the browser here; a one-file server for the AI version.</p>
          </Link>
          <Link href="/real-app" className={`${card} hover:bg-surface-2`}>
            <b className="text-ink">Real app</b>
            <p className="mt-2 text-sm text-dim">What it looks like with the FastAPI backend behind it: screenshots, what changes, and how to run it.</p>
          </Link>
        </div>
        <p className="mt-10 text-xs text-dim">All places, prices and plans are invented. This is not medical or insurance advice.</p>
      </section>
    </main>
  );
}
