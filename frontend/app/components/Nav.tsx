"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/", label: "Home" },
  { href: "/demo", label: "Demo" },
  { href: "/lite", label: "Lite demo" },
  { href: "/real-app", label: "Real app" },
];

export default function Nav() {
  const path = (usePathname() || "/").replace(/\/$/, "") || "/";
  return (
    <header className="sticky top-0 z-20 border-b border-line bg-bg/80 backdrop-blur">
      <nav aria-label="Main" className="mx-auto flex max-w-4xl flex-wrap items-center gap-x-5 gap-y-2 px-6 py-3 text-sm">
        <Link href="/" className="mr-2 font-black tracking-tight text-ink [text-shadow:var(--glow-blue)]">Care Price Index</Link>
        {LINKS.map((l) => {
          const on = path === l.href;
          return (
            <Link
              key={l.href}
              href={l.href}
              aria-current={on ? "page" : undefined}
              className={on ? "font-bold text-neon-blue" : "text-dim hover:text-ink"}
            >
              {l.label}
            </Link>
          );
        })}
        <a href="https://github.com/adamaslan/rx-price-index" className="ml-auto text-dim hover:text-ink">GitHub</a>
      </nav>
    </header>
  );
}
