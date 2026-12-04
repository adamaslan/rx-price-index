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
Open http://localhost:3104. AI summaries use free OpenRouter models. Put `OPENROUTER_API_KEY` in `backend/.env` (get one at https://openrouter.ai/keys). The model is `google/gemma-4-31b-it:free` and must end in `:free`; a paid model id is refused before any request. `GEMINI_API_KEY` or `MISTRAL_API_KEY` are used only if you set them. Without any key, the plain-text summary is used.

## AI on the GitHub Pages demo
Pages has no server, so no key is stored in the repo or the build. Pick "real call, my OpenRouter key (free model)" on the demo page and paste your own free OpenRouter key. It stays in your browser (localStorage) and is sent only to openrouter.ai. If the call fails or no key is entered, the plain summary is used.
