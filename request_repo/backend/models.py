"""
models.py
---------
The data model for ReQuest. Eight tables across the domains described in the
README: identity, exercise library, prescriptions, sessions, reps, messages,
badges, and a lightweight raw-telemetry log.
"""
import datetime as dt
from sqlalchemy import (
    Column, Integer, String, Float, Boolean, DateTime, ForeignKey, Text, Enum
)
from sqlalchemy.orm import relationship
from database import Base

import enum


def utcnow():
    return dt.datetime.now(dt.timezone.utc)


# ---------- enums ----------
class Role(str, enum.Enum):
    patient = "patient"
    physio = "physio"


class SessionStatus(str, enum.Enum):
    in_progress = "in_progress"
    completed = "completed"
    abandoned = "abandoned"


class RepQuality(str, enum.Enum):
    perfect = "perfect"
    good = "good"
    incomplete = "incomplete"


# ---------- identity ----------
class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    email = Column(String, unique=True, nullable=False)
    password_hash = Column(String, nullable=False)
    role = Column(Enum(Role), nullable=False)
    avatar_initial = Column(String, default="?")

    # patient-only gamification state
    level = Column(Integer, default=1)
    xp = Column(Integer, default=0)
    streak_count = Column(Integer, default=0)
    last_session_date = Column(DateTime, nullable=True)

    # caseload link: a patient points at their physio
    physio_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    physio = relationship("User", remote_side=[id], backref="patients")

    condition = Column(String, nullable=True)   # e.g. "ACL reconstruction"
    created_at = Column(DateTime, default=utcnow)


# ---------- exercise library ----------
class Exercise(Base):
    __tablename__ = "exercises"
    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    target_joint = Column(String)             # "knee", "shoulder", "hip"...
    default_target_rom = Column(Integer)      # degrees
    enemy_type = Column(String)               # "slime" | "bat" | "ogre" ... for the game
    resistance_default = Column(String)       # "light" | "medium" | "heavy"


# ---------- prescriptions (the physio's program) ----------
class Prescription(Base):
    __tablename__ = "prescriptions"
    id = Column(Integer, primary_key=True)
    patient_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    physio_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    exercise_id = Column(Integer, ForeignKey("exercises.id"), nullable=False)
    sets = Column(Integer, default=3)
    reps = Column(Integer, default=12)         # reps per set
    target_rom = Column(Integer)               # overrides exercise default if set
    resistance = Column(String, default="medium")
    frequency = Column(String, default="daily")  # "daily" | "alt_days" | "weekly"
    active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=utcnow)

    exercise = relationship("Exercise")
    patient = relationship("User", foreign_keys=[patient_id])

    @property
    def daily_reps(self):
        return self.sets * self.reps


# ---------- sessions & reps ----------
class Session(Base):
    __tablename__ = "sessions"
    id = Column(Integer, primary_key=True)
    patient_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    started_at = Column(DateTime, default=utcnow)
    ended_at = Column(DateTime, nullable=True)
    status = Column(Enum(SessionStatus), default=SessionStatus.in_progress)
    xp_earned = Column(Integer, default=0)

    reps = relationship("Rep", back_populates="session", cascade="all, delete-orphan")


class Rep(Base):
    __tablename__ = "reps"
    id = Column(Integer, primary_key=True)
    session_id = Column(Integer, ForeignKey("sessions.id"), nullable=False)
    prescription_id = Column(Integer, ForeignKey("prescriptions.id"), nullable=True)
    rep_index = Column(Integer)                # nth rep within the session
    peak_rom = Column(Integer)                 # degrees actually reached
    target_rom = Column(Integer)               # what was required
    quality = Column(Enum(RepQuality))
    duration_ms = Column(Integer, default=0)
    recorded_at = Column(DateTime, default=utcnow)

    session = relationship("Session", back_populates="reps")


