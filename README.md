# Rx Price Index

Ranks pharmacies, doctors, urgent care and hospitals by price plus distance, then pairs each with a pharmacy on a shared insurance plan. All places, prices and plans are invented sample data.

- `backend/`: FastAPI. Run tests: `cd backend && pip install -r requirements.txt && python -m pytest -q`
- `frontend/`: Next.js + Tailwind v4 in the NuWrrrld dark-neon style.

## Run in a private Codespace
Code, then Codespaces, then Create codespace. Both servers start on their own. Ports 3104 (app) and 8104 (API) are private to you.

## Run locally
```bash
bash scripts/codespace-start.sh
```
Open http://localhost:3104. AI summaries need `OPENROUTER_API_KEY` in `backend/.env` (model set by `OPENROUTER_MODEL`); without one, the plain-text summary is used.
