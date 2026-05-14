"""
RoboCup Soccer Simulation - Strategy Engine
Possession-focused cooperative AI for field players.

Architecture (behavior tree style):
  1. Emergency / defensive recover
  2. Ball possession loop
     a. If can kick → decide: pass / dribble / shoot
     b. If ball visible → chase / intercept
     c. Ball not visible → search rotation
  3. Positional support (when teammates have ball)

Design goals:
  - Maximize time-in-possession (project evaluation metric)
  - Prefer safe short passes over risky long passes
  - Use stamina wisely (never empty the tank)
"""

import math
import logging
import random
from typing import Optional, List, Tuple

from agent.parser import WorldState, Vector2D, PlayerInfo, BallInfo
from agent.actions import Actions, angle_diff, relative_angle

logger = logging.getLogger(__name__)


# ── Configuration ─────────────────────────────────────────────────────────────

class StrategyConfig:
    # Physical limits
    KICK_POWER_MAX = 100.0
    DASH_POWER_MAX = 100.0
    DASH_POWER_NORMAL = 80.0
    DASH_POWER_SPRINT = 100.0
    DASH_POWER_CONSERVE = 50.0
    STAMINA_CRITICAL = 1500.0
    STAMINA_LOW = 3000.0

    # Ball interaction
    KICKABLE_DIST = 0.70      # max distance to kick (slightly conservative)
    INTERCEPT_DIST = 1.50     # dist where we consider "chasing"
    BALL_CLOSE_ENOUGH = 3.0   # dist to slow down approach

    # Passing
    PASS_POWER_SHORT = 40.0
    PASS_POWER_LONG = 80.0
    PASS_SAFE_DIST = 12.0     # teammates farther than this get long pass power
    MIN_PASS_DIST = 5.0       # don't pass to very close teammates

    # Dribble
    DRIBBLE_POWER = 50.0
    DRIBBLE_ANGLE = 0.0       # kick direction (forward in body frame → 0°)

    # Positioning
    SUPPORT_DIST = 10.0       # preferred distance when supporting
    GOALKEEPER_X_LIMIT = -40.0  # x behind which only goalkeeper should go

    # Turning
    TURN_THRESHOLD = 10.0     # degrees: if target angle diff < this, don't turn
    NECK_SWEEP_STEP = 40.0    # degrees per cycle for neck sweep


# ── Roles ─────────────────────────────────────────────────────────────────────

class Role:
    GOALKEEPER = "goalkeeper"
    DEFENDER = "defender"
    MIDFIELDER = "midfielder"
    FORWARD = "forward"


# Positional formation for left-side team (x=−52.5 is own goal)
# (unum → (home_x, home_y))
FORMATION_LEFT: dict = {
    1:  (-50,   0),   # goalkeeper
    2:  (-35,  15),   # left back
    3:  (-35, -15),   # right back
    4:  (-25,   0),   # central defender
    5:  (-15,  20),   # left midfielder
    6:  (-15, -20),   # right midfielder
    7:  (-10,   0),   # central midfielder
    8:  (  0,  15),   # left attacking mid
    9:  (  0, -15),   # right attacking mid
    10: ( 15,   0),   # second striker
    11: ( 25,   0),   # striker
}

ROLE_MAP: dict = {
    1: Role.GOALKEEPER,
    2: Role.DEFENDER, 3: Role.DEFENDER, 4: Role.DEFENDER,
    5: Role.MIDFIELDER, 6: Role.MIDFIELDER, 7: Role.MIDFIELDER,
    8: Role.MIDFIELDER, 9: Role.MIDFIELDER,
    10: Role.FORWARD, 11: Role.FORWARD,
}


def get_home_pos(unum: int, side: str) -> Vector2D:
    """Return absolute home position for a player given side."""
    base = FORMATION_LEFT.get(unum, (0, 0))
    if side == "l":
        return Vector2D(base[0], base[1])
    else:
        return Vector2D(-base[0], base[1])


