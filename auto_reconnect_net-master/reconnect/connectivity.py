"""Generic Internet connectivity checks, independent of any school gateway."""

from dataclasses import dataclass
from typing import Iterable, Optional, Tuple
from urllib.parse import urlsplit

import time

import requests


@dataclass(frozen=True)
class ConnectivityResult:
    online: bool
    successful_url: Optional[str] = None
    errors: Tuple[str, ...] = ()


class ConnectivityChecker:
    """Check endpoints until one returns 2xx without a cross-host redirect."""

    def __init__(self, urls: Iterable[str], timeout: float = 8.0, session=None, attempts=2):
        self.urls = tuple(url for url in urls if url)
        self.timeout = timeout
        self.session = session or requests.Session()
        self.session.trust_env = False
        self.attempts = max(1, int(attempts))
        if not self.urls:
            raise ValueError("At least one connectivity check URL is required")

    def check(self) -> ConnectivityResult:
        errors = []
        for attempt in range(self.attempts):
            if attempt:
                time.sleep(1)
            for url in self.urls:
                try:
                    response = self.session.get(
                        url, timeout=self.timeout, allow_redirects=True, stream=True,
                        headers={"Cache-Control": "no-cache"},
                    )
                    try:
                        expected_host = urlsplit(url).hostname
                        final_host = urlsplit(response.url).hostname
                        if (200 <= response.status_code < 300 and expected_host
                                and final_host and expected_host.lower() == final_host.lower()):
                            return ConnectivityResult(online=True, successful_url=url)
                        errors.append("Connectivity probe returned HTTP {} or a portal redirect".format(response.status_code))
                    finally:
                        response.close()
                except requests.RequestException as exc:
                    # Exception text may contain URLs or configured proxy credentials.
                    errors.append(type(exc).__name__)
        return ConnectivityResult(online=False, errors=tuple(errors))
