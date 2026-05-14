"""
RoboCup Soccer Simulation - World State Parser
Parses raw server messages (see, hear, sense_body, init, etc.) into
structured Python objects the strategy can consume.
"""

import re
import math
import logging
from dataclasses import dataclass, field
from typing import Optional, List, Dict, Tuple

logger = logging.getLogger(__name__)


# ── Data classes ──────────────────────────────────────────────────────────────

@dataclass
class Vector2D:
    x: float = 0.0
    y: float = 0.0

    def distance_to(self, other: "Vector2D") -> float:
        return math.hypot(self.x - other.x, self.y - other.y)

    def angle_to(self, other: "Vector2D") -> float:
        return math.degrees(math.atan2(other.y - self.y, other.x - self.x))

    def __add__(self, other):
        return Vector2D(self.x + other.x, self.y + other.y)

    def __sub__(self, other):
        return Vector2D(self.x - other.x, self.y - other.y)

    def magnitude(self) -> float:
        return math.hypot(self.x, self.y)

    def normalized(self) -> "Vector2D":
        mag = self.magnitude()
        if mag == 0:
            return Vector2D(0, 0)
        return Vector2D(self.x / mag, self.y / mag)


@dataclass
class BallInfo:
    distance: float = 0.0
    direction: float = 0.0          # relative angle (degrees)
    dist_change: float = 0.0
    dir_change: float = 0.0
    pos: Optional[Vector2D] = None  # absolute (estimated)
    vel: Optional[Vector2D] = None  # absolute velocity (estimated)
    is_visible: bool = False


@dataclass
class PlayerInfo:
    team: str = ""
    number: int = 0
    distance: float = 0.0
    direction: float = 0.0
    pos: Optional[Vector2D] = None
    is_goalie: bool = False
    has_ball: bool = False


@dataclass
class FlagInfo:
    name: str = ""
    distance: float = 0.0
    direction: float = 0.0


@dataclass
class BodySense:
    view_quality: str = "high"
    view_width: str = "normal"
    stamina: float = 8000.0
    effort: float = 1.0
    speed: float = 0.0
    speed_dir: float = 0.0
    neck_angle: float = 0.0
    kick_count: int = 0
    dash_count: int = 0
    turn_count: int = 0
    catch_count: int = 0
    move_count: int = 0
    turn_neck_count: int = 0


@dataclass
class WorldState:
    """Complete snapshot of the world at a given simulation cycle."""
    time: int = 0
    side: str = "l"          # 'l' or 'r'
    unum: int = 0            # uniform number
    play_mode: str = "before_kick_off"

    # Self position (estimated from flags)
    pos: Vector2D = field(default_factory=Vector2D)
    body_dir: float = 0.0   # absolute body direction (degrees)
    neck_dir: float = 0.0   # absolute neck direction (degrees)

    ball: BallInfo = field(default_factory=BallInfo)
    teammates: List[PlayerInfo] = field(default_factory=list)
    opponents: List[PlayerInfo] = field(default_factory=list)
    flags: List[FlagInfo] = field(default_factory=list)
    body: BodySense = field(default_factory=BodySense)

    # Derived helpers
    @property
    def has_ball(self) -> bool:
        """True when ball is very close and visible."""
        return self.ball.is_visible and self.ball.distance < 0.7

    @property
    def can_kick(self) -> bool:
        return self.ball.is_visible and self.ball.distance < 1.0

    @property
    def is_left_side(self) -> bool:
        return self.side == "l"

    def opponent_goal_pos(self) -> Vector2D:
        return Vector2D(52.5, 0) if self.is_left_side else Vector2D(-52.5, 0)

    def own_goal_pos(self) -> Vector2D:
        return Vector2D(-52.5, 0) if self.is_left_side else Vector2D(52.5, 0)


# ── Flag position map (standard RoboCup flags) ────────────────────────────────

