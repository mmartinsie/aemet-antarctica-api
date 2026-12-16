"""Errors raised by the AEMET client.

Our own exception types let the API layer decide the HTTP answer for each case,
without knowing anything about httpx or about AEMET's response format.
"""


class AemetError(Exception):
    """Base class for every problem with AEMET."""


class AemetAuthError(AemetError):
    """The API key is missing, wrong or blocked. Retrying will not help."""


class AemetUnavailableError(AemetError):
    """AEMET is down, too slow or rate-limiting us, and the retries ran out."""


class AemetResponseError(AemetError):
    """AEMET answered, but with something we cannot understand."""
