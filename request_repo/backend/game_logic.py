"""
game_logic.py
-------------
All the rules that turn raw sensor data into game + clinical meaning.
Kept separate from the web layer so it can be unit-tested on its own and
reused by both the REST routes and the live WebSocket hub.
"""
import datetime as dt
from dataclasses import dataclass, field
from typing import Optional

# ---- tuning constants (mirror the HTML prototype's feel) ----
ROM_MAX_DEG = 120          # full stretch maps to 120 degrees
REST_THRESHOLD = 0.12      # below this normalized stretch = "returned to rest"
PERFECT_MARGIN = 1.04      # peak must exceed target by 4% to score PERFECT
XP_PERFECT = 15
XP_GOOD = 10
LEVEL_XP = 500             # xp needed per level (level 14 = 340/500 in the prototype)


# ============================================================
# REP DETECTION
# ============================================================
@dataclass
class RepDetector:
    """
    Stateful detector fed one telemetry frame at a time. Mirrors the prototype:
    a rep is only counted once the patient pulls into the target zone AND then
    returns to rest, so half-reps don't score. This is what enforces full ROM.
    """
    target_rom: int
    reached_top: bool = False
    rep_peak: float = 0.0        # normalized 0..1
    _last_quality: Optional[str] = None

    @property
    def _tz(self) -> float:
        return self.target_rom / ROM_MAX_DEG

    def feed(self, rom_deg: float) -> Optional[dict]:
        """
        Returns a rep dict {quality, peak_rom} the instant a clean rep completes,
        otherwise None.
        """
        stretch = max(0.0, min(1.0, rom_deg / ROM_MAX_DEG))
        if stretch >= self._tz:
            self.reached_top = True
            self.rep_peak = max(self.rep_peak, stretch)
        if self.reached_top and stretch < REST_THRESHOLD:
            quality = "perfect" if self.rep_peak >= self._tz * PERFECT_MARGIN else "good"
            peak_deg = round(self.rep_peak * ROM_MAX_DEG)
            self.reached_top = False
            self.rep_peak = 0.0
            return {"quality": quality, "peak_rom": peak_deg}
        return None


def classify_rep(peak_rom: int, target_rom: int) -> str:
    """One-shot classification (used by the REST fallback for recording reps)."""
    if peak_rom < target_rom:
        return "incomplete"
    if peak_rom >= target_rom * PERFECT_MARGIN:
        return "perfect"
    return "good"


# ============================================================
# XP / LEVELS
# ============================================================
def xp_for_rep(quality: str) -> int:
    return {"perfect": XP_PERFECT, "good": XP_GOOD}.get(quality, 0)


def apply_xp(level: int, xp: int, gained: int) -> dict:
    """Adds xp, rolling over into levels. Returns new state + level-ups."""
    xp += gained
    levels_gained = 0
    while xp >= LEVEL_XP:
        xp -= LEVEL_XP
        level += 1
        levels_gained += 1
    return {"level": level, "xp": xp, "xp_max": LEVEL_XP, "levels_gained": levels_gained}


# ============================================================
# STREAKS
# ============================================================
def update_streak(last_session_date: Optional[dt.datetime], streak: int,
                  today: Optional[dt.date] = None) -> int:
    """
    Consecutive-day streak. Same day = unchanged, next day = +1, gap = reset to 1.
    """
    today = today or dt.date.today()
    if last_session_date is None:
        return 1
    last = last_session_date.date() if isinstance(last_session_date, dt.datetime) else last_session_date
    delta = (today - last).days
    if delta == 0:
        return max(streak, 1)
    if delta == 1:
        return streak + 1
    return 1


