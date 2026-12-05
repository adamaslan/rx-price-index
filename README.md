# Rx Price Index

Ranks pharmacies, doctors, urgent care and hospitals by price plus distance, then pairs each with a pharmacy on a shared insurance plan. All places, prices and plans are invented sample data.

- `backend/`: FastAPI, one module. Tests: `cd backend && python -m pytest -q`
- `frontend/`: Next.js + Tailwind v4, one page, dark-neon style.

## Run locally
```bash
bash scripts/codespace-start.sh
```
Open http://localhost:3104. AI steps need `OPENROUTER_API_KEY` in `backend/.env` (copy `backend/.env.example`); without one, the stub model answers and the result says so.

Run in a private Codespace: Code, then Codespaces, then Create codespace. Ports 3104 (app) and 8104 (API) stay private.

<!-- model-stamp: Claude Haiku 5.5 (claude-haiku-5-5) | session unknown | 2026-12-05 | editor -->
