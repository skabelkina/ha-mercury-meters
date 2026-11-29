"""Shared threaded TCP server base class for Mercury meter emulators."""

from __future__ import annotations

from abc import ABC, abstractmethod
from contextlib import suppress
import logging
import socket
import threading

logger = logging.getLogger(__name__)


class BaseTcpEmulator(ABC):
    """Base TCP server handling client sockets and stream framing."""

    def __init__(self, host: str = "127.0.0.1", port: int = 9701) -> None:
        """Initialize TCP emulator server."""
        self.host = host
        self.port = port
        self._running = False
        self._server_socket: socket.socket | None = None
        self._thread: threading.Thread | None = None

    @property
    def bound_port(self) -> int:
        """Return actual bound TCP port (useful when port=0)."""
        if self._server_socket is None:
            return self.port
        return int(self._server_socket.getsockname()[1])

    @abstractmethod
    def expected_request_len(self, header: bytes) -> int | None:
        """Return full frame length in bytes, or None if more bytes are needed."""

    @abstractmethod
    def process_frame(self, frame: bytes) -> bytes | None:
        """Process a single request frame and return a response frame or None."""

    @abstractmethod
    def describe(self) -> str:
        """Return human-readable label for startup log messages."""

    def _handle_client(self, client_socket: socket.socket, client_addr: tuple) -> None:
        """Serve requests from a connected TCP client."""
        logger.info("[%s] Client connected: %s", self.describe(), client_addr)
        client_socket.settimeout(0.5)
        buf = bytearray()
        try:
            while self._running:
                try:
                    chunk = client_socket.recv(256)
                except TimeoutError:
                    continue
                if not chunk:
                    break
                buf.extend(chunk)

                while True:
                    expected_len = self.expected_request_len(bytes(buf))
                    if expected_len is None or len(buf) < expected_len:
                        break
                    frame = bytes(buf[:expected_len])
                    del buf[:expected_len]

                    response = self.process_frame(frame)
                    if response is not None:
                        client_socket.sendall(response)
        except OSError as err:
            logger.debug("Client socket closed (%s): %s", client_addr, err)
        finally:
            client_socket.close()
            logger.info("[%s] Client disconnected: %s", self.describe(), client_addr)

    def start_background(self) -> None:
        """Start the TCP emulator in a background daemon thread."""
        self._server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server_socket.bind((self.host, self.port))
        self._server_socket.listen(5)
        self._server_socket.settimeout(0.5)
        self._running = True

        self._thread = threading.Thread(target=self._serve_loop, daemon=True)
        self._thread.start()
        logger.info(
            "%s listening on %s:%d",
            self.describe(),
            self.host,
            self.bound_port,
        )

    def _serve_loop(self) -> None:
        """Accept client connections until stopped."""
        if self._server_socket is None:
            return
        while self._running:
            try:
                client_socket, client_addr = self._server_socket.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            worker = threading.Thread(
                target=self._handle_client,
                args=(client_socket, client_addr),
                daemon=True,
            )
            worker.start()

    def run_forever(self) -> None:
        """Run the TCP emulator in the foreground until Ctrl+C."""
        self.start_background()
        try:
            while self._running and self._thread is not None:
                self._thread.join(timeout=0.5)
        except KeyboardInterrupt:
            logger.info("Shutting down %s...", self.describe())
        finally:
            self.stop()

    def stop(self) -> None:
        """Stop the TCP emulator and close its listening socket."""
        self._running = False
        if self._server_socket is not None:
            with suppress(OSError):
                self._server_socket.close()
            self._server_socket = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
