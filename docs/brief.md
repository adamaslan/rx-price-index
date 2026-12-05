# Rx Price Index: brief

**Branch:** `feat/ai-intake-stub` (head `a69059f`, nothing unpushed)
**Open PR:** #2, "Add AI intake step and stub model for no-key runs" (base `main`, mergeable)
**Tests:** 18 backend tests passed on 2026-12-02

## What changed

1. **Backend and frontend** (`61bebfb`): FastAPI API, Tailwind screen, Codespace config.
2. **Static demo** (`2e76bd3`): an in-browser copy of the engine for GitHub Pages.
3. **Housekeeping** (`cd87585`): static export output is ignored by git.
4. **AI intake** (`a69059f`, PR #2): free text becomes workflow fields. Uses AI when a key is set; otherwise, or on any failure, a deterministic stub answers.

Unmerged: `feat/mock-ai-summary` (`54d4048`), a mock AI summary for the demo.

## Where things stand

- The live Pages demo is built from `main`, which has no intake step. It deploys only when `main` changes.
- Merging PR #2 would bring intake to `main` and trigger the Pages deploy.

## Next step

1. Confirm PR #2 is still open and mergeable.
2. Run the backend tests and build the frontend (not yet run on this branch).
3. Ask for the owner's yes before merging PR #2.

## Files

- Change page: `docs/changes-deluxe.html`, also published as a private Artifact: https://claude.ai/artifact/RSPXwjdmhb1cVMVnd8Dbe5
- PDF of the change page: `docs/changes-deluxe.pdf`
- Agent handoff brief (read by the new session): `.claude/fresh-session-brief.md`

## Not verified

- Live AI calls (no keys used)
- Frontend build and lint
- The GitHub Pages deploy