FLAG_POSITIONS: Dict[str, Tuple[float, float]] = {
    # Corner flags
    "fc": (0, 0), "fl": (-52.5, 0), "fr": (52.5, 0),
    "flt": (-52.5, 34), "flb": (-52.5, -34),
    "frt": (52.5, 34),  "frb": (52.5, -34),
    # Goal posts
    "glt": (-52.5, 7.01), "glb": (-52.5, -7.01),
    "grt": (52.5, 7.01),  "grb": (52.5, -7.01),
    # Penalty flags
    "plt": (-36, 20), "plb": (-36, -20),
    "prt": (36, 20),  "prb": (36, -20),
    "plc": (-36, 0),  "prc": (36, 0),
    # Side flags (top)
    "t0": (0, 39),    "tl10": (-10, 39), "tl20": (-20, 39),
    "tl30": (-30, 39),"tl40": (-40, 39), "tl50": (-50, 39),
    "tr10": (10, 39), "tr20": (20, 39),  "tr30": (30, 39),
    "tr40": (40, 39), "tr50": (50, 39),
    # Side flags (bottom)
    "b0": (0, -39),   "bl10": (-10, -39),"bl20": (-20, -39),
    "bl30": (-30, -39),"bl40": (-40, -39),"bl50": (-50, -39),
    "br10": (10, -39),"br20": (20, -39), "br30": (30, -39),
    "br40": (40, -39),"br50": (50, -39),
}


# ── Parser ─────────────────────────────────────────────────────────────────────

