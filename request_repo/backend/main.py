"""
main.py
-------
The ReQuest API. Run with:  uvicorn main:app --reload

Exposes REST endpoints for auth, prescriptions, sessions/reps, dashboards, and
messaging, plus two WebSocket endpoints that form the live band->game relay.

Auth note: routes use `current_user`, which accepts a Bearer token. For prototype
convenience there is also a DEV fallback header `X-Demo-User-Id` so the frontend
can be wired up before a full login flow exists. Disable by setting REQUEST_ENV=prod.
"""
import os
import datetime as dt
from collections import defaultdict

from fastapi import FastAPI, Depends, HTTPException, Header, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session as DBSession
from sqlalchemy import func

from database import Base, engine, get_db, SessionLocal
import models
from models import (User, Exercise, Prescription, Session, Rep, Message, Badge,
                    SensorReading, CheckIn, ClinicalHistory, ClinicalTimeline,
                    FeedPost, FeedComment, FeedKudos, Role, SessionStatus, RepQuality)
import schemas
import auth
import game_logic as gl
from obs_hub import registry, distance_to_rom

DEV = os.getenv("REQUEST_ENV", "dev") != "prod"

app = FastAPI(title="ReQuest API", version="0.1.0")

# Prototype CORS: allow the frontend (and the dropped HTML) to call in.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], allow_credentials=True,
    allow_methods=["*"], allow_headers=["*"],
)


@app.on_event("startup")
def startup():
    Base.metadata.create_all(bind=engine)


# ============================================================
# AUTH DEPENDENCY
# ============================================================
def current_user(
    db: DBSession = Depends(get_db),
    authorization: str | None = Header(default=None),
    x_demo_user_id: str | None = Header(default=None),
) -> User:
    user_id = None
    if authorization and authorization.lower().startswith("bearer "):
        data = auth.decode_token(authorization.split(" ", 1)[1])
        if data:
            user_id = int(data["sub"])
    if user_id is None and DEV and x_demo_user_id:
        user_id = int(x_demo_user_id)
    if user_id is None:
        raise HTTPException(401, "Not authenticated")
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(401, "Unknown user")
    return user


# ============================================================
# AUTH
# ============================================================
@app.post("/auth/login", response_model=schemas.TokenOut)
def login(body: schemas.LoginIn, db: DBSession = Depends(get_db)):
    user = db.query(User).filter(User.email == body.email).first()
    if not user or not auth.verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Invalid credentials")
    token = auth.create_token(user.id, user.role.value)
    return schemas.TokenOut(access_token=token, user_id=user.id,
                            role=user.role.value, name=user.name)


@app.get("/me")
def me(user: User = Depends(current_user)):
    return {"id": user.id, "name": user.name, "role": user.role.value,
            "level": user.level, "xp": user.xp, "xp_max": gl.LEVEL_XP,
            "streak": user.streak_count, "condition": user.condition,
            "avatar": user.avatar_initial}


# ============================================================
# EXERCISE LIBRARY
# ============================================================
@app.get("/exercises")
def list_exercises(db: DBSession = Depends(get_db)):
    return [
        {"id": e.id, "name": e.name, "target_joint": e.target_joint,
         "default_target_rom": e.default_target_rom, "enemy_type": e.enemy_type,
         "resistance_default": e.resistance_default}
        for e in db.query(Exercise).all()
    ]


# ============================================================
# PRESCRIPTIONS
# ============================================================
def _prescription_out(p: Prescription) -> dict:
    return {
        "id": p.id, "exercise_id": p.exercise_id, "exercise_name": p.exercise.name,
        "enemy_type": p.exercise.enemy_type, "sets": p.sets, "reps": p.reps,
        "target_rom": p.target_rom or p.exercise.default_target_rom,
        "resistance": p.resistance, "frequency": p.frequency, "active": p.active,
    }


