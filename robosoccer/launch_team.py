"""
RoboCup Soccer Simulation - Team Launcher
Spawns all 11 players (or a subset) as separate processes.

Usage:
    python launch_team.py --team VortexFC --host localhost
    python launch_team.py --team VortexFC --players 1,7,11  # subset
"""

import argparse
import subprocess
import time
import sys
import signal
import os
from typing import List


# Delay between spawning each player (seconds)
# The server needs a moment to register each connection
SPAWN_DELAY = 0.3


def launch_player(
    team: str,
    unum: int,
    host: str,
    port: int,
    match: str,
) -> subprocess.Popen:
    """Spawn a single agent process."""
    cmd = [
        sys.executable, "agent.py",
        "--team",  team,
        "--unum",  str(unum),
        "--host",  host,
        "--port",  str(port),
        "--match", match,
    ]
    if unum == 1:
        cmd.append("--goalie")

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    return proc


def launch_team(
    team: str,
    host: str,
    port: int,
    players: List[int],
    match: str,
) -> List[subprocess.Popen]:
    procs = []
    for unum in players:
        print(f"[Launcher] Starting player #{unum} ({team})")
        p = launch_player(team, unum, host, port, match)
        procs.append(p)
        time.sleep(SPAWN_DELAY)
    return procs


def monitor(procs: List[subprocess.Popen]):
    """Stream output from all player processes and wait for them."""
    import threading

    def stream(proc, unum):
        for line in proc.stdout:
            print(f"[#{unum:2d}] {line}", end="")

    threads = []
    for i, proc in enumerate(procs):
        t = threading.Thread(
            target=stream,
            args=(proc, i + 1),
            daemon=True,
        )
        t.start()
        threads.append(t)

    try:
        for proc in procs:
            proc.wait()
    except KeyboardInterrupt:
        print("\n[Launcher] Stopping all players...")
        for proc in procs:
            proc.terminate()
        for proc in procs:
            proc.wait()
    print("[Launcher] All players stopped.")


def parse_args():
    p = argparse.ArgumentParser(description="RoboCup Team Launcher")
    p.add_argument("--team",    default="VortexFC",   help="Team name")
    p.add_argument("--host",    default="localhost",   help="Server hostname")
    p.add_argument("--port",    type=int, default=6000, help="Server port")
    p.add_argument(
        "--players",
        default="1,2,3,4,5,6,7,8,9,10,11",
        help="Comma-separated list of uniform numbers to spawn",
    )
    p.add_argument("--match",   default="match_001",  help="Match ID for logging")
    return p.parse_args()


if __name__ == "__main__":
    args = parse_args()
    players = [int(x) for x in args.players.split(",")]

    print(f"[Launcher] Team: {args.team} | Players: {players} | Server: {args.host}:{args.port}")
    procs = launch_team(args.team, args.host, args.port, players, args.match)
    monitor(procs)
