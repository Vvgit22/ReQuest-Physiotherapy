# ReQuest

Gamified at-home physiotherapy. Two wearable wristbands + a resistance band turn a
clinician's prescribed exercises into a 2D pixel-dungeon RPG: each exercise is an
enemy encounter and each rep is damage. Progress and adherence sync back to the
physiotherapist's dashboard.

University group project (Group 12, 2026).

## What's in here

- **`index.html`** — the full interactive prototype. Self-contained: open it in any
  modern browser, no install or build step. Includes the patient app (Mission
  Control, Journey, Feed with friends/squads, the dungeon game + band calibration,
  check-ins, animated exercise tutorials), the clinician dashboard (caseload,
  per-patient prescriptions, adjust reps/frequency, two-way messaging, consistency
  + clinical-alert views), a demo login, and an accessibility/settings panel.
- **`backend/`** — a FastAPI + SQLAlchemy reference API (auth, prescriptions,
  sessions/reps, messages, feed, check-ins, WebSocket band relay). Optional; the
  prototype runs without it.

## Run the prototype

Open `index.html` in a browser. That's it. (Fonts load from the web, so it looks
best online; data is in-memory and resets on refresh — intended for demos.)

Or view it live via GitHub Pages: Settings → Pages → deploy from `main` / root.

## Run the backend (optional)

```
cd backend
pip install -r requirements.txt
uvicorn main:app --reload
```