# ============================================================
# ADHERENCE (the % the physio dashboard shows)
# ============================================================
def adherence_series(prescribed_per_day: int, completed_by_day: dict, days: int = 7,
                     today: Optional[dt.date] = None) -> dict:
    """
    completed_by_day: {date: completed_reps}. Returns a per-day series capped at
    100% plus the window average. Days with no prescription target return 0.
    """
    today = today or dt.date.today()
    series = []
    for i in range(days - 1, -1, -1):
        day = today - dt.timedelta(days=i)
        done = completed_by_day.get(day, 0)
        pct = 0 if prescribed_per_day <= 0 else min(100, round(done / prescribed_per_day * 100))
        series.append({"date": day.isoformat(), "adherence": pct, "reps": done})
    avg = round(sum(p["adherence"] for p in series) / len(series)) if series else 0
    return {"series": series, "average": avg}


# ============================================================
# CLINICAL ALERTS
# ============================================================
@dataclass
class Alert:
    level: str   # "info" | "warning" | "critical"
    code: str
    message: str


def build_alerts(days_since_last: Optional[int], adherence_avg: int,
                 rom_change_pct: Optional[float] = None,
                 worst_exercise: Optional[str] = None) -> list:
    alerts = []
    if days_since_last is None:
        alerts.append(Alert("info", "no_sessions", "No sessions logged yet"))
    elif days_since_last >= 3:
        alerts.append(Alert("critical", "inactive",
                            f"No session in {days_since_last} days"))
    elif days_since_last == 2:
        alerts.append(Alert("warning", "slipping", "No session yesterday"))

    if adherence_avg < 50:
        alerts.append(Alert("critical", "low_adherence",
                            f"Adherence at {adherence_avg}% this week"))
    elif adherence_avg < 75:
        alerts.append(Alert("warning", "moderate_adherence",
                            f"Adherence at {adherence_avg}% — below target"))

    if rom_change_pct is not None and rom_change_pct <= -10:
        ex = f" on {worst_exercise}" if worst_exercise else ""
        alerts.append(Alert("warning", "rom_regression",
                            f"ROM down {abs(round(rom_change_pct))}%{ex} vs last week"))

    if not alerts:
        alerts.append(Alert("info", "on_track", "On track — no action needed"))
    return alerts


# ============================================================
# AI-STYLE PERFORMANCE INSIGHTS (computed from real metrics)
# ============================================================
def build_insights(rom_change_deg, rep_quality_pct, streak, latest_pain, worst_exercise=None):
    """
    Produces a short coach-style summary + a few headline insight tiles from the
    patient's own numbers. Deterministic and data-driven — not medical advice.
    """
    parts = []
    if rom_change_deg is not None and rom_change_deg > 0:
        parts.append(f"Range of motion improved +{round(rom_change_deg)}° this week")
    elif rom_change_deg is not None and rom_change_deg < 0:
        parts.append(f"Range of motion dipped {round(rom_change_deg)}° this week")
    if rep_quality_pct is not None:
        parts.append(f"rep quality is holding around {round(rep_quality_pct)}%")
    if streak:
        parts.append(f"you're on a {streak}-day streak")
    summary = "You're trending up. " + ", ".join(parts) + "." if parts else "Keep logging sessions to unlock insights."
    if latest_pain is not None and latest_pain >= 4:
        ex = f" on {worst_exercise}" if worst_exercise else ""
        summary += f" One thing to watch: you reported pain {latest_pain}/10{ex} — ease the resistance there if it lingers."

    tiles = []
    if rom_change_deg is not None:
        tiles.append({"label": "ROM trend",
                      "value": ("▲ +" if rom_change_deg >= 0 else "▼ ") + f"{round(rom_change_deg)}°",
                      "tone": "teal" if rom_change_deg >= 0 else "amber"})
    if streak:
        tiles.append({"label": "Consistency", "value": f"{streak}-day streak", "tone": "violet"})
    if latest_pain is not None and latest_pain >= 4 and worst_exercise:
        tiles.append({"label": "Watch", "value": worst_exercise, "tone": "amber"})
    return {"summary": summary, "tiles": tiles}
