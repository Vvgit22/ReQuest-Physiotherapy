# ReQuest — Backend

The API behind ReQuest, the gamified at-home physiotherapy product (twin wearable
wristbands + resistance band → a pixel-RPG that turns prescribed exercises into
dungeon encounters). Built with **FastAPI + SQLAlchemy + SQLite**, matching the
Python stack already used in the `Vvgit22/DappProject` repo so the two can converge.

## What it does (the seven jobs)

1. **Identity & roles** — patients and physiotherapists, with a caseload link
   (one physio → many patients). `auth.py` handles password hashing + JWTs.
2. **Exercise library & prescriptions** — the catalogue of exercises (target ROM,
   joint, and which game enemy each maps to) and the programs a physio assigns.
3. **Live sensor telemetry** — `/ws/band` ingests the wristband stream (UWB
   distance → range of motion), detects clean reps, and relays everything live to
   `/ws/game`. This is the heart of the system.
4. **Sessions & reps** — each play-through is a session; every rep stores its peak
   ROM, quality (perfect / good / incomplete), and timing.
5. **Gamification** — XP, levels, streaks, badges, personal records, all computed
   from real reps (`game_logic.py`).
6. **Dashboard aggregations** — adherence %, recovery trends, weekly rep volume,
   readiness rings, and clinical alerts (patient inactive, adherence dropping, ROM
   regressing).
7. **Messaging** — the patient ⇄ physio chat thread.

## Files

| File | Role |
|------|------|
| `database.py` | SQLAlchemy engine/session (SQLite by default, Postgres via `DATABASE_URL`) |
| `models.py` | ORM models (users, exercises, prescriptions, sessions, reps, messages, badges, sensor readings, check-ins, clinical history + timeline, feed posts + comments + kudos) |
| `schemas.py` | Pydantic request/response shapes |
| `game_logic.py` | Rep detection, XP/levels, streaks, adherence, alerts, AI insight summaries (pure, unit-tested) |
| `obs_hub.py` | WebSocket connection manager — the band↔game relay |
| `auth.py` | Password hashing + JWT (degrades gracefully if crypto libs absent) |
| `main.py` | FastAPI app: all REST routes + the two WebSocket endpoints |
| `seed.py` | Loads the demo cast (Dr. Miller + 4 patients) and ~12 days of history |
| `band_simulator.py` | Streams fake wristband telemetry so you can test with no hardware |
| `test_api.py` | Smoke tests for the logic and the endpoints |

## Run it

```bash
pip install -r requirements.txt
python seed.py                      # create + populate request.db
uvicorn main:app --reload           # API on http://localhost:8000
```

Open **http://localhost:8000/docs** for the interactive Swagger UI.

Run the tests:

```bash
python test_api.py
```

See the live relay in action (server must be running):

```bash
# in one terminal: start a session, note its id (or POST /sessions)
# in another:
python band_simulator.py --session 1 --reps 12 --target 78
```

…then connect a game client to `ws://localhost:8000/ws/game/1` to watch the reps
arrive live.

## Key endpoints

```
POST /auth/login                              -> JWT
GET  /me

GET  /exercises
GET  /patients/{id}/prescriptions
POST /prescriptions                           (physio only)
PATCH /prescriptions/{id}                     (physio only)

POST /sessions
POST /sessions/{id}/reps                      (REST fallback for recording a rep)
POST /sessions/{id}/complete

GET  /patients/{id}/dashboard                 -> Home view data
GET  /patients/{id}/journey                   -> Strava/WHOOP view data
GET  /physio/{id}/caseload                    -> Clinic sidebar
GET  /physio/{id}/patients/{patient_id}       -> Clinic patient detail

GET  /messages?with_user={id}
POST /messages

GET  /patients/{id}/checkins                  -> recent self-reports
POST /patients/{id}/checkins                  <- pain/soreness/feel/note (Check-in page)
GET  /patients/{id}/history                   -> clinical history + timeline (Medical records)
GET  /patients/{id}/insights                  -> AI coach summary + physio outlook (Journey)

GET  /feed                                    -> community feed (pass X-Demo-User-Id for `liked`)
POST /feed                                     <- share a session as a post
POST /feed/{id}/kudos                          -> toggle a cheer (returns new count + liked)
POST /feed/{id}/comments                       <- comment on a post

WS   /ws/band/{session_id}                    <- wristbands push frames
WS   /ws/game/{session_id}                    -> game receives live ROM + rep events
```

## How it maps to the prototype

Each endpoint corresponds to a section of the HTML/React prototype:

- **Home** → `GET /patients/{id}/dashboard` (level, streak, today's quest, recovery trend)
- **Journey** → `GET /patients/{id}/journey` (rings, weekly volume, records, badges)
- **Play** → the WebSocket pair. The game's ROM meter is driven by `/ws/game`
  `telemetry` frames; each `rep_counted` event is one hit on the enemy.
- **Clinic** → `GET /physio/{id}/caseload` + `/patients/{patient_id}` (adherence,
  alerts, prescriptions)
- **Check-in** (self-report) → `POST /patients/{id}/checkins`; the physio reads them
  back via `GET /patients/{id}/checkins`, and a high pain score is what surfaces the
  clinical alert on the Clinic page.
- **Feed / Share a session** → `GET/POST /feed`, with `POST /feed/{id}/kudos` (cheers)
  and `POST /feed/{id}/comments`. `FeedKudos` tracks who cheered so a cheer can be
  toggled and each viewer sees their own `liked` state.
- **Journey AI coach + physio outlook** → `GET /patients/{id}/insights`. The summary
  and headline tiles are computed from real metrics (this-week vs last-week average
  `Rep.peak_rom`, rep-quality %, current streak, latest reported pain); `physio_outlook`
  is the clinician's summarized note stored on `ClinicalHistory`.
- **Medical records** (physio) → `GET /patients/{id}/history`, returning the
  `ClinicalHistory` row (onset, mechanism, surgery, imaging, meds, allergies, ROM/strength)
  plus the `ClinicalTimeline` entries.

The rep-detection rule in `game_logic.RepDetector` deliberately mirrors the
prototype: a rep only counts once the patient pulls into the target zone **and
returns to rest**, so half-reps don't score — that's what enforces full range of
motion.

## Auth note (prototype convenience)

Routes accept a `Bearer` token from `/auth/login`. While prototyping, they also
accept a `X-Demo-User-Id` header so the frontend can be wired up before a full
login flow exists. Set `REQUEST_ENV=prod` to disable that fallback. All seeded
users have the password `demo`.

## For production

- Swap SQLite → Postgres via `DATABASE_URL`.
- Set a real `REQUEST_SECRET` and `REQUEST_ENV=prod`.
- Add Alembic migrations (the current `create_all` is fine for prototyping).
- Lock down CORS `allow_origins` to the real frontend domain.
- Calibrate `distance_to_rom()` per patient (rest/full band distances).
