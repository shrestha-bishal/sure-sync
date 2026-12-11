import math
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import requests

from core.helpers.logger import log, redact_secrets


_MAX_GET_BACKOFF_SECONDS = 60


class BaseClient:
    def __init__(self, base_url, api_key):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key

    def _headers(self):
        headers = { "Content-Type": "application/json" }
        if(self.api_key):
            headers["X-Api-Key"] = f"{self.api_key}"

        return headers
    
    def get(self, path, params=None):
        retry_delay = 1
        while True:
            try:
                res = requests.get(
                    f"{self.base_url}{path}",
                    headers=self._headers(),
                    params=params,
                    timeout=10
                )
            except requests.RequestException as error:
                raise requests.RequestException(redact_secrets(error)) from error

            if res.status_code != 429:
                break

            delay = self._retry_after_seconds(res)
            if delay is None:
                delay = retry_delay
            log(
                f"Sure API rate-limited GET {path}; "
                f"retrying in {delay:g} seconds"
            )
            time.sleep(delay)
            retry_delay = min(retry_delay * 2, _MAX_GET_BACKOFF_SECONDS)

        try:
            res.raise_for_status()
        except requests.HTTPError as error:
            raise requests.HTTPError(
                redact_secrets(error),
                response=error.response,
                request=error.request,
            ) from error

        if not res.content:
            return {}

        try:
            return res.json()
        except ValueError:
            return res.text

    @staticmethod
    def _retry_after_seconds(response):
        retry_after = response.headers.get("Retry-After")
        if retry_after is None:
            return None

        try:
            delay = float(retry_after)
        except (TypeError, ValueError):
            try:
                retry_at = parsedate_to_datetime(retry_after)
            except (TypeError, ValueError, OverflowError):
                return None
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=timezone.utc)
            return max(
                0,
                (retry_at - datetime.now(timezone.utc)).total_seconds(),
            )

        return delay if math.isfinite(delay) and delay >= 0 else None
        
    def post(self, path, json=None):
        try:
            res = requests.post(
                f"{self.base_url}{path}",
                headers=self._headers(),
                json=json,
                timeout=10,
            )
        except requests.RequestException as error:
            raise requests.RequestException(redact_secrets(error)) from error

        try:
            res.raise_for_status()
        except requests.HTTPError as error:
            raise requests.HTTPError(
                redact_secrets(error),
                response=error.response,
                request=error.request,
            ) from error
        return res.json()