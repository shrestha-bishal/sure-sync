import requests
from core.helpers.logger import redact_secrets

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
        try:
            res = requests.get(
                f"{self.base_url}{path}",
                headers=self._headers(),
                params=params,
                timeout=10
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

        if not res.content:
            return {}

        try:
            return res.json()
        except ValueError:
            return res.text
        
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