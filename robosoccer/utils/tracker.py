"""
RoboCup Soccer Simulation - Statistics Tracker
Tracks ball possession, steals, losses, and other metrics
for the Segundo Corte technical report.
"""

import time
import json
import csv
import logging
from dataclasses import dataclass, field, asdict
from typing import List, Optional
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass
class CycleRecord:
    cycle: int
    possessing_team: str    # team name or "" if nobody
    possessing_player: int  # uniform number or 0
    ball_x: float
    ball_y: float
    play_mode: str


@dataclass
class MatchStats:
    team_name: str = ""
    match_id: str = ""
    start_time: float = field(default_factory=time.time)
    end_time: float = 0.0
    total_cycles: int = 0

    # Possession counters
    possession_cycles: int = 0         # cycles our team had ball
    opponent_possession_cycles: int = 0
    contested_cycles: int = 0
    free_cycles: int = 0               # nobody has ball

    # Events
    successful_passes: int = 0
    failed_passes: int = 0
    successful_steals: int = 0
    ball_losses: int = 0

    # Per-player possession
    player_possession: dict = field(default_factory=lambda: {i: 0 for i in range(1, 12)})

    cycle_log: List[CycleRecord] = field(default_factory=list)

    @property
    def possession_pct(self) -> float:
        if self.total_cycles == 0:
            return 0.0
        return self.possession_cycles / self.total_cycles * 100

    @property
    def duration_seconds(self) -> float:
        end = self.end_time if self.end_time > 0 else time.time()
        return end - self.start_time

    def summary(self) -> dict:
        return {
            "team": self.team_name,
            "match_id": self.match_id,
            "total_cycles": self.total_cycles,
            "possession_pct": round(self.possession_pct, 2),
            "possession_cycles": self.possession_cycles,
            "opponent_possession_cycles": self.opponent_possession_cycles,
            "successful_passes": self.successful_passes,
            "failed_passes": self.failed_passes,
            "successful_steals": self.successful_steals,
            "ball_losses": self.ball_losses,
            "duration_seconds": round(self.duration_seconds, 1),
            "top_possessor": max(
                self.player_possession.items(), key=lambda kv: kv[1], default=(0, 0)
            )[0],
        }


class PossessionTracker:
    """
    Tracks possession state per cycle and accumulates match statistics.
    Called by the agent after each 'see' parse.
    """

    KICKABLE_DIST = 1.0  # distance threshold to assign possession

    def __init__(self, team_name: str, unum: int, side: str, log_dir: str = "logs"):
        self.team_name = team_name
        self.unum = unum
        self.side = side
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)

        self.current_match = MatchStats(team_name=team_name)
        self._prev_possessor = ""
        self._prev_possessor_num = 0
        self._match_count = 0

    def new_match(self, match_id: str = ""):
        """Reset stats for a new match."""
        self._match_count += 1
        mid = match_id or f"match_{self._match_count:03d}"
        self.current_match = MatchStats(team_name=self.team_name, match_id=mid)
        logger.info(f"Started tracking match: {mid}")

    def update(self, state) -> str:
        """
        Called after each 'see' parse. Updates stats.
        Returns current possession owner: 'us', 'them', 'none'.
        """
        from agent.parser import WorldState
        s: WorldState = state

        self.current_match.total_cycles += 1

        possessor = ""
        possessor_num = 0
        ball_x, ball_y = 0.0, 0.0

        if s.ball.pos:
            ball_x, ball_y = s.ball.pos.x, s.ball.pos.y

        # Check if WE have the ball
        if s.can_kick:
            possessor = self.team_name
            possessor_num = self.unum
            self.current_match.possession_cycles += 1
            self.current_match.player_possession[self.unum] = (
                self.current_match.player_possession.get(self.unum, 0) + 1
            )
        else:
            # Check if a teammate has the ball
            for tm in s.teammates:
                if tm.distance < self.KICKABLE_DIST:
                    possessor = self.team_name
                    possessor_num = tm.number
                    self.current_match.possession_cycles += 1
                    self.current_match.player_possession[tm.number] = (
                        self.current_match.player_possession.get(tm.number, 0) + 1
                    )
                    break
            else:
                # Check if an opponent has the ball
                for opp in s.opponents:
                    if opp.distance < self.KICKABLE_DIST:
                        possessor = "opponent"
                        possessor_num = opp.number
                        self.current_match.opponent_possession_cycles += 1
                        break
                else:
                    self.current_match.free_cycles += 1

        # Detect steals and losses
        if self._prev_possessor == "opponent" and possessor == self.team_name:
            self.current_match.successful_steals += 1
            logger.debug(f"Cycle {s.time}: STEAL by #{possessor_num}")
        elif self._prev_possessor == self.team_name and possessor == "opponent":
            self.current_match.ball_losses += 1
            logger.debug(f"Cycle {s.time}: LOSS by #{self._prev_possessor_num}")

        self._prev_possessor = possessor
        self._prev_possessor_num = possessor_num

        # Log this cycle (sample every 10 cycles to save memory)
        if s.time % 10 == 0:
            self.current_match.cycle_log.append(CycleRecord(
                cycle=s.time,
                possessing_team=possessor,
                possessing_player=possessor_num,
                ball_x=round(ball_x, 1),
                ball_y=round(ball_y, 1),
                play_mode=s.play_mode,
            ))

        return "us" if possessor == self.team_name else (
            "them" if possessor == "opponent" else "none"
        )

    def record_pass(self, success: bool):
        if success:
            self.current_match.successful_passes += 1
        else:
            self.current_match.failed_passes += 1

    def end_match(self):
        """Finalize and save match statistics."""
        self.current_match.end_time = time.time()
        self._save_json()
        self._save_csv()
        summary = self.current_match.summary()
        logger.info(f"Match ended: {summary}")
        return summary

    def _save_json(self):
        path = self.log_dir / f"{self.current_match.match_id}_stats.json"
        data = self.current_match.summary()
        data["player_possession"] = self.current_match.player_possession
        with open(path, "w") as f:
            json.dump(data, f, indent=2)
        logger.info(f"Stats saved to {path}")

    def _save_csv(self):
        path = self.log_dir / f"{self.current_match.match_id}_cycles.csv"
        if not self.current_match.cycle_log:
            return
        with open(path, "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=asdict(self.current_match.cycle_log[0]).keys())
            writer.writeheader()
            for record in self.current_match.cycle_log:
                writer.writerow(asdict(record))
        logger.info(f"Cycle log saved to {path}")

    def print_live_stats(self, cycle: int):
        """Print a one-line stats summary (every N cycles)."""
        m = self.current_match
        pct = m.possession_pct
        print(
            f"[{cycle:4d}] Poss: {pct:5.1f}% | "
            f"Steals: {m.successful_steals} | "
            f"Losses: {m.ball_losses} | "
            f"Passes: {m.successful_passes}/{m.successful_passes + m.failed_passes}"
        )