@app.get("/patients/{patient_id}/prescriptions")
def get_prescriptions(patient_id: int, active_only: bool = True,
                      db: DBSession = Depends(get_db)):
    q = db.query(Prescription).filter(Prescription.patient_id == patient_id)
    if active_only:
        q = q.filter(Prescription.active == True)  # noqa: E712
    return [_prescription_out(p) for p in q.all()]


@app.post("/prescriptions")
def create_prescription(body: schemas.PrescriptionIn,
                        user: User = Depends(current_user),
                        db: DBSession = Depends(get_db)):
    if user.role != Role.physio:
        raise HTTPException(403, "Only clinicians can prescribe")
    p = Prescription(
        patient_id=body.patient_id, physio_id=user.id, exercise_id=body.exercise_id,
        sets=body.sets, reps=body.reps, target_rom=body.target_rom,
        resistance=body.resistance, frequency=body.frequency, active=True,
    )
    db.add(p); db.commit(); db.refresh(p)
    return _prescription_out(p)


@app.patch("/prescriptions/{pid}")
def patch_prescription(pid: int, body: schemas.PrescriptionPatch,
                       user: User = Depends(current_user),
                       db: DBSession = Depends(get_db)):
    if user.role != Role.physio:
        raise HTTPException(403, "Only clinicians can edit prescriptions")
    p = db.get(Prescription, pid)
    if not p:
        raise HTTPException(404, "Not found")
    for field, val in body.model_dump(exclude_unset=True).items():
        setattr(p, field, val)
    db.commit(); db.refresh(p)
    return _prescription_out(p)


# ============================================================
# SESSIONS & REPS
# ============================================================
@app.post("/sessions")
def start_session(user: User = Depends(current_user), db: DBSession = Depends(get_db)):
    s = Session(patient_id=user.id, status=SessionStatus.in_progress)
    db.add(s); db.commit(); db.refresh(s)
    return {"id": s.id, "status": s.status.value, "started_at": s.started_at}


@app.post("/sessions/{sid}/reps", response_model=schemas.RepOut)
def record_rep(sid: int, body: schemas.RepIn,
               user: User = Depends(current_user), db: DBSession = Depends(get_db)):
    s = db.get(Session, sid)
    if not s:
        raise HTTPException(404, "Session not found")
    quality = gl.classify_rep(body.peak_rom, body.target_rom)
    idx = db.query(func.count(Rep.id)).filter(Rep.session_id == sid).scalar() + 1
    rep = Rep(session_id=sid, prescription_id=body.prescription_id, rep_index=idx,
              peak_rom=body.peak_rom, target_rom=body.target_rom,
              quality=RepQuality(quality), duration_ms=body.duration_ms)
    db.add(rep)
    # award XP immediately so dashboards stay live
    gained = gl.xp_for_rep(quality)
    if gained:
        st = gl.apply_xp(user.level, user.xp, gained)
        user.level, user.xp = st["level"], st["xp"]
        s.xp_earned += gained
    db.commit(); db.refresh(rep)
    return schemas.RepOut(id=rep.id, rep_index=rep.rep_index, peak_rom=rep.peak_rom,
                          target_rom=rep.target_rom, quality=quality)


@app.post("/sessions/{sid}/complete")
def complete_session(sid: int, user: User = Depends(current_user),
                     db: DBSession = Depends(get_db)):
    s = db.get(Session, sid)
    if not s:
        raise HTTPException(404, "Session not found")
    s.status = SessionStatus.completed
    s.ended_at = gl.dt.datetime.now(dt.timezone.utc)
    # streak update
    user.streak_count = gl.update_streak(user.last_session_date, user.streak_count)
    user.last_session_date = s.ended_at
    # first-dungeon badge
    if not db.query(Badge).filter(Badge.user_id == user.id,
                                  Badge.code == "first_dungeon").first():
        db.add(Badge(user_id=user.id, code="first_dungeon", label="First Dungeon Cleared"))
    db.commit()
    return {"id": s.id, "status": s.status.value, "xp_earned": s.xp_earned,
            "level": user.level, "xp": user.xp, "streak": user.streak_count}