# ---------- messaging ----------
class Message(Base):
    __tablename__ = "messages"
    id = Column(Integer, primary_key=True)
    sender_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    recipient_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    body = Column(Text, nullable=False)
    sent_at = Column(DateTime, default=utcnow)
    read = Column(Boolean, default=False)


# ---------- badges ----------
class Badge(Base):
    __tablename__ = "badges"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    code = Column(String, nullable=False)      # "7_day_streak", "first_dungeon"...
    label = Column(String, nullable=False)
    earned_at = Column(DateTime, default=utcnow)


# ---------- raw telemetry (optional, lightweight audit of the band stream) ----------
class SensorReading(Base):
    __tablename__ = "sensor_readings"
    id = Column(Integer, primary_key=True)
    session_id = Column(Integer, ForeignKey("sessions.id"), nullable=False)
    ts = Column(DateTime, default=utcnow)
    band_distance_mm = Column(Float)           # UWB distance between the two bands
    rom_deg = Column(Float)                    # derived range of motion
    accel_x = Column(Float)
    accel_y = Column(Float)
    accel_z = Column(Float)


# ---------- self-reported check-ins (pain / soreness / how it felt) ----------
class CheckIn(Base):
    __tablename__ = "checkins"
    id = Column(Integer, primary_key=True)
    patient_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    session_id = Column(Integer, ForeignKey("sessions.id"), nullable=True)
    pain = Column(Integer, default=0)          # 0-10
    soreness = Column(Integer, default=0)      # 0-10
    feel = Column(String)                      # Strong | Good | OK | Tough | Painful
    note = Column(Text)
    recorded_at = Column(DateTime, default=utcnow)


# ---------- clinical history (one row per patient) ----------
class ClinicalHistory(Base):
    __tablename__ = "clinical_history"
    patient_id = Column(Integer, ForeignKey("users.id"), primary_key=True)
    dob = Column(String)
    occupation = Column(String)
    onset = Column(String)
    mechanism = Column(String)
    surgery = Column(String)
    imaging = Column(String)
    medications = Column(Text)                 # comma-separated
    allergies = Column(String)
    prior_episodes = Column(Text)              # newline-separated
    rom_start = Column(String)
    rom_now = Column(String)
    rom_target = Column(String)
    strength = Column(String)
    physio_outlook = Column(Text)              # summarized clinician note for the patient


class ClinicalTimeline(Base):
    __tablename__ = "clinical_timeline"
    id = Column(Integer, primary_key=True)
    patient_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    label = Column(String)                     # "Wk 8", "2 days ago"...
    note = Column(Text)
    created_at = Column(DateTime, default=utcnow)


# ---------- community feed ----------
class FeedPost(Base):
    __tablename__ = "feed_posts"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    session_id = Column(Integer, ForeignKey("sessions.id"), nullable=True)
    title = Column(String)
    reps = Column(Integer, default=0)
    rom_avg = Column(Integer, default=0)
    xp = Column(Integer, default=0)
    feel = Column(String, nullable=True)
    note = Column(Text)
    kudos = Column(Integer, default=0)
    created_at = Column(DateTime, default=utcnow)

    comments = relationship("FeedComment", back_populates="post",
                            cascade="all, delete-orphan", order_by="FeedComment.created_at")
    user = relationship("User")


class FeedComment(Base):
    __tablename__ = "feed_comments"
    id = Column(Integer, primary_key=True)
    post_id = Column(Integer, ForeignKey("feed_posts.id"), nullable=False)
    author_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    body = Column(Text, nullable=False)
    created_at = Column(DateTime, default=utcnow)

    post = relationship("FeedPost", back_populates="comments")
    author = relationship("User")


class FeedKudos(Base):
    """Tracks who cheered which post so kudos can be toggled."""
    __tablename__ = "feed_kudos"
    id = Column(Integer, primary_key=True)
    post_id = Column(Integer, ForeignKey("feed_posts.id"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
