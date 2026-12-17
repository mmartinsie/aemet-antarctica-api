"""HTTP client for the AEMET OpenData Antarctica endpoint.

AEMET answers in two steps:
  1. The endpoint returns a small JSON envelope: {"estado": 200, "datos": "<url>", ...}.
  2. The real data must be downloaded from the "datos" URL.

This module hides both steps and returns the raw measurement rows (list of dicts).
It does not transform or aggregate anything: that is the job of another layer.
"""

import json
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx

from aemet_api.aemet.errors import (
    AemetAuthError,
    AemetResponseError,
    AemetUnavailableError,
)
from aemet_api.stations import Station

logger = logging.getLogger(__name__)

ANTARCTICA_PATH = "/api/antartida/datos/fechaini/{start}/fechafin/{end}/estacion/{station}"

# AEMET date format in the URL (confirmed with real calls).
URL_DATE_FORMAT = "%Y-%m-%dT%H:%M:%SUTC"

# AEMET is not consistent with encodings: the data says ISO-8859-15, but the metadata
# is UTF-8 (read as Latin-1 it shows "AntÃ¡rtico"). We try UTF-8 first: valid UTF-8 with
# accents is almost never valid by accident, and plain ASCII reads the same in both.
ENCODINGS = ("utf-8", "iso-8859-15")

# HTTP codes where a new attempt can work.
RETRYABLE_STATUS = {429, 500, 502, 503, 504}

Row = dict[str, Any]


class AemetClient:
    def __init__(
        self,
        http: httpx.Client,
        api_key: str,
        *,
        max_retries: int = 3,
        backoff_seconds: float = 1.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        # The httpx.Client is injected: in tests we pass one with a fake transport.
        self._http = http
        self._api_key = api_key
        self._max_retries = max_retries
        self._backoff_seconds = backoff_seconds
        self._sleep = sleep

    def fetch_antarctica(self, station: Station, start: datetime, end: datetime) -> list[Row]:
        """Return the raw 10-minute rows for one station between two instants.

        `start` and `end` must be timezone-aware; they are converted to UTC for AEMET.
        Returns an empty list when AEMET has no data for the range.
        """
        if start.tzinfo is None or end.tzinfo is None:
            raise ValueError("start and end must be timezone-aware datetimes")

        path = ANTARCTICA_PATH.format(
            start=start.astimezone(UTC).strftime(URL_DATE_FORMAT),
            end=end.astimezone(UTC).strftime(URL_DATE_FORMAT),
            station=station.aemet_id,
        )
        logger.info("AEMET request station=%s start=%s end=%s", station.name, start, end)

        envelope = self._get_json(path)
        if not isinstance(envelope, dict):
            raise AemetResponseError("AEMET envelope is not a JSON object")
        status = envelope.get("estado")

        if status == 404:
            # AEMET uses 404 inside the envelope for "no data in this range".
            logger.info("AEMET has no data for station=%s in this range", station.name)
            return []
        if status == 401:
            raise AemetAuthError(envelope.get("descripcion", "Invalid API key"))
        if status == 429:
            raise AemetUnavailableError("AEMET request quota exceeded")
        if status == 400:
            # We validate every request before calling AEMET (date order, max range,
            # date format), so a 400 here means a bug on our side: log it loudly.
            logger.error("AEMET rejected our request: %s", envelope.get("descripcion"))
            raise AemetResponseError(f"AEMET rejected the request: {envelope.get('descripcion')}")
        if status != 200 or "datos" not in envelope:
            raise AemetResponseError(f"Unexpected AEMET envelope: {envelope}")

        rows = self._get_json(envelope["datos"])
        if not isinstance(rows, list):
            raise AemetResponseError("AEMET data is not a list of rows")

        logger.info("AEMET returned %d rows for station=%s", len(rows), station.name)
        return rows

    def _get_json(self, url: str) -> Any:
        response = self._get_with_retries(url)
        text = _decode(response.content)
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise AemetResponseError(f"AEMET sent invalid JSON from {url}") from exc

    def _get_with_retries(self, url: str) -> httpx.Response:
        """GET with retries and exponential backoff for temporary problems only."""
        for attempt in range(1, self._max_retries + 1):
            try:
                response = self._http.get(url, headers={"api_key": self._api_key})
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                reason = f"network error: {exc.__class__.__name__}"
            else:
                if response.status_code == 401:
                    raise AemetAuthError("AEMET rejected the API key (HTTP 401)")
                if response.status_code not in RETRYABLE_STATUS:
                    if response.is_error:
                        raise AemetResponseError(f"AEMET answered HTTP {response.status_code}")
                    return response
                reason = f"HTTP {response.status_code}"

            if attempt == self._max_retries:
                break
            wait = self._backoff_seconds * 2 ** (attempt - 1)
            logger.warning(
                "AEMET attempt %d/%d failed (%s), retrying in %.1fs",
                attempt,
                self._max_retries,
                reason,
                wait,
            )
            self._sleep(wait)

        logger.error("AEMET unavailable after %d attempts (%s)", self._max_retries, reason)
        raise AemetUnavailableError(
            f"AEMET unavailable after {self._max_retries} attempts: {reason}"
        )


def _decode(content: bytes) -> str:
    for encoding in ENCODINGS:
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    # ISO-8859-15 can decode any byte sequence, so in practice we never get here.
    raise AemetResponseError("AEMET response is not valid text")
