"""
obs_hub.py
----------
The live relay between the wristbands and the game ("obs" = observations, i.e.
the sensor stream). One hub per active session:

    wristbands / simulator  --ws-->  /ws/band/{session_id}
                                          |
                                   RepDetector + ROM derivation
                                          |
    game / frontend canvas  <--ws--  /ws/game/{session_id}

The band side pushes raw frames; the hub derives ROM, detects clean reps, and
broadcasts an enriched frame to every game client subscribed to that session.
"""
import asyncio
from collections import defaultdict
from typing import Dict, List
from fastapi import WebSocket

from game_logic import RepDetector, ROM_MAX_DEG, xp_for_rep


def distance_to_rom(distance_mm: float, rest_mm: float = 150.0, full_mm: float = 600.0) -> float:
    """
    Map UWB distance between the two bands onto a 0..120 degree ROM scale.
    rest_mm = bands together (no stretch); full_mm = full extension.
    Real hardware would calibrate these per patient; defaults are reasonable.
    """
    span = max(1.0, full_mm - rest_mm)
    frac = (distance_mm - rest_mm) / span
    frac = max(0.0, min(1.0, frac))
    return round(frac * ROM_MAX_DEG, 1)


class SessionHub:
    """Tracks the game subscribers + rep detector for a single session."""
    def __init__(self, target_rom: int):
        self.game_clients: List[WebSocket] = []
        self.detector = RepDetector(target_rom=target_rom)
        self.rep_count = 0
        self.lock = asyncio.Lock()

    def set_target(self, target_rom: int):
        # switching to the next exercise/encounter resets the detector
        self.detector = RepDetector(target_rom=target_rom)

    async def add_game_client(self, ws: WebSocket):
        async with self.lock:
            self.game_clients.append(ws)

    async def remove_game_client(self, ws: WebSocket):
        async with self.lock:
            if ws in self.game_clients:
                self.game_clients.remove(ws)

    async def broadcast(self, payload: dict):
        dead = []
        for ws in list(self.game_clients):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            await self.remove_game_client(ws)


class HubRegistry:
    """All active session hubs, keyed by session_id."""
    def __init__(self):
        self._hubs: Dict[int, SessionHub] = {}

    def get_or_create(self, session_id: int, target_rom: int) -> SessionHub:
        if session_id not in self._hubs:
            self._hubs[session_id] = SessionHub(target_rom)
        return self._hubs[session_id]

    def get(self, session_id: int) -> SessionHub | None:
        return self._hubs.get(session_id)

    def drop(self, session_id: int):
        self._hubs.pop(session_id, None)


registry = HubRegistry()
