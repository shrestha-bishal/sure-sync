from core.helpers.logger import log

class AccountsClient:
    def __init__(self, base_client):
        self.base = base_client

    def list(self, params=None):
        url = f"{self.base.base_url}/accounts"
        request_params = dict(params or {})
        page = 1
        accounts = []

        while True:
            log(f"Sending GET request to {url} (page {page})")
            response = self.base.get(
                "/accounts",
                params={**request_params, "page": page},
            )
            accounts.extend(response.get("accounts", []))

            pagination = response.get("pagination", {})
            total_pages = pagination.get("total_pages")
            if not isinstance(total_pages, int) or page >= total_pages:
                break

            page += 1

        return accounts