"""
band_simulator.py
-----------------
Stands in for the real wristbands until the hardware is wired up. Connects to
/ws/band/{session_id} and streams a sinusoidal "pull the resistance band apart"
motion so you can watch reps get detected and the game react — no Arduino needed.

Usage:
    python band_simulator.py --session 1 --reps 12 --target 78

Requires the server running (uvicorn main:app) and the `websockets` package.
"""
import argparse
import asyncio
import json
import math

try:
    import websockets
except ImportError:
    raise SystemExit("pip install websockets  (then run the simulator)")


async def simulate(session_id: int, reps: int, target: int, host: str):
    rest_mm, full_mm = 150.0, 600.0
    # how far we pull each rep: enough to exceed target ROM (target/120 of span) + margin
    peak_frac = min(1.0, target / 120 * 1.08)
    uri = f"ws://{host}/ws/band/{session_id}?target_rom={target}"
    async with websockets.connect(uri) as ws:
        print(f"Simulating {reps} reps at target {target} deg on session {session_id}...")
        for r in range(reps):
            # one rep = pull out (0 -> peak) then return (peak -> 0) over ~2.4s
            steps = 48
            for i in range(steps):
                phase = math.sin(math.pi * i / steps)        # 0..1..0
                frac = phase * peak_frac
                distance = rest_mm + frac * (full_mm - rest_mm)
                await ws.send(json.dumps({
                    "distance_mm": round(distance, 1),
                    "accel": [round(0.2 * math.cos(i), 3), 0.0, 9.81],
                }))
                await asyncio.sleep(0.05)
            # settle at rest so the detector registers the return
            for _ in range(6):
                await ws.send(json.dumps({"distance_mm": rest_mm, "accel": [0, 0, 9.81]}))
                await asyncio.sleep(0.05)
            print(f"  rep {r + 1}/{reps} sent")
        print("Done.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", type=int, default=1)
    ap.add_argument("--reps", type=int, default=12)
    ap.add_argument("--target", type=int, default=78)
    ap.add_argument("--host", default="localhost:8000")
    a = ap.parse_args()
    asyncio.run(simulate(a.session, a.reps, a.target, a.host))
