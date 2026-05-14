"""
RoboCup Soccer Simulation - Main Agent
Integrates connection, parser, strategy, and statistics tracker.

Usage:
    python agent.py --team VortexFC --unum 1 --host localhost --port 6000
"""

import argparse
import logging
import time
import threading
import sys
from typing import Optional

from agent.connection import AgentConnection
from agent.parser import MessageParser, WorldState
from agent.actions import Actions
from strategy.strategy import Strategy, StrategyConfig
from utils.tracker import PossessionTracker

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("logs/agent.log"),
    ],
)
logger = logging.getLogger("agent")


class SoccerAgent:
    """
    Full autonomous soccer agent.
    One instance per player (11 instances per team).
    """

    DECISION_INTERVAL = 0.1   # seconds between decision cycles when no 'see' arrives
    STATS_PRINT_INTERVAL = 50  # print stats every N cycles

    def __init__(
        self,
        team_name: str,
        unum: int,
        host: str = "localhost",
        port: int = 6000,
        goalie: bool = False,
        match_id: str = "",
    ):
        self.team_name = team_name
        self.unum = unum
        self.goalie = goalie
        self.match_id = match_id

        self._conn = AgentConnection(host, port)
        self._parser = MessageParser()
        self._strategy: Optional[Strategy] = None
        self._actions: Optional[Actions] = None
        self._tracker: Optional[PossessionTracker] = None

        self._initialized = False
        self._running = False
        self._last_see_cycle = -1
        self._lock = threading.Lock()

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def start(self):
        """Connect to server and begin main loop."""
        if not self._conn.connect():
            logger.error("Could not connect to rcssserver")
            return

        self._actions = Actions(self._conn)

        # Join the game
        self._actions.init(self.team_name, self.unum, self.goalie)
        logger.info(f"Sent init: team={self.team_name} unum={self.unum} goalie={self.goalie}")

        # Wait for init response synchronously
        self._wait_for_init()

        if not self._initialized:
            logger.error("Did not receive init response")
            return

        # Start background message receiver
        self._conn.set_message_callback(self._on_message)
        self._conn.start_receive_loop()

        self._running = True
        logger.info(f"Agent #{self.unum} running. Side={self._parser.state.side}")

        # Main blocking loop
        try:
            self._main_loop()
        except KeyboardInterrupt:
            logger.info("Interrupted by user")
        finally:
            self.stop()

    def stop(self):
        self._running = False
        if self._tracker:
            summary = self._tracker.end_match()
            logger.info(f"Final stats: {summary}")
        self._conn.stop()
        logger.info(f"Agent #{self.unum} stopped")

    # ── Init handshake ────────────────────────────────────────────────────────

    def _wait_for_init(self, timeout: float = 10.0):
        """Synchronously receive messages until we get an 'init' response."""
        deadline = time.time() + timeout
        while time.time() < deadline and not self._initialized:
            msg = self._conn.receive()
            if msg:
                mtype = self._parser.parse(msg)
                if mtype == "init":
                    state = self._parser.state
                    self._on_init(state)
                    return
        if not self._initialized:
            logger.error("Timeout waiting for init")

    def _on_init(self, state: WorldState):
        """Called once after successful init."""
        self._strategy = Strategy(
            unum=state.unum,
            side=state.side,
            config=StrategyConfig(),
        )
        self._tracker = PossessionTracker(
            team_name=self.team_name,
            unum=state.unum,
            side=state.side,
            log_dir="logs",
        )
        self._tracker.new_match(self.match_id)
        self._initialized = True
        logger.info(f"Initialized: unum={state.unum} side={state.side}")

    # ── Message callback ──────────────────────────────────────────────────────

    def _on_message(self, msg: str):
        """Called by the receive thread for every server message."""
        with self._lock:
            mtype = self._parser.parse(msg)

            if mtype == "see":
                state = self._parser.state
                cycle = state.time

                if cycle != self._last_see_cycle:
                    self._last_see_cycle = cycle
                    self._on_see(state)

            elif mtype == "sense_body":
                pass  # state already updated in parser

            elif mtype == "hear":
                pass  # could handle referee commands here

    # ── See (main decision trigger) ───────────────────────────────────────────

    def _on_see(self, state: WorldState):
        """Called every cycle we receive a 'see' message."""
        if not self._strategy or not self._actions or not self._tracker:
            return

        # Update stats
        self._tracker.update(state)

        # Print live stats
        if state.time % self.STATS_PRINT_INTERVAL == 0:
            self._tracker.print_live_stats(state.time)

        # Decide and act
        self._strategy.decide(state, self._actions)

    # ── Main loop ─────────────────────────────────────────────────────────────

    def _main_loop(self):
        """
        Keeps the process alive. The actual decisions happen in _on_see()
        which is triggered from the receive thread.
        """
        while self._running:
            time.sleep(0.05)


# ── Entry point ───────────────────────────────────────────────────────────────

def parse_args():
    p = argparse.ArgumentParser(description="RoboCup Soccer Agent")
    p.add_argument("--team",   default="VortexFC",  help="Team name")
    p.add_argument("--unum",   type=int, default=1, help="Uniform number (1-11)")
    p.add_argument("--host",   default="localhost",  help="Server host")
    p.add_argument("--port",   type=int, default=6000, help="Server port")
    p.add_argument("--goalie", action="store_true",  help="Join as goalkeeper")
    p.add_argument("--match",  default="",           help="Match ID for logging")
    return p.parse_args()


if __name__ == "__main__":
    args = parse_args()
    agent = SoccerAgent(
        team_name=args.team,
        unum=args.unum,
        host=args.host,
        port=args.port,
        goalie=(args.goalie or args.unum == 1),
        match_id=args.match,
    )
    agent.start()
