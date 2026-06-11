"""
schemas.py
----------
Pydantic models for request bodies and API responses. Kept light — the dashboard
aggregation endpoints return plain dicts assembled in main.py, so these focus on
the write paths and the core read shapes.
"""
from pydantic import BaseModel
from typing import Optional, List
import datetime as dt


# ---- auth ----
class LoginIn(BaseModel):
    email: str
    password: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: int
    role: str
    name: str


# ---- prescriptions ----
class PrescriptionIn(BaseModel):
    patient_id: int
    exercise_id: int
    sets: int = 3
    reps: int = 12
    target_rom: Optional[int] = None
    resistance: str = "medium"
    frequency: str = "daily"


class PrescriptionPatch(BaseModel):
    sets: Optional[int] = None
    reps: Optional[int] = None
    target_rom: Optional[int] = None
    resistance: Optional[str] = None
    active: Optional[bool] = None


class PrescriptionOut(BaseModel):
    id: int
    exercise_id: int
    exercise_name: str
    enemy_type: str
    sets: int
    reps: int
    target_rom: int
    resistance: str
    frequency: str
    active: bool

    class Config:
        from_attributes = True


# ---- sessions & reps ----
class SessionOut(BaseModel):
    id: int
    patient_id: int
    status: str
    started_at: dt.datetime
    ended_at: Optional[dt.datetime] = None
    xp_earned: int


class RepIn(BaseModel):
    prescription_id: Optional[int] = None
    peak_rom: int
    target_rom: int
    duration_ms: int = 0


class RepOut(BaseModel):
    id: int
    rep_index: int
    peak_rom: int
    target_rom: int
    quality: str


# ---- messaging ----
class MessageIn(BaseModel):
    recipient_id: int
    body: str


class MessageOut(BaseModel):
    id: int
    sender_id: int
    recipient_id: int
    body: str
    sent_at: dt.datetime
    read: bool


# ---- check-ins ----
class CheckInIn(BaseModel):
    pain: int
    soreness: int
    feel: Optional[str] = None
    note: Optional[str] = None
    session_id: Optional[int] = None


class CheckInOut(BaseModel):
    id: int
    pain: int
    soreness: int
    feel: Optional[str]
    note: Optional[str]
    recorded_at: dt.datetime

    class Config:
        from_attributes = True


# ---- feed ----
class FeedPostIn(BaseModel):
    title: str
    reps: int = 0
    rom_avg: int = 0
    xp: int = 0
    feel: Optional[str] = None
    note: Optional[str] = None
    session_id: Optional[int] = None


class FeedCommentIn(BaseModel):
    body: str
