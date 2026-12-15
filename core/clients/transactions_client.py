import re
from decimal import Decimal, InvalidOperation
from core.config import LOG_TRANSACTION_DETAILS
from core.helpers.logger import log, mask_identifier
from core.models.transaction import Transaction
from core.models.creation_result import CreationResult

class TransactionsClient:
    def __init__(self, base_client):
        self.base = base_client
        self.log_transaction_details = None

    def _log_transaction(self, message, transaction):
        log_details = (
            LOG_TRANSACTION_DETAILS
            if self.log_transaction_details is None
            else self.log_transaction_details
        )
        if not log_details:
            log(message)
            return

        log(
            f"{message} | "
            f"Account: {mask_identifier(transaction.account_id)} | "
            f"Date: {transaction.date} | "
            f"Amount: {transaction.amount:.2f} {transaction.currency} | "
            f"Name: {transaction.name} | "
            f"Nature: {transaction.nature}"
        )

    def list(self, params=None):
        return self.base.get("/transactions", params=params)

    def list_all(self, params=None):
        params = params or {}

        page = 1
        per_page = params.get("per_page", 100)
        
        all_transactions = []

        while True:
            params["page"] = page
            params["per_page"] = per_page

            response = self.list(params=params)
            transactions = response.get("transactions", [])
            all_transactions.extend(transactions)

            if len(transactions) < per_page:
                break

            page += 1

        return all_transactions

    @staticmethod
    def parse_amount(amount_str):
        cleaned = re.sub(r"[^\d,.\-+]", "", str(amount_str or ""))
        if ',' in cleaned and '.' in cleaned:
            if cleaned.find(',') < cleaned.find('.'):
                cleaned = cleaned.replace(',', '')
            else:
                cleaned = cleaned.replace('.', '').replace(',', '.')
        elif ',' in cleaned:
            cleaned = cleaned.replace(',', '.')
        try:
            amount = Decimal(cleaned)
        except InvalidOperation:
            return None
        return amount if amount.is_finite() else None

    def list_transactions_by_date(self, from_date, to_date, account_ids=None, transaction_type=None):
        params = {
            "start_date": from_date.strftime("%Y-%m-%d"),
            "end_date": to_date.strftime("%Y-%m-%d"),
            "per_page": 100,
        }

        if account_ids:
            params["account_ids[]"] = account_ids

        if transaction_type:
            params["type"] = transaction_type

        return self.list_all(params=params)

    @staticmethod
    def find_unclaimed_match_id(
        transaction: Transaction,
        existing_transactions,
        claimed_ids,
    ):
        amount = Decimal(str(transaction.amount))
        if transaction.nature == "income" and amount > 0:
            amount = -amount
        elif transaction.nature == "expense" and amount < 0:
            amount = abs(amount)
        expected_amount = amount
        claimed_ids = {str(value) for value in claimed_ids}
        expected_name = re.sub(
            r"\s+",
            " ",
            (transaction.name or "").strip(),
        ).casefold()
        expected_currency = (transaction.currency or "").strip().upper()

        for existing in existing_transactions:
            external_id = existing.get("id")
            if external_id is None:
                continue
            external_id = str(external_id).strip()
            if not external_id or external_id in claimed_ids:
                continue

            existing_account_id = existing.get("account_id")
            if (
                existing_account_id is not None
                and str(existing_account_id) != str(transaction.account_id)
            ):
                continue
            if str(existing.get("date", ""))[:10] != transaction.date:
                continue
            existing_name = re.sub(
                r"\s+",
                " ",
                str(existing.get("name") or "").strip(),
            ).casefold()
            if existing_name != expected_name:
                continue
            if (
                str(existing.get("currency") or "").strip().upper()
                != expected_currency
            ):
                continue
            existing_amount = TransactionsClient.parse_amount(
                existing.get("amount")
            )
            if existing_amount == expected_amount:
                return external_id
        return None
    
    def create(self, transaction: Transaction) -> CreationResult:
        required = [transaction.account_id, transaction.date, transaction.amount, transaction.name]
        if not all(required):
            self._log_transaction(
                "[ERROR] Missing required transaction fields",
                transaction,
            )
            return CreationResult(
                is_successful=False,
                is_duplicate=False,
                message="Missing required transaction fields",
            )
            #raise ValueError("Missing required transaction fields")
        
        payload = {"transaction": transaction.to_json()}
        self._log_transaction("[CREATE] Creating transaction", transaction)
        response = self.base.post("/transactions", json=payload)
        log("Transaction created")
        external_id = None
        if isinstance(response, dict):
            created_transaction = response.get("transaction", response)
            if isinstance(created_transaction, dict):
                value = created_transaction.get("id")
                if value is not None:
                    external_id = str(value)
        return CreationResult(
            is_successful=True,
            is_duplicate=False,
            message="Transaction created successfully",
            external_id=external_id,
        )