# ============================================================
# DASHBOARD AGGREGATIONS
# ============================================================
def _completed_by_day(db, patient_id, days=14):
    since = dt.date.today() - dt.timedelta(days=days)
    rows = (db.query(func.date(Rep.recorded_at), func.count(Rep.id))
            .join(Session, Session.id == Rep.session_id)
            .filter(Session.patient_id == patient_id,
                    Rep.recorded_at >= since,
                    Rep.quality != RepQuality.incomplete)
            .group_by(func.date(Rep.recorded_at)).all())
    out = {}
    for d, c in rows:
        out[d if isinstance(d, dt.date) else dt.date.fromisoformat(str(d))] = c
    return out


def _daily_prescribed(db, patient_id):
    return sum(p.daily_reps for p in db.query(Prescription).filter(
        Prescription.patient_id == patient_id, Prescription.active == True).all())  # noqa: E712


@app.get("/patients/{patient_id}/dashboard")
def patient_dashboard(patient_id: int, db: DBSession = Depends(get_db)):
    u = db.get(User, patient_id)
    if not u:
        raise HTTPException(404, "Patient not found")
    today_quest = [_prescription_out(p) for p in db.query(Prescription).filter(
        Prescription.patient_id == patient_id, Prescription.active == True).all()]  # noqa: E712
    prescribed = _daily_prescribed(db, patient_id)
    adh = gl.adherence_series(prescribed, _completed_by_day(db, patient_id), days=7)
    return {
        "player": {"name": u.name, "level": u.level, "xp": u.xp,
                   "xp_max": gl.LEVEL_XP, "streak": u.streak_count,
                   "condition": u.condition},
        "today_quest": today_quest,
        "daily_prescribed_reps": prescribed,
        "recovery_trend": adh["series"],
        "adherence_avg": adh["average"],
    }


@app.get("/patients/{patient_id}/journey")
def patient_journey(patient_id: int, db: DBSession = Depends(get_db)):
    """Strava/WHOOP-style page data: weekly volume, records, badges, rings."""
    completed = _completed_by_day(db, patient_id, days=14)
    weekly = []
    for i in range(13, -1, -1):
        day = dt.date.today() - dt.timedelta(days=i)
        weekly.append({"date": day.isoformat(), "reps": completed.get(day, 0)})
    # personal records
    best_rom = (db.query(func.max(Rep.peak_rom)).join(Session)
                .filter(Session.patient_id == patient_id).scalar() or 0)
    longest = db.get(User, patient_id).streak_count
    perfect_total = (db.query(func.count(Rep.id)).join(Session)
                     .filter(Session.patient_id == patient_id,
                             Rep.quality == RepQuality.perfect).scalar() or 0)
    badges = [{"code": b.code, "label": b.label, "earned_at": b.earned_at}
              for b in db.query(Badge).filter(Badge.user_id == patient_id).all()]
    prescribed = _daily_prescribed(db, patient_id)
    adh = gl.adherence_series(prescribed, completed, days=7)
    return {
        "rings": {"recovery": min(100, adh["average"] + 10),
                  "strain": min(100, sum(w["reps"] for w in weekly[-3:])),
                  "rom_goal": min(100, round(best_rom / 120 * 100))},
        "weekly_volume": weekly,
        "records": {"best_rom_deg": best_rom, "longest_streak": longest,
                    "perfect_reps": perfect_total},
        "badges": badges,
    }


@app.get("/physio/{physio_id}/caseload")
def physio_caseload(physio_id: int, db: DBSession = Depends(get_db)):
    patients = db.query(User).filter(User.physio_id == physio_id,
                                     User.role == Role.patient).all()
    out = []
    for p in patients:
        prescribed = _daily_prescribed(db, p.id)
        adh = gl.adherence_series(prescribed, _completed_by_day(db, p.id), days=7)
        days_since = None
        if p.last_session_date:
            days_since = (dt.date.today() - p.last_session_date.date()).days
        alerts = gl.build_alerts(days_since, adh["average"])
        out.append({
            "id": p.id, "name": p.name, "condition": p.condition,
            "level": p.level, "adherence": adh["average"],
            "days_since_last": days_since,
            "alert": {"level": alerts[0].level, "message": alerts[0].message},
        })
    return out


