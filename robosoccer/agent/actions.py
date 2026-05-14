"""
RoboCup Soccer Simulation - Action Commands
All commands an agent can send to the rcssserver per cycle.
Only ONE action command per cycle (kick, dash, turn, catch, move, tackle).
neck commands can accompany any action.
"""

import math
import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from agent.connection import AgentConnection

logger = logging.getLogger(__name__)


class Actions:
    """Builds and sends rcssserver command strings."""

    def __init__(self, conn: "AgentConnection"):
        self._conn = conn
        self._action_sent = False  # guard: only 1 action per cycle

    def reset_cycle(self):
        """Call at the start of each decision cycle."""
        self._action_sent = False

    # ── Registration ──────────────────────────────────────────────────────────

    def init(self, team_name: str, unum: int, goalie: bool = False) -> bool:
        """Send init message to join the server."""
        goalie_str = " goalie" if goalie else ""
        return self._send(f"(init {team_name} (version 15){goalie_str})")

    # ── Movement ──────────────────────────────────────────────────────────────

    def dash(self, power: float, direction: float = 0.0) -> bool:
        """
        Accelerate body.
        power: [-100, 100] (negative = backward)
        direction: [-180, 180] relative to body (omni-directional if supported)
        """
        power = max(-100.0, min(100.0, power))
        direction = self._normalize_angle(direction)
        return self._action(f"(dash {power:.1f} {direction:.1f})")

    def turn(self, moment: float) -> bool:
        """
        Rotate body.
        moment: [-180, 180] degrees
        """
        moment = max(-180.0, min(180.0, moment))
        return self._action(f"(turn {moment:.1f})")

    def turn_neck(self, angle: float) -> bool:
        """
        Rotate neck relative to body. Can be sent alongside any action.
        angle: [-90, 90] degrees (relative change)
        """
        angle = max(-90.0, min(90.0, angle))
        return self._send(f"(turn_neck {angle:.1f})")

    def move(self, x: float, y: float) -> bool:
        """
        Teleport (only valid in before_kick_off or after goal).
        """
        return self._action(f"(move {x:.2f} {y:.2f})")

    # ── Ball interaction ───────────────────────────────────────────────────────

    def kick(self, power: float, direction: float) -> bool:
        """
        Kick the ball.
        power: [0, 100]
        direction: [-180, 180] relative to body direction
        """
        power = max(0.0, min(100.0, power))
        direction = self._normalize_angle(direction)
        return self._action(f"(kick {power:.1f} {direction:.1f})")

    def tackle(self, direction: float, foul: bool = False) -> bool:
        """
        Attempt a tackle.
        direction: [-180, 180] relative to body
        foul: if True, allows foul tackling (higher success chance but risk)
        """
        direction = self._normalize_angle(direction)
        foul_str = " true" if foul else " false"
        return self._action(f"(tackle {direction:.1f}{foul_str})")

    def catch(self, direction: float) -> bool:
        """
        Goalie catch.
        direction: [-180, 180] relative to body
        """
        direction = self._normalize_angle(direction)
        return self._action(f"(catch {direction:.1f})")

    # ── Vision ─────────────────────────────────────────────────────────────────

    def change_view(self, width: str = "normal", quality: str = "high") -> bool:
        """
        width: 'wide' | 'normal' | 'narrow'
        quality: 'high' | 'low'
        """
        return self._send(f"(change_view {width} {quality})")

    # ── Communication ──────────────────────────────────────────────────────────

    def say(self, message: str) -> bool:
        """Broadcast a message (max 10 chars)."""
        message = message[:10]
        return self._send(f"(say {message})")

    # ── Internals ──────────────────────────────────────────────────────────────

    def _action(self, cmd: str) -> bool:
        if self._action_sent:
            logger.warning(f"Second action in same cycle ignored: {cmd}")
            return False
        result = self._send(cmd)
        if result:
            self._action_sent = True
        return result

    def _send(self, cmd: str) -> bool:
        logger.debug(f"CMD: {cmd}")
        return self._conn.send(cmd)

    @staticmethod
    def _normalize_angle(angle: float) -> float:
        while angle > 180:
            angle -= 360
        while angle < -180:
            angle += 360
        return angle


# ── Utility math helpers used by strategy ─────────────────────────────────────

def angle_diff(a: float, b: float) -> float:
    """Signed difference a - b, normalized to [-180, 180]."""
    d = a - b
    while d > 180:
        d -= 360
    while d < -180:
        d += 360
    return d


def relative_angle(body_dir: float, target_angle: float) -> float:
    """Convert absolute world angle to relative (body-frame) angle."""
    return angle_diff(target_angle, body_dir)
