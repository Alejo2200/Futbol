"""
RoboCup Soccer Simulation - Agent UDP Connection
Handles low-level communication with the rcssserver via UDP.
"""

import socket
import threading
import time
import logging
from typing import Optional, Callable

logger = logging.getLogger(__name__)


class AgentConnection:
    """
    Manages the UDP socket connection between the agent and the rcssserver.
    The rcssserver uses UDP on port 6000 (player) or 6002 (coach).
    """

    BUFFER_SIZE = 8192
    TIMEOUT = 1.0  # seconds

    def __init__(self, host: str = "localhost", port: int = 6000):
        self.host = host
        self.port = port
        self.socket: Optional[socket.socket] = None
        self.server_address: Optional[tuple] = None
        self._running = False
        self._receive_thread: Optional[threading.Thread] = None
        self._message_callback: Optional[Callable] = None
        self._lock = threading.Lock()

    def connect(self) -> bool:
        """Initialize the UDP socket."""
        try:
            self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.socket.settimeout(self.TIMEOUT)
            self.server_address = (self.host, self.port)
            logger.info(f"UDP socket created, target: {self.server_address}")
            return True
        except socket.error as e:
            logger.error(f"Failed to create socket: {e}")
            return False

    def send(self, message: str) -> bool:
        """Send a message to the server."""
        if not self.socket or not self.server_address:
            logger.error("Socket not initialized")
            return False
        try:
            data = (message + "\x00").encode("utf-8")
            self.socket.sendto(data, self.server_address)
            logger.debug(f"Sent: {message}")
            return True
        except socket.error as e:
            logger.error(f"Send error: {e}")
            return False

    def receive(self) -> Optional[str]:
        """Receive a single message from the server (blocking with timeout)."""
        if not self.socket:
            return None
        try:
            data, addr = self.socket.recvfrom(self.BUFFER_SIZE)
            # Update server address with actual port assigned by server
            if self.server_address != addr:
                self.server_address = addr
            message = data.decode("utf-8").rstrip("\x00")
            logger.debug(f"Received: {message[:100]}")
            return message
        except socket.timeout:
            return None
        except socket.error as e:
            logger.error(f"Receive error: {e}")
            return None

    def set_message_callback(self, callback: Callable):
        """Set a callback to be invoked on every received message."""
        self._message_callback = callback

    def start_receive_loop(self):
        """Start background thread for continuous message receiving."""
        self._running = True
        self._receive_thread = threading.Thread(
            target=self._receive_loop, daemon=True, name="recv-loop"
        )
        self._receive_thread.start()

    def _receive_loop(self):
        while self._running:
            msg = self.receive()
            if msg and self._message_callback:
                try:
                    self._message_callback(msg)
                except Exception as e:
                    logger.error(f"Callback error: {e}")

    def stop(self):
        """Stop the receive loop and close the socket."""
        self._running = False
        if self._receive_thread:
            self._receive_thread.join(timeout=2.0)
        if self.socket:
            self.socket.close()
            self.socket = None
        logger.info("Connection closed")