@app.get("/physio/{physio_id}/patients/{patient_id}")
def physio_patient_detail(physio_id: int, patient_id: int, db: DBSession = Depends(get_db)):
    p = db.get(User, patient_id)
    if not p:
        raise HTTPException(404, "Patient not found")
    prescribed = _daily_prescribed(db, patient_id)
    completed = _completed_by_day(db, patient_id, days=14)
    adh = gl.adherence_series(prescribed, completed, days=7)
    days_since = (dt.date.today() - p.last_session_date.date()).days if p.last_session_date else None
    alerts = gl.build_alerts(days_since, adh["average"])
    return {
        "patient": {"id": p.id, "name": p.name, "condition": p.condition,
                    "level": p.level, "streak": p.streak_count},
        "metrics": {"adherence_avg": adh["average"],
                    "daily_prescribed_reps": prescribed,
                    "days_since_last": days_since},
        "adherence_series": adh["series"],
        "prescriptions": [_prescription_out(x) for x in db.query(Prescription).filter(
            Prescription.patient_id == patient_id).all()],
        "alerts": [{"level": a.level, "code": a.code, "message": a.message} for a in alerts],
    }


# ============================================================
# MESSAGING
# ============================================================
@app.get("/messages")
def get_messages(with_user: int, user: User = Depends(current_user),
                 db: DBSession = Depends(get_db)):
    msgs = (db.query(Message).filter(
        ((Message.sender_id == user.id) & (Message.recipient_id == with_user)) |
        ((Message.sender_id == with_user) & (Message.recipient_id == user.id)))
        .order_by(Message.sent_at).all())
    return [{"id": m.id, "sender_id": m.sender_id, "recipient_id": m.recipient_id,
             "body": m.body, "sent_at": m.sent_at, "read": m.read} for m in msgs]


@app.post("/messages")
def send_message(body: schemas.MessageIn, user: User = Depends(current_user),
                 db: DBSession = Depends(get_db)):
    m = Message(sender_id=user.id, recipient_id=body.recipient_id, body=body.body)
    db.add(m); db.commit(); db.refresh(m)
    return {"id": m.id, "sender_id": m.sender_id, "recipient_id": m.recipient_id,
            "body": m.body, "sent_at": m.sent_at, "read": m.read}


# ============================================================
# LIVE TELEMETRY — the band -> game relay
# ============================================================
@app.websocket("/ws/game/{session_id}")
async def ws_game(websocket: WebSocket, session_id: int, target_rom: int = 78):
    """Game/frontend subscribes here to receive live ROM + rep events."""
    await websocket.accept()
    hub = registry.get_or_create(session_id, target_rom)
    await hub.add_game_client(websocket)
    try:
        while True:
            # game may send control frames (e.g. switch encounter -> new target)
            msg = await websocket.receive_json()
            if msg.get("type") == "set_target":
                hub.set_target(int(msg["target_rom"]))
    except WebSocketDisconnect:
        await hub.remove_game_client(websocket)


