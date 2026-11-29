"""Custom exceptions for the Mercury Power Meters integration."""

from __future__ import annotations


class MercuryError(Exception):
    """Base exception for the Mercury Power Meters integration."""


class MercuryConnectionError(MercuryError):
    """Raised when opening or communicating over serial or TCP fails."""


class MercuryProtocolError(MercuryError):
    """Raised when frame validation, decoding, or a meter command fails."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        """Initialize protocol error with optional meter status code."""
        self.status_code = status_code
        super().__init__(message)


class MercuryAuthError(MercuryProtocolError):
    """Raised when channel authentication is rejected (wrong password)."""
