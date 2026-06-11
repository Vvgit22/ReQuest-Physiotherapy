"""
seed.py
-------
Populates the DB with the same demo cast as the HTML prototype so the dashboards
have something to show. Run once:  python seed.py

Creates Dr. Sarah Miller (physio) + four patients, the exercise library, active
prescriptions, ~10 days of realistic session/rep history, badges, and a couple
of chat messages.
"""
import datetime as dt
import random

from database import Base, engine, SessionLocal
import models
from models import (User, Exercise, Prescription, Session, Rep, Message, Badge,
                    CheckIn, ClinicalHistory, ClinicalTimeline,
                    FeedPost, FeedComment, FeedKudos,
                    Role, SessionStatus, RepQuality)
import auth
import game_logic as gl

random.seed(12)


def run():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()

    # ---- physio ----
    physio = User(name="Dr. Sarah Miller", email="s.miller@request.health",
                  password_hash=auth.hash_password("demo"), role=Role.physio,
                  avatar_initial="S")
    db.add(physio); db.flush()

    # ---- exercise library ----
    lib = [
        Exercise(name="Banded Lateral Raises", target_joint="shoulder",
                 default_target_rom=78, enemy_type="slime", resistance_default="medium"),
        Exercise(name="Terminal Knee Extensions", target_joint="knee",
                 default_target_rom=85, enemy_type="bat", resistance_default="medium"),
        Exercise(name="Seated Leg Extensions", target_joint="knee",
                 default_target_rom=90, enemy_type="ogre", resistance_default="heavy"),
        Exercise(name="Banded Clamshells", target_joint="hip",
                 default_target_rom=70, enemy_type="slime", resistance_default="light"),
    ]
    db.add_all(lib); db.flush()

    # ---- patients (name, condition, level, xp, streak, prescriptions[(ex_idx, sets, reps)]) ----
    patients_spec = [
        ("Marcus Aurelius", "ACL reconstruction", 14, 340, 12,
         [(0, 3, 12), (1, 3, 15), (2, 3, 10)], "M"),
        ("Sarah Jenkins", "Patellar tendinopathy", 9, 120, 6,
         [(1, 3, 15), (2, 3, 10)], "S"),
        ("Robert Chen", "Ankle impingement", 11, 410, 8,
         [(0, 3, 12), (3, 3, 15)], "R"),
        ("Elena Rodriguez", "Hip labral tear", 6, 80, 2,
         [(3, 3, 15), (1, 3, 15)], "E"),
    ]

    patients = []
    for name, cond, lvl, xp, streak, presc, ini in patients_spec:
        p = User(name=name, email=name.split()[0].lower() + "@demo.health",
                 password_hash=auth.hash_password("demo"), role=Role.patient,
                 avatar_initial=ini, level=lvl, xp=xp, streak_count=streak,
                 condition=cond, physio_id=physio.id)
        db.add(p); db.flush()
        for ex_idx, sets, reps in presc:
            db.add(Prescription(patient_id=p.id, physio_id=physio.id,
                                exercise_id=lib[ex_idx].id, sets=sets, reps=reps,
                                target_rom=lib[ex_idx].default_target_rom,
                                resistance=lib[ex_idx].resistance_default,
                                frequency="daily", active=True))
        patients.append((p, presc))
    db.flush()

    # ---- history: build sessions/reps over the last ~12 days ----
    # adherence varies per patient so the physio dashboard shows a spread.
    adherence_profile = [0.92, 0.6, 0.85, 0.35]  # matches the cast above
    today = dt.date.today()
    for (p, presc), profile in zip(patients, adherence_profile):
        last_done = None
        for d in range(12, -1, -1):
            day = today - dt.timedelta(days=d)
            # skip some days based on adherence to create gaps/streaks
            if random.random() > profile:
                continue
            ts = dt.datetime.combine(day, dt.time(hour=18, minute=random.randint(0, 50)),
                                     tzinfo=dt.timezone.utc)
            s = Session(patient_id=p.id, started_at=ts,
                        ended_at=ts + dt.timedelta(minutes=11),
                        status=SessionStatus.completed)
            db.add(s); db.flush()
            idx = 0
            for ex_idx, sets, reps in presc:
                target = lib[ex_idx].default_target_rom
                total = sets * reps
                # most reps clear target; a few fall short
                for _ in range(total):
                    idx += 1
                    peak = target + random.randint(-6, 12)
                    quality = gl.classify_rep(peak, target)
                    s.xp_earned += gl.xp_for_rep(quality)
                    db.add(Rep(session_id=s.id, rep_index=idx, peak_rom=peak,
                               target_rom=target, quality=RepQuality(quality),
                               duration_ms=random.randint(1800, 3200),
                               recorded_at=ts + dt.timedelta(seconds=idx * 4)))
            last_done = ts
        if last_done:
            p.last_session_date = last_done

    # ---- badges ----
    db.add(Badge(user_id=patients[0][0].id, code="first_dungeon", label="First Dungeon Cleared"))
    db.add(Badge(user_id=patients[0][0].id, code="7_day_streak", label="7-Day Streak"))
    db.add(Badge(user_id=patients[2][0].id, code="perfect_50", label="50 Perfect Reps"))

    # ---- a couple of chat messages (Marcus <-> Dr Miller) ----
    marcus = patients[0][0]
    db.add(Message(sender_id=physio.id, recipient_id=marcus.id,
                   body="Great consistency this week, Marcus. How's the knee feeling on the leg extensions?"))
    db.add(Message(sender_id=marcus.id, recipient_id=physio.id,
                   body="Feeling stronger! The ogre's still tough but I cleared it twice."))

    # ---- clinical history + timeline (the physio "Medical records" modal) ----
    histories = [
        dict(dob="14 Mar 1989", occupation="Software engineer", onset="12 weeks ago",
             mechanism="Non-contact pivot injury playing football",
             surgery="ACL reconstruction (hamstring autograft) — 8 weeks ago",
             imaging="MRI: complete ACL tear, grade II MCL sprain (since healed)",
             medications="Paracetamol PRN, NSAIDs stopped wk 4", allergies="None known",
             prior_episodes="2021 — left ankle sprain, full recovery\n2019 — patellar tendinopathy, resolved with loading program",
             rom_start="45\u00b0", rom_now="92\u00b0", rom_target="135\u00b0", strength="68% limb symmetry",
             physio_outlook="Strong progress through Phase 2 — ROM gains are on track for discharge criteria. Holding intensity and monitoring shoulder soreness.",
             timeline=[("Wk 8", "Cleared for resistance-band loading. Pain 2/10, excellent adherence."),
                       ("Wk 5", "Swelling resolved. Began closed-chain strengthening."),
                       ("Wk 2", "Post-op review. ROM 45\u00b0. Started isometrics."),
                       ("Wk 0", "ACL reconstruction surgery (hamstring autograft).")]),
        dict(dob="02 Jul 1996", occupation="Marathon runner / barista", onset="6 weeks ago",
             mechanism="Overuse — sharp increase in training volume",
             surgery="None — conservative management",
             imaging="US: thickening of the patellar tendon, no tear",
             medications="Topical NSAID gel", allergies="Penicillin",
             prior_episodes="2023 — shin splints, settled with rest",
             rom_start="80\u00b0", rom_now="88\u00b0", rom_target="110\u00b0", strength="74% limb symmetry",
             physio_outlook="Adherence has slipped this week and pain is reported at 4/10 after sessions. Consider titrating volume and a check-in call.",
             timeline=[("Wk 6", "Adherence slipping (68%). Reports pain 4/10 after sessions."),
                       ("Wk 3", "Introduced heavy slow resistance-band work."),
                       ("Wk 0", "Initial assessment. Diagnosed patellar tendinopathy.")]),
        dict(dob="19 Nov 1991", occupation="Warehouse operative", onset="10 weeks ago",
             mechanism="Repetitive dorsiflexion loading; prior recurrent sprains",
             surgery="Arthroscopic debridement — 6 weeks ago",
             imaging="MRI: anterior bony impingement, mild synovitis",
             medications="None currently", allergies="None known",
             prior_episodes="2018–2022 — recurrent lateral ankle sprains (x4)",
             rom_start="55\u00b0", rom_now="90\u00b0", rom_target="95\u00b0", strength="91% limb symmetry",
             physio_outlook="Outstanding adherence and near discharge criteria. Excellent candidate to taper supervised sessions.",
             timeline=[("Wk 6", "Outstanding adherence (100%). Near discharge criteria."),
                       ("Wk 3", "Full weight-bearing. Proprioception work added."),
                       ("Wk 0", "Arthroscopic debridement of anterior impingement.")]),
        dict(dob="27 Jan 1994", occupation="Yoga instructor", onset="14 weeks ago",
             mechanism="Gradual onset; deep flexion + rotation aggravates",
             surgery="None — trial of conservative management",
             imaging="MR arthrogram: anterosuperior labral tear",
             medications="Paracetamol PRN, considering corticosteroid injection", allergies="Latex",
             prior_episodes="No significant prior hip history",
             rom_start="60\u00b0", rom_now="72\u00b0", rom_target="120\u00b0", strength="59% limb symmetry",
             physio_outlook="Low adherence (45%) and pain 5/10 — overdue for follow-up. Re-engage and simplify the program.",
             timeline=[("Wk 14", "Adherence low (45%), 3 days since last session. Pain 5/10."),
                       ("Wk 8", "Reduced aggravating positions. Glute activation program."),
                       ("Wk 0", "Initial assessment. Suspected labral tear, confirmed on imaging.")]),
    ]
    for (p, _), h in zip(patients, histories):
        tl = h.pop("timeline")
        db.add(ClinicalHistory(patient_id=p.id, **h))
        base = dt.datetime.utcnow()
        for i, (label, note) in enumerate(tl):
            db.add(ClinicalTimeline(patient_id=p.id, label=label, note=note,
                                    created_at=base - dt.timedelta(days=i)))

    # ---- a few self-reported check-ins for Marcus ----
    ci_spec = [(3, 4, "Tough", "Shoulder tight on the row-to-press — eased after warm-up reps.", 1),
               (2, 2, "Good", "Smooth session, hit full range on the external rotations.", 2),
               (4, 3, "OK", "A bit achy but cleared every encounter.", 4)]
    for pain, sore, feel, note, days_ago in ci_spec:
        db.add(CheckIn(patient_id=marcus.id, pain=pain, soreness=sore, feel=feel, note=note,
                       recorded_at=dt.datetime.utcnow() - dt.timedelta(days=days_ago)))

    # ---- community feed (posts + kudos + comments) ----
    by_name = {p.name.split()[0]: p for p, _ in patients}
    feed_spec = [
        (marcus, "Cleared the Crystal Caverns", 37, 89, 120, None,
         "Defeated all 3 encounters at 94% rep quality. New PB on row-to-press depth!",
         24, [("Dr. Sarah Miller", "Excellent control on those reps \U0001f44f"), ("Robert", "Beast mode \U0001f525")]),
        (by_name["Robert"], "Morning rehab run", 42, 91, 150, "Strong",
         "Shoulder feeling strong — full clear, no skipped reps.",
         31, [("Sarah", "Crushing it! \U0001f4aa")]),
        (by_name["Sarah"], "Quick evening session", 18, 74, 60, "OK",
         "Short on time but kept the streak alive. External rotations still tight.",
         12, [("Marcus", "Nice streak save!")]),
        (by_name["Elena"], "Easing back in", 15, 70, 50, "Tough",
         "Hip was sore but I logged a light session. Small wins.",
         9, []),
    ]
    name_to_user = {"Dr. Sarah Miller": physio, "Marcus": marcus,
                    "Robert": by_name["Robert"], "Sarah": by_name["Sarah"],
                    "Elena": by_name["Elena"]}
    for owner, title, reps, rom, xp, feel, note, kudos, comments in feed_spec:
        fp = FeedPost(user_id=owner.id, title=title, reps=reps, rom_avg=rom, xp=xp,
                      feel=feel, note=note, kudos=kudos)
        db.add(fp); db.flush()
        for who, text in comments:
            author = name_to_user.get(who, physio)
            db.add(FeedComment(post_id=fp.id, author_id=author.id, body=text))

    db.commit()
    print("Seeded:")
    print(f"  physio:   {physio.name} (id={physio.id})  login s.miller@request.health / demo")
    for p, _ in patients:
        n_sessions = db.query(Session).filter(Session.patient_id == p.id).count()
        print(f"  patient:  {p.name:18s} id={p.id}  lvl {p.level}  sessions={n_sessions}")
    db.close()


if __name__ == "__main__":
    run()