@app.websocket("/ws/band/{session_id}")
async def ws_band(websocket: WebSocket, session_id: int, target_rom: int = 78):
    """
    Wristbands (or the simulator) push raw frames here:
        {"distance_mm": 410.0, "accel": [x,y,z]}
    The hub derives ROM, runs rep detection, persists completed reps, and
    broadcasts an enriched frame to all game clients on this session.
    """
    await websocket.accept()
    hub = registry.get_or_create(session_id, target_rom)
    db = SessionLocal()
    try:
        while True:
            frame = await websocket.receive_json()
            distance = float(frame.get("distance_mm", 150.0))
            accel = frame.get("accel", [0, 0, 0])
            rom = distance_to_rom(distance)

            # lightweight raw audit trail
            db.add(SensorReading(session_id=session_id, band_distance_mm=distance,
                                 rom_deg=rom, accel_x=accel[0], accel_y=accel[1],
                                 accel_z=accel[2]))

            rep = hub.detector.feed(rom)
            payload = {"type": "telemetry", "rom_deg": rom,
                       "stretch": round(rom / gl.ROM_MAX_DEG, 3),
                       "target_rom": hub.detector.target_rom}
            if rep:
                hub.rep_count += 1
                idx = hub.rep_count
                db.add(Rep(session_id=session_id, rep_index=idx,
                           peak_rom=rep["peak_rom"], target_rom=hub.detector.target_rom,
                           quality=RepQuality(rep["quality"])))
                db.commit()
                payload.update({"rep_counted": True, "quality": rep["quality"],
                                "rep_index": idx, "xp": gl.xp_for_rep(rep["quality"])})
            else:
                db.commit()
            await hub.broadcast(payload)
    except WebSocketDisconnect:
        pass
    finally:
        db.close()


# ============================================================
#  SELF-REPORTED CHECK-INS  (pain / soreness / how it felt)
# ============================================================
@app.post("/patients/{patient_id}/checkins", response_model=schemas.CheckInOut)
def create_checkin(patient_id: int, body: schemas.CheckInIn,
                   user: User = Depends(current_user), db: DBSession = Depends(get_db)):
    c = CheckIn(patient_id=patient_id, session_id=body.session_id,
                pain=body.pain, soreness=body.soreness, feel=body.feel, note=body.note)
    db.add(c); db.commit(); db.refresh(c)
    return c


@app.get("/patients/{patient_id}/checkins", response_model=list[schemas.CheckInOut])
def list_checkins(patient_id: int, limit: int = 10, db: DBSession = Depends(get_db)):
    rows = (db.query(CheckIn).filter(CheckIn.patient_id == patient_id)
            .order_by(CheckIn.recorded_at.desc()).limit(limit).all())
    return rows


# ============================================================
#  CLINICAL HISTORY  (the physio "Medical records" modal)
# ============================================================
@app.get("/patients/{patient_id}/history")
def get_history(patient_id: int, db: DBSession = Depends(get_db)):
    h = db.get(ClinicalHistory, patient_id)
    if not h:
        raise HTTPException(404, "No clinical history on file")
    tl = (db.query(ClinicalTimeline).filter(ClinicalTimeline.patient_id == patient_id)
          .order_by(ClinicalTimeline.created_at.desc()).all())
    return {
        "dob": h.dob, "occupation": h.occupation, "onset": h.onset,
        "mechanism": h.mechanism, "surgery": h.surgery, "imaging": h.imaging,
        "medications": [m for m in (h.medications or "").split(", ") if m],
        "allergies": h.allergies,
        "prior_episodes": [e for e in (h.prior_episodes or "").split("\n") if e],
        "rom": {"start": h.rom_start, "now": h.rom_now,
                "target": h.rom_target, "strength": h.strength},
        "physio_outlook": h.physio_outlook,
        "timeline": [{"label": t.label, "note": t.note} for t in tl],
    }


# ============================================================
#  AI PERFORMANCE INSIGHTS  (Journey coach card)  + physio outlook
# ============================================================
@app.get("/patients/{patient_id}/insights")
def get_insights(patient_id: int, db: DBSession = Depends(get_db)):
    today = dt.date.today()

    def avg_rom(d0, d1):
        return (db.query(func.avg(Rep.peak_rom)).join(Session)
                .filter(Session.patient_id == patient_id,
                        Rep.recorded_at >= d0, Rep.recorded_at < d1).scalar())

    this_w = avg_rom(today - dt.timedelta(days=7), today + dt.timedelta(days=1))
    last_w = avg_rom(today - dt.timedelta(days=14), today - dt.timedelta(days=7))
    rom_change = (this_w - last_w) if (this_w and last_w) else None

    total = (db.query(func.count(Rep.id)).join(Session)
             .filter(Session.patient_id == patient_id).scalar()) or 0
    good = (db.query(func.count(Rep.id)).join(Session)
            .filter(Session.patient_id == patient_id,
                    Rep.quality != RepQuality.incomplete).scalar()) or 0
    quality_pct = (good / total * 100) if total else None

    u = db.get(User, patient_id)
    last_ci = (db.query(CheckIn).filter(CheckIn.patient_id == patient_id)
               .order_by(CheckIn.recorded_at.desc()).first())
    latest_pain = last_ci.pain if last_ci else None
    worst = "Single-Arm Row to Press" if (latest_pain and latest_pain >= 4) else None

    out = gl.build_insights(rom_change, quality_pct,
                            u.streak_count if u else 0, latest_pain, worst)
    h = db.get(ClinicalHistory, patient_id)
    out["physio_outlook"] = h.physio_outlook if h else None
    return out