# ── Main Strategy ──────────────────────────────────────────────────────────────

class Strategy:
    """Decision-making engine. Called once per simulation cycle."""

    def __init__(self, unum: int, side: str, config: StrategyConfig = None):
        self.unum = unum
        self.side = side
        self.config = config or StrategyConfig()
        self.role = ROLE_MAP.get(unum, Role.MIDFIELDER)
        self.home_pos = get_home_pos(unum, side)
        self._neck_angle = 0.0
        self._neck_dir = 1       # 1 = right sweep, -1 = left sweep
        self._last_kick_cycle = -999
        self._possession_cycles = 0

    @property
    def is_goalkeeper(self) -> bool:
        return self.role == Role.GOALKEEPER

    # ── Public entry point ────────────────────────────────────────────────────

    def decide(self, state: WorldState, actions: Actions):
        """
        Main decision function. Called every cycle after parsing the 'see' message.
        Implements a priority-based behavior tree.
        """
        actions.reset_cycle()
        cfg = self.config

        play_mode = state.play_mode

        # ── BEFORE KICK-OFF / GOAL SCORED → move to home ─────────────────────
        if play_mode in ("before_kick_off", "goal_l", "goal_r",
                         "kick_off_l", "kick_off_r"):
            self._handle_set_play(state, actions, play_mode)
            self._sweep_neck(actions)
            return

        # ── GOALKEEPER SPECIAL LOGIC ──────────────────────────────────────────
        if self.is_goalkeeper:
            self._goalkeeper_decide(state, actions)
            self._sweep_neck(actions)
            return

        # ── FIELD PLAYER LOGIC ───────────────────────────────────────────────

        # Priority 1: Can we kick? (we have the ball)
        if state.can_kick:
            self._possession_cycles += 1
            self._ball_possession(state, actions)

        # Priority 2: Ball visible but not kickable → approach
        elif state.ball.is_visible:
            self._possession_cycles = 0
            self._approach_ball(state, actions)

        # Priority 3: Ball not visible → search
        else:
            self._possession_cycles = 0
            self._search_ball(state, actions)

        self._sweep_neck(actions)

    # ── Set play handling ─────────────────────────────────────────────────────

    def _handle_set_play(self, state: WorldState, actions: Actions, mode: str):
        """Move to home position during set plays."""
        cfg = self.config
        home = self.home_pos

        dist = state.pos.distance_to(home)
        if dist > 2.0:
            angle_to_home = state.pos.angle_to(home)
            turn_ang = relative_angle(state.body_dir, angle_to_home)
            if abs(turn_ang) > cfg.TURN_THRESHOLD:
                actions.turn(turn_ang)
            else:
                power = min(cfg.DASH_POWER_SPRINT, dist * 10)
                actions.dash(power)
        else:
            # Turn toward ball if visible
            if state.ball.is_visible:
                angle_to_ball = angle_diff(state.ball.direction, 0)
                if abs(angle_to_ball) > cfg.TURN_THRESHOLD:
                    actions.turn(angle_to_ball)
                else:
                    actions.dash(0)  # idle
            else:
                actions.turn(10)

    # ── Goalkeeper ────────────────────────────────────────────────────────────

    def _goalkeeper_decide(self, state: WorldState, actions: Actions):
        cfg = self.config

        if state.can_kick:
            # Clear the ball toward a safe zone
            self._goalkeeper_clear(state, actions)
            return

        # Track ball Y position; stay between posts
        goal_line_x = -52.0 if state.is_left_side else 52.0
        target_x = goal_line_x + (3.5 if state.is_left_side else -3.5)
        target_y = 0.0

        if state.ball.is_visible and state.ball.pos:
            # Align Y with ball, clamped to post range
            target_y = max(-6.0, min(6.0, state.ball.pos.y))

        target = Vector2D(target_x, target_y)
        dist = state.pos.distance_to(target)

        if dist > 1.0:
            angle_to_target = state.pos.angle_to(target)
            turn_ang = relative_angle(state.body_dir, angle_to_target)
            if abs(turn_ang) > cfg.TURN_THRESHOLD:
                actions.turn(turn_ang)
            else:
                power = min(cfg.DASH_POWER_NORMAL, dist * 15)
                actions.dash(power)
        elif state.ball.is_visible:
            # Face ball
            turn_ang = state.ball.direction
            if abs(turn_ang) > cfg.TURN_THRESHOLD:
                actions.turn(turn_ang)
            else:
                actions.dash(5)

    def _goalkeeper_clear(self, state: WorldState, actions: Actions):
        """Kick ball away from own goal with medium power."""
        # Target: kick toward opposite side wing
        target = Vector2D(0, 30 if state.pos.y < 0 else -30)
        angle = state.pos.angle_to(target)
        rel = relative_angle(state.body_dir, angle)
        actions.kick(70.0, rel)

    # ── Ball Possession ───────────────────────────────────────────────────────

    def _ball_possession(self, state: WorldState, actions: Actions):
        """Decide what to do when we have the ball (can kick)."""
        cfg = self.config

        # Find best pass target
        best_pass = self._find_best_pass_target(state)

        # Check if we should shoot
        if self._should_shoot(state):
            self._shoot(state, actions)
            return

        # Pass if a good target is available
        if best_pass is not None:
            self._pass_to(state, actions, best_pass)
            return

        # Otherwise dribble forward
        self._dribble(state, actions)

    def _should_shoot(self, state: WorldState) -> bool:
        """Return True if we're in a good position to shoot."""
        goal = state.opponent_goal_pos()
        dist_to_goal = state.pos.distance_to(goal)

        # Shoot if within 20m of goal and angle is good
        if dist_to_goal > 22.0:
            return False

        # Check if there's a clear lane (no opponent in the way)
        if state.ball.pos:
            angle_to_goal = state.ball.pos.angle_to(goal)
        else:
            angle_to_goal = state.pos.angle_to(goal)

        for opp in state.opponents:
            if opp.pos is None:
                continue
            # Simple check: opponent very close in the direction of the goal
            if opp.distance < dist_to_goal and abs(opp.direction - angle_to_goal) < 15:
                return False

        return True

    def _shoot(self, state: WorldState, actions: Actions):
        """Kick toward goal."""
        goal = state.opponent_goal_pos()
        angle = state.pos.angle_to(goal)
        rel = relative_angle(state.body_dir, angle)

        dist = state.pos.distance_to(goal)
        # Add slight randomness to aim for corners
        offset = random.uniform(-7, 7)
        target = Vector2D(goal.x, goal.y + offset)
        angle = state.pos.angle_to(target)
        rel = relative_angle(state.body_dir, angle)

        power = min(self.config.KICK_POWER_MAX, 40 + dist * 1.5)
        logger.info(f"[{self.unum}] SHOOT power={power:.0f} rel_angle={rel:.0f}")
        actions.kick(power, rel)

    def _find_best_pass_target(self, state: WorldState) -> Optional[PlayerInfo]:
        """
        Find the best teammate to pass to.
        Scoring: distance from our pos, distance from opponents, advancement.
        """
        cfg = self.config
        goal = state.opponent_goal_pos()
        best_score = -999.0
        best_target = None

        for tm in state.teammates:
            if tm.number == self.unum:
                continue
            if tm.pos is None:
                continue
            if tm.distance < cfg.MIN_PASS_DIST:
                continue

            # Score based on:
            # 1. How much further toward goal than us
            my_dist_to_goal = state.pos.distance_to(goal)
            tm_dist_to_goal = tm.pos.distance_to(goal)
            advancement = my_dist_to_goal - tm_dist_to_goal  # positive = better

            # 2. Space around teammate (no opponent within 4m)
            space = min(
                (opp.distance for opp in state.opponents
                 if opp.pos and opp.pos.distance_to(tm.pos) < 6),
                default=10.0
            )
            if space < 2.5:
                continue  # teammate is marked

            # 3. Prefer moderate distances
            dist_penalty = max(0, tm.distance - 20) * 2

            score = advancement * 1.5 + space * 0.8 - dist_penalty
            if score > best_score:
                best_score = score
                best_target = tm

        return best_target

    def _pass_to(self, state: WorldState, actions: Actions, target: PlayerInfo):
        """Execute a pass to the given teammate."""
        cfg = self.config
        dist = target.distance
        power = cfg.PASS_POWER_SHORT if dist < cfg.PASS_SAFE_DIST else cfg.PASS_POWER_LONG

        # Lead the pass slightly if teammate is moving
        angle = target.direction  # relative angle to target
        logger.info(f"[{self.unum}] PASS to #{target.number} dist={dist:.1f} power={power:.0f}")
        actions.kick(power, angle)

    def _dribble(self, state: WorldState, actions: Actions):
        """
        Dribble forward, avoiding opponents.
        Kicks ball slightly forward in the direction of the opponent goal.
        """
        cfg = self.config
        goal = state.opponent_goal_pos()
        angle_to_goal = state.pos.angle_to(goal)
        rel = relative_angle(state.body_dir, angle_to_goal)

        # Adjust direction to avoid nearest opponent
        if state.opponents:
            nearest_opp = min(state.opponents, key=lambda o: o.distance)
            if nearest_opp.distance < 4.0:
                # Evade by turning away from opponent
                evade = 30 if nearest_opp.direction < 0 else -30
                rel += evade

        rel = max(-60, min(60, rel))  # don't kick too sideways
        logger.debug(f"[{self.unum}] DRIBBLE rel_angle={rel:.0f}")
        actions.kick(cfg.DRIBBLE_POWER, rel)

    # ── Ball approach ─────────────────────────────────────────────────────────

    def _approach_ball(self, state: WorldState, actions: Actions):
        """Move toward the ball. Turn to face it first if needed."""
        cfg = self.config
        ball = state.ball

        # Turn to face ball
        if abs(ball.direction) > cfg.TURN_THRESHOLD:
            # Reduce turn moment for fine-grained control at close range
            moment = ball.direction * (1.0 if ball.distance > 3 else 0.6)
            actions.turn(moment)
            return

        # Dash toward ball
        dist = ball.distance
        if dist > cfg.BALL_CLOSE_ENOUGH:
            # Sprint
            power = self._stamina_adjusted_power(state, cfg.DASH_POWER_SPRINT)
        else:
            # Careful approach
            power = self._stamina_adjusted_power(state, max(20, dist * 20))

        actions.dash(power)

    # ── Ball search ───────────────────────────────────────────────────────────

    def _search_ball(self, state: WorldState, actions: Actions):
        """
        Ball not visible: turn to find it, or move toward last known ball area.
        """
        cfg = self.config
        # Rotate body to scan
        actions.turn(45)

    # ── Neck sweep ────────────────────────────────────────────────────────────

    def _sweep_neck(self, actions: Actions):
        """Sweep neck to improve field awareness."""
        actions.turn_neck(self._neck_dir * self.config.NECK_SWEEP_STEP)
        self._neck_angle += self._neck_dir * self.config.NECK_SWEEP_STEP
        if abs(self._neck_angle) >= 90:
            self._neck_dir *= -1

    # ── Utilities ─────────────────────────────────────────────────────────────

    def _stamina_adjusted_power(self, state: WorldState, desired: float) -> float:
        """Reduce power when stamina is low."""
        cfg = self.config
        stamina = state.body.stamina
        if stamina < cfg.STAMINA_CRITICAL:
            return desired * 0.4
        if stamina < cfg.STAMINA_LOW:
            return desired * 0.7
        return desired