class MessageParser:
    """Parses raw rcssserver messages and updates a WorldState."""

    # Tokenizer: splits S-expressions into a flat token list
    _TOKEN_RE = re.compile(r'[\(\)]|[^\s\(\)]+')

    def __init__(self):
        self._state = WorldState()
        self._known_flags: List[Tuple[str, float, float, float]] = []  # name, dist, dir, x, y

    @property
    def state(self) -> WorldState:
        return self._state

    def parse(self, message: str) -> Optional[str]:
        """
        Parse a server message. Returns the message type string
        ('see', 'hear', 'sense_body', 'init', 'server_param', etc.)
        or None if unrecognized.
        """
        message = message.strip()
        if not message:
            return None

        if message.startswith("(init"):
            return self._parse_init(message)
        elif message.startswith("(see"):
            return self._parse_see(message)
        elif message.startswith("(hear"):
            return self._parse_hear(message)
        elif message.startswith("(sense_body"):
            return self._parse_sense_body(message)
        elif message.startswith("(error"):
            logger.warning(f"Server error: {message}")
            return "error"
        elif message.startswith("(warning"):
            logger.warning(f"Server warning: {message}")
            return "warning"
        elif message.startswith("(ok"):
            return "ok"
        else:
            logger.debug(f"Unhandled message: {message[:60]}")
            return None

    # ── Init ──────────────────────────────────────────────────────────────────

    def _parse_init(self, msg: str) -> str:
        # (init l 5 before_kick_off)  or  (init r 3 play_on)
        m = re.search(r'\(init\s+([lr])\s+(\d+)\s+(\S+)\)', msg)
        if m:
            self._state.side = m.group(1)
            self._state.unum = int(m.group(2))
            self._state.play_mode = m.group(3)
            logger.info(f"Init: side={self._state.side} unum={self._state.unum} mode={self._state.play_mode}")
        return "init"

    # ── See ───────────────────────────────────────────────────────────────────

    def _parse_see(self, msg: str) -> str:
        # (see <time> <objects...>)
        time_m = re.search(r'\(see\s+(\d+)', msg)
        if time_m:
            self._state.time = int(time_m.group(1))

        self._state.ball = BallInfo()
        self._state.teammates = []
        self._state.opponents = []
        self._state.flags = []
        self._known_flags = []

        # Extract all top-level objects: ((...) ...)
        objects = re.findall(r'\((\([^()]*\)|[^()]*)+\)', msg)

        for obj_str in objects:
            obj_str = obj_str.strip()
            tokens = self._TOKEN_RE.findall(obj_str)
            if len(tokens) < 4:
                continue
            # tokens[0]=='(' tokens[-1]==')' ; name parts inside first ()
            # Find name (between first '(' and first ')')
            try:
                self._parse_see_object(tokens)
            except Exception as e:
                logger.debug(f"Object parse error: {e} | {obj_str[:60]}")

        # Estimate absolute position from flags
        self._estimate_position()
        # Estimate ball absolute pos
        self._estimate_ball_pos()
        return "see"

    def _parse_see_object(self, tokens: list):
        """Parse one visual object token list."""
        # Flatten the name part (first nested parens)
        i = 0
        # skip outer '('
        if tokens[0] == '(':
            i = 1

        # collect object name tokens until we hit a ')' or a number
        name_parts = []
        while i < len(tokens):
            t = tokens[i]
            if t in ('(', ')'):
                i += 1
                continue
            try:
                float(t)
                break
            except ValueError:
                name_parts.append(t)
                i += 1

        name = "_".join(name_parts)

        # Remaining numeric tokens
        nums = []
        while i < len(tokens):
            t = tokens[i]
            if t in ('(', ')'):
                i += 1
                continue
            try:
                nums.append(float(t))
            except ValueError:
                pass
            i += 1

        if not nums:
            return

        dist = nums[0] if len(nums) > 0 else 0.0
        direction = nums[1] if len(nums) > 1 else 0.0
        dist_change = nums[2] if len(nums) > 2 else 0.0
        dir_change = nums[3] if len(nums) > 3 else 0.0

        if name == "ball" or name == "b":
            self._state.ball = BallInfo(
                distance=dist,
                direction=direction,
                dist_change=dist_change,
                dir_change=dir_change,
                is_visible=True,
            )
        elif name.startswith("p"):
            # player: p_l_1, p_r_3, p_goalie etc.
            parts = name.split("_")
            team = parts[1] if len(parts) > 1 else ""
            num = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
            is_goalie = "goalie" in name
            pi = PlayerInfo(
                team=team,
                number=num,
                distance=dist,
                direction=direction,
                is_goalie=is_goalie,
            )
            if team == self._state.side:
                self._state.teammates.append(pi)
            else:
                self._state.opponents.append(pi)
        elif name.startswith("f") or name.startswith("g"):
            # Flag or goal post
            flag_key = name.replace("_", "")
            if flag_key in FLAG_POSITIONS:
                fx, fy = FLAG_POSITIONS[flag_key]
                self._known_flags.append((flag_key, dist, direction, fx, fy))
            self._state.flags.append(FlagInfo(name=name, distance=dist, direction=direction))

    def _estimate_position(self):
        """
        Estimate self absolute position from 2 closest visible flags using
        triangulation. Sets state.pos and state.body_dir.
        """
        if len(self._known_flags) < 2:
            return

        # Sort by distance (use closest flags for better accuracy)
        flags = sorted(self._known_flags, key=lambda f: f[1])[:4]

        # Use the two closest flags
        f1 = flags[0]
        f2 = flags[1]

        # f: (name, dist, dir, fx, fy)
        # Estimate body direction from each flag:
        # global_angle_to_flag = angle_from_my_pos_to_flag_in_world
        # body_dir = global_angle_to_flag - relative_dir_to_flag

        # Position estimate using least-squares approach with multiple flags
        # For simplicity, use circle intersection of 2 closest flags
        d1, d2 = f1[1], f2[1]
        x1, y1 = f1[3], f1[4]
        x2, y2 = f2[3], f2[4]

        # Distance between flags
        df = math.hypot(x2 - x1, y2 - y1)
        if df < 0.001:
            return

        # Cosine rule to find agent position
        if d1 + d2 < df:
            return  # degenerate

        cos_a = (d1 ** 2 + df ** 2 - d2 ** 2) / (2 * d1 * df + 1e-9)
        cos_a = max(-1.0, min(1.0, cos_a))
        alpha = math.acos(cos_a)

        angle_f1_to_f2 = math.atan2(y2 - y1, x2 - x1)

        # Two candidate positions
        angle1 = angle_f1_to_f2 + alpha
        angle2 = angle_f1_to_f2 - alpha

        px1 = x1 + d1 * math.cos(angle1)
        py1 = y1 + d1 * math.sin(angle1)
        px2 = x1 + d1 * math.cos(angle2)
        py2 = y1 + d1 * math.sin(angle2)

        # Choose the candidate consistent with a 3rd flag if available
        if len(flags) >= 3:
            f3 = flags[2]
            x3, y3 = f3[3], f3[4]
            d3 = f3[1]
            err1 = abs(math.hypot(px1 - x3, py1 - y3) - d3)
            err2 = abs(math.hypot(px2 - x3, py2 - y3) - d3)
            px, py = (px1, py1) if err1 < err2 else (px2, py2)
        else:
            # Keep previous estimate to disambiguate
            prev = self._state.pos
            e1 = math.hypot(px1 - prev.x, py1 - prev.y)
            e2 = math.hypot(px2 - prev.x, py2 - prev.y)
            px, py = (px1, py1) if e1 < e2 else (px2, py2)

        self._state.pos = Vector2D(px, py)

        # Estimate body direction using the first flag
        global_angle_to_f1 = math.degrees(math.atan2(y1 - py, x1 - px))
        self._state.body_dir = global_angle_to_f1 - f1[2]
        # Normalize to [-180, 180]
        while self._state.body_dir > 180:
            self._state.body_dir -= 360
        while self._state.body_dir < -180:
            self._state.body_dir += 360

    def _estimate_ball_pos(self):
        """Convert ball polar (distance, direction) to absolute position."""
        if not self._state.ball.is_visible:
            return
        abs_angle = math.radians(self._state.body_dir + self._state.ball.direction)
        bx = self._state.pos.x + self._state.ball.distance * math.cos(abs_angle)
        by = self._state.pos.y + self._state.ball.distance * math.sin(abs_angle)
        self._state.ball.pos = Vector2D(bx, by)

        # Velocity estimation from dist_change and dir_change
        speed = self._state.ball.dist_change
        vx = speed * math.cos(abs_angle)
        vy = speed * math.sin(abs_angle)
        self._state.ball.vel = Vector2D(vx, vy)

    # ── Hear ──────────────────────────────────────────────────────────────────

    def _parse_hear(self, msg: str) -> str:
        # (hear <time> referee <play_mode>) or (hear <time> <dir> <msg>)
        m = re.search(r'\(hear\s+(\d+)\s+referee\s+(\S+)\)', msg)
        if m:
            self._state.time = int(m.group(1))
            self._state.play_mode = m.group(2)
            logger.debug(f"Play mode: {self._state.play_mode}")
        return "hear"

    # ── Sense body ────────────────────────────────────────────────────────────

    def _parse_sense_body(self, msg: str) -> str:
        time_m = re.search(r'\(sense_body\s+(\d+)', msg)
        if time_m:
            self._state.time = int(time_m.group(1))

        b = self._state.body

        def _get(pattern, group=1, cast=float):
            m = re.search(pattern, msg)
            return cast(m.group(group)) if m else None

        b.stamina = _get(r'\(stamina\s+([\d.]+)') or b.stamina
        b.effort = _get(r'\(stamina\s+[\d.]+\s+([\d.]+)') or b.effort
        b.speed = _get(r'\(speed\s+([\d.]+)') or b.speed
        b.speed_dir = _get(r'\(speed\s+[\d.]+\s+([-\d.]+)') or b.speed_dir
        b.neck_angle = _get(r'\(head_angle\s+([-\d.]+)') or b.neck_angle

        vq = re.search(r'\(view_quality\s+(\S+)\)', msg)
        vw = re.search(r'\(view_width\s+(\S+)\)', msg)
        if vq:
            b.view_quality = vq.group(1)
        if vw:
            b.view_width = vw.group(1)

        self._state.body = b
        return "sense_body"