# ============================================================
#  COMMUNITY FEED  (share a session · cheers · comments)
# ============================================================
def _feed_out(p: FeedPost, db: DBSession, viewer_id: int | None = None):
    liked = False
    if viewer_id is not None:
        liked = (db.query(FeedKudos)
                 .filter(FeedKudos.post_id == p.id, FeedKudos.user_id == viewer_id)
                 .first() is not None)
    return {
        "id": p.id, "name": p.user.name, "init": p.user.avatar_initial,
        "you": (viewer_id == p.user_id), "title": p.title,
        "when": p.created_at.isoformat(),
        "metrics": [["Reps", str(p.reps)], ["ROM avg", f"{p.rom_avg}\u00b0"], ["XP", f"+{p.xp}"]],
        "note": p.note, "feel": p.feel, "kudos": p.kudos, "liked": liked,
        "comments": [{"who": c.author.name, "text": c.body} for c in p.comments],
    }


@app.get("/feed")
def get_feed(db: DBSession = Depends(get_db), x_demo_user_id: str | None = Header(default=None)):
    viewer = int(x_demo_user_id) if x_demo_user_id else None
    posts = db.query(FeedPost).order_by(FeedPost.created_at.desc()).all()
    return [_feed_out(p, db, viewer) for p in posts]


@app.post("/feed")
def create_feed_post(body: schemas.FeedPostIn,
                     user: User = Depends(current_user), db: DBSession = Depends(get_db)):
    p = FeedPost(user_id=user.id, session_id=body.session_id, title=body.title,
                 reps=body.reps, rom_avg=body.rom_avg, xp=body.xp,
                 feel=body.feel, note=body.note, kudos=0)
    db.add(p); db.commit(); db.refresh(p)
    return _feed_out(p, db, user.id)


@app.post("/feed/{post_id}/kudos")
def toggle_kudos(post_id: int, user: User = Depends(current_user), db: DBSession = Depends(get_db)):
    p = db.get(FeedPost, post_id)
    if not p:
        raise HTTPException(404, "Post not found")
    existing = (db.query(FeedKudos)
                .filter(FeedKudos.post_id == post_id, FeedKudos.user_id == user.id).first())
    if existing:
        db.delete(existing); p.kudos = max(0, p.kudos - 1); liked = False
    else:
        db.add(FeedKudos(post_id=post_id, user_id=user.id)); p.kudos += 1; liked = True
    db.commit()
    return {"id": post_id, "kudos": p.kudos, "liked": liked}


@app.post("/feed/{post_id}/comments")
def add_comment(post_id: int, body: schemas.FeedCommentIn,
                user: User = Depends(current_user), db: DBSession = Depends(get_db)):
    p = db.get(FeedPost, post_id)
    if not p:
        raise HTTPException(404, "Post not found")
    c = FeedComment(post_id=post_id, author_id=user.id, body=body.body)
    db.add(c); db.commit(); db.refresh(c)
    return {"who": user.name, "text": c.body}


@app.get("/")
def root():
    return {"service": "ReQuest API", "docs": "/docs",
            "live": ["/ws/band/{session_id}", "/ws/game/{session_id}"]}
