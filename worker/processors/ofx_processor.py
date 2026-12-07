import os
from core.helpers.logger import log, mask_account_ref, mask_identifier
from core.services.transaction_service import create_transaction
from core.services.account_service import get_accounts, upsert_account_sync
from core.account_config import account_ref
from core.models.transaction import Transaction
from core.helpers.file import move, archive_file
from core.config import PROCESSED_DIR, FAILED_DIR, DATA_PATH

class OFXProcessor:
    def __init__(
        self,
        parser,
        api_client,
        valid_mappings,
        stats,
        show_transactions=False,
    ):
        self.parser = parser
        self.api_client = api_client
        self.valid_mappings = valid_mappings
        self.stats = stats
        self.show_transactions = show_transactions

    def _log_transaction_table(self, rows):
        if not rows:
            return

        headings = ("Date", "Amount", "Type", "Name", "Result")
        widths = [
            max(len(headings[index]), *(len(row[index]) for row in rows))
            for index in range(len(headings))
        ]
        log("Transactions:")
        log("  ".join(
            heading.ljust(widths[index])
            for index, heading in enumerate(headings)
        ))
        log("  ".join("-" * width for width in widths))
        for row in rows:
            log("  ".join(
                value.ljust(widths[index])
                for index, value in enumerate(row)
            ))

    def process(self, file_path):
        file_name = os.path.basename(file_path)
        log(f"Processing file: {file_name}") 
        transaction_rows = []

        account_name = None
        bank_name = None 

        # Processing the data
        try:
            self.valid_mappings = self._load_valid_mappings()
            parsed_data = self.parser.parse(file_path)
            log(f"Parsed data from {file_name}")

            if not parsed_data:
                raise ValueError("No transactions found")

            mapped_transactions = []

            for data in parsed_data:
                bank_id = data.get("bank_id")
                account_id = data.get("account_id")

                key = account_ref(bank_id, account_id)
                mapping = self.valid_mappings.get(key)

                if not mapping:
                    masked_key = mask_account_ref(bank_id, account_id)
                    log(f"Account {masked_key} not mapped. Skipping.")
                    raise ValueError(f"Account {masked_key} is not mapped")


                mapped_transactions.append({
                    "data": data,
                    "mapping": mapping
                })

            transaction_dates = [
                item["data"].get("date")
                for item in mapped_transactions
            ]

            from_date = min(transaction_dates)
            to_date = max(transaction_dates)

            sure_account_ids = list({
                item["mapping"].sure_account_id
                for item in mapped_transactions
            })

            existing_transactions = self.api_client.get_transactions_by_date(
                from_date=from_date,
                to_date=to_date,
                account_ids=list(sure_account_ids)
            )

            for item in mapped_transactions:
                data = item["data"]
                mapping = item["mapping"]

                account_name = mapping.account_name
                bank_name = mapping.bank_name

                transaction = Transaction.from_ofx_data(
                    sure_account_id=mapping.sure_account_id,
                    data=data)

                try:
                    result = self.api_client.create_transaction(
                        transaction=transaction
                    )
                except Exception:
                    if self.show_transactions:
                        transaction_rows.append((
                            transaction.date or "",
                            self._format_amount(transaction),
                            transaction.nature or "",
                            transaction.name or "",
                            "Failed",
                        ))
                    raise

                if self.show_transactions:
                    if result.is_duplicate:
                        result_label = "Duplicate"
                    elif result.is_successful:
                        result_label = "Created"
                    else:
                        result_label = "Failed"
                    transaction_rows.append((
                        transaction.date or "",
                        self._format_amount(transaction),
                        transaction.nature or "",
                        transaction.name or "",
                        result_label,
                    ))

                create_transaction(mapping.account_ref, transaction, result)
                upsert_account_sync(mapping.account_ref)

            move(
                file_path,
                archive_file(
                    PROCESSED_DIR,
                    bank_name,
                    account_name,
                    file_name,
                    from_date,
                    to_date
                )
            )

            self.stats.on_success(file_name, os.path.join(DATA_PATH, "stats.json"))

        except ValueError as e:
            log(f"Unsupported file {file_name}: {type(e).__name__}")
            move(
                file_path,
                archive_file(
                    FAILED_DIR,
                    bank_name,
                    account_name,
                    file_name
                )
            )

            self.stats.on_failure(file_name, e, os.path.join(DATA_PATH, "stats.json"))
        except Exception as e:
            log(f"Error processing {file_name}: {type(e).__name__}")
            move(
                file_path,
                archive_file(
                    FAILED_DIR,
                    bank_name,
                    account_name,
                    file_name
                )
            )

            self.stats.on_failure(file_name, e, os.path.join(DATA_PATH, "stats.json"))
        finally:
            if self.show_transactions:
                self._log_transaction_table(transaction_rows)

    @staticmethod
    def _format_amount(transaction):
        amount = (
            f"{float(transaction.amount):,.2f}"
            if transaction.amount is not None
            else ""
        )
        currency = transaction.currency or ""
        return f"{amount} {currency}".strip()

    def _load_valid_mappings(self):
        sure_account_ids = {
            str(account["id"])
            for account in self.api_client.get_accounts()
        }
        mappings = {}
        for mapping in get_accounts():
            ref = account_ref(mapping.bank_id, mapping.account_id)
            if mapping.sure_account_id in sure_account_ids:
                mappings[ref] = mapping
            else:
                log(
                    f"Mapping for "
                    f"'{mask_account_ref(mapping.bank_id, mapping.account_id)}' "
                    f"points to non-existent Sure account ID "
                    f"'{mask_identifier(mapping.sure_account_id)}'"
                )
        return mappings