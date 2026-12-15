import re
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

    def parse_amount(self, amount_str):
        # Remove currency symbols and delimiters, handle both "." and "," as decimal separators
        # Example: "$1,234.56" -> 1234.56, "1.234,56 €" -> 1234.56
        cleaned = re.sub(r'[^\d,.\-]', '', amount_str)
        # If both ',' and '.' present, assume ',' is thousands and '.' is decimal (US style)
        if ',' in cleaned and '.' in cleaned:
            if cleaned.find(',') < cleaned.find('.'):
                cleaned = cleaned.replace(',', '')
            else:
                cleaned = cleaned.replace('.', '').replace(',', '.')
        # If only ',' present, treat as decimal (EU style)
        elif ',' in cleaned:
            cleaned = cleaned.replace(',', '.')
        try:
            return float(cleaned)
        except ValueError:
            return None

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

    def exists(self, transaction: Transaction) -> bool:
        amount = float(transaction.amount)
        if transaction.nature == "income" and amount > 0:
            amount = -amount
        elif transaction.nature == "expense" and amount < 0:
            amount = abs(amount)

        params = {
            "account_id": transaction.account_id,
            "start_date": transaction.date,
            "end_date": transaction.date,
            "min_amount": amount,
            "max_amount": amount,
            "type": transaction.nature,
            "per_page": 100,
        }

        if transaction.name:
            params["search"] = transaction.name

        def normalize_name(name):
            return (name or "").strip().lower()

        page = 1
        while True:
            params["page"] = page
            response = self.list(params=params)
            transactions = response.get("transactions", [])

            for existing in transactions:
                existing_amount = self.parse_amount(existing.get("amount", ""))

                if (
                    normalize_name(existing.get("name")) == normalize_name(transaction.name)
                    and existing.get("currency").upper() == transaction.currency.upper()
                    and existing_amount is not None
                    # and abs(existing_amount - float(transaction.amount)) < 0.01
                ):
                    return True
                
            if len(transactions) < params["per_page"]:
                break

            page += 1
        return False
    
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
        
        # checking if the transaction exists
        if self.exists(transaction):
            self._log_transaction(
                "[DUPLICATE] Transaction skipped",
                transaction,
            )

            return CreationResult(is_successful=True, is_duplicate=True, message="Duplicate transaction")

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
