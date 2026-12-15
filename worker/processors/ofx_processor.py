import os
import logging
from datetime import date, datetime
from decimal import Decimal
from core.helpers.logger import (
    log,
    log_table,
    mask_account_ref,
    mask_identifier,
    redact_secrets,
)
from core.services.transaction_service import (
    get_claimed_external_ids,
    store_imported_transaction,
    update_delivery_result,
)
from core.services.balance_service import save_bank_balance
from core.services.account_service import get_accounts, upsert_account_sync
from core.account_config import account_ref
from core.helpers.transaction_fingerprint import (
    signed_amount,
    transaction_fingerprint,
)
from core.models.transaction import Transaction
from core.helpers.file import move, archive_file
from core.config import PROCESSED_DIR, FAILED_DIR, DATA_PATH
from worker.parsers.csv_parser import csv_metadata_path

logger = logging.getLogger(__name__)

class OFXProcessor:
    def __init__(
        self,
        parser,
        api_client,
        valid_mappings,
        stats,
        show_transactions=False,
        account_activity_callback=None,
        dry_run=False,
    ):
        self.parser = parser
        self.api_client = api_client
        self.valid_mappings = valid_mappings
        self.stats = stats
        self.show_transactions = show_transactions or dry_run
        self.account_activity_callback = account_activity_callback
        self.dry_run = dry_run

    def _log_transaction_table(self, rows):
        if not rows:
            return

        headings = ("Date", "Amount", "Type", "Name", "Result")
        log_table("Transactions", headings, rows)

    def process(self, file_path):
        file_name = os.path.basename(file_path)
        log(f"Processing file: {file_name}") 
        transaction_rows = []

        account_name = None
        bank_name = None 

        # Processing the data
        try:
            if self.valid_mappings is None:
                self.valid_mappings = self._load_valid_mappings()
            parsed_data = self.parser.parse(file_path)
            log(f"Parsed data from {file_name}")

            if not parsed_data:
                raise ValueError("No transactions found")

            mapped_transactions = []
            fingerprint_occurrences = {}
            source_format = os.path.splitext(file_name)[1][1:].lower()

            for data in parsed_data:
                bank_id = data.get("bank_id")
                account_id = data.get("account_id")

                key = account_ref(bank_id, account_id)
                mapping = self.valid_mappings.get(key)

                if not mapping:
                    masked_key = mask_account_ref(bank_id, account_id)
                    log(f"Account {masked_key} not mapped. Skipping.")
                    raise ValueError(f"Account {masked_key} is not mapped")

                account_name = mapping.account_name
                bank_name = mapping.bank_name
                if (
                    data.get("account_balance") is not None
                    and data.get("balance_as_of") is not None
                ):
                    try:
                        save_bank_balance(
                            mapping.account_ref,
                            data["account_balance"],
                            data["balance_as_of"],
                        )
                    except Exception:
                        logger.exception(
                            "Unable to save bank balance for account %s",
                            mask_account_ref(mapping.bank_id, mapping.account_id),
                        )
                transaction_date = self._date_text(data.get("date"))
                amount = Decimal(str(data.get("amount")))
                nature = (
                    "income" if data.get("type") == "credit" else "expense"
                )
                ledger_amount = signed_amount(amount, nature)
                source_transaction_id = data.get("transaction_id")
                if source_transaction_id is not None:
                    source_transaction_id = str(source_transaction_id).strip()
                    if not source_transaction_id:
                        source_transaction_id = None
                base_fingerprint = transaction_fingerprint(
                    account_ref=mapping.account_ref,
                    transaction_date=transaction_date,
                    amount=ledger_amount,
                    currency=data.get("currency"),
                    description=data.get("description") or data.get("payee") or "Transaction",
                    payee=data.get("payee"),
                    source_transaction_id=source_transaction_id,
                )
                occurrence = 1
                if source_transaction_id is None:
                    occurrence = fingerprint_occurrences.get(
                        base_fingerprint,
                        0,
                    ) + 1
                    fingerprint_occurrences[base_fingerprint] = occurrence
                fingerprint = transaction_fingerprint(
                    account_ref=mapping.account_ref,
                    transaction_date=transaction_date,
                    amount=ledger_amount,
                    currency=data.get("currency"),
                    description=data.get("description") or data.get("payee") or "Transaction",
                    payee=data.get("payee"),
                    occurrence=occurrence,
                    source_transaction_id=source_transaction_id,
                )
                ledger_transaction = None
                if not self.dry_run:
                    ledger_transaction, _ = store_imported_transaction(
                        account_ref=mapping.account_ref,
                        source_format=source_format,
                        source_transaction_id=source_transaction_id,
                        fingerprint=fingerprint,
                        date=transaction_date,
                        description=(
                            data.get("description")
                            or data.get("payee")
                            or "Transaction"
                        ),
                        amount=ledger_amount,
                        currency=data.get("currency") or "",
                        payee=data.get("payee"),
                        is_pending=bool(data.get("is_pending", False)),
                        delivery_mode=mapping.delivery_mode,
                    )
                mapped_transactions.append({
                    "data": data,
                    "mapping": mapping,
                    "date": transaction_date,
                    "ledger_transaction": ledger_transaction,
                    "fingerprint": fingerprint,
                    "delivery_mode": (
                        ledger_transaction.delivery_mode
                        if ledger_transaction
                        else mapping.delivery_mode
                    ),
                })

            transaction_dates = [item["date"] for item in mapped_transactions]

            from_date = min(transaction_dates)
            to_date = max(transaction_dates)
            archive_from_date = datetime.fromisoformat(from_date)
            archive_to_date = datetime.fromisoformat(to_date)

            reconciliation_items = {}
            for item in mapped_transactions:
                ledger_transaction = item["ledger_transaction"]
                if (
                    item["delivery_mode"] != "push"
                    or (
                        ledger_transaction
                        and ledger_transaction.delivery_status
                        in {"sent", "duplicate"}
                    )
                ):
                    continue
                mapping = item["mapping"]
                reconciliation_items.setdefault(
                    mapping.account_ref,
                    [],
                ).append(item)

            sure_transactions = {}
            claimed_external_ids = {}
            if self.api_client is not None:
                for account_ref_value, items in reconciliation_items.items():
                    mapping = items[0]["mapping"]
                    if not mapping.sure_account_id:
                        continue
                    item_dates = [item["date"] for item in items]
                    sure_transactions[account_ref_value] = (
                        self.api_client.get_transactions_by_date(
                            from_date=date.fromisoformat(min(item_dates)),
                            to_date=date.fromisoformat(max(item_dates)),
                            account_ids=[mapping.sure_account_id],
                        )
                    )
                    claimed_external_ids[account_ref_value] = (
                        set()
                        if self.dry_run
                        else get_claimed_external_ids(account_ref_value)
                    )

            for item in mapped_transactions:
                data = item["data"]
                mapping = item["mapping"]
                ledger_transaction = item["ledger_transaction"]

                account_name = mapping.account_name
                bank_name = mapping.bank_name

                if item["delivery_mode"] == "simplefin":
                    if self.show_transactions:
                        transaction_rows.append((
                            item["date"],
                            self._format_amount(
                                data.get("amount"),
                                data.get("currency"),
                            ),
                            (
                                "income"
                                if data.get("type") == "credit"
                                else "expense"
                            ),
                            data.get("description") or data.get("payee") or "",
                            "Available via SimpleFIN",
                        ))
                    if not self.dry_run:
                        upsert_account_sync(mapping.account_ref)
                        if self.account_activity_callback:
                            self.account_activity_callback(
                                mapping.account_ref,
                                item["date"],
                            )
                    continue

                if (
                    ledger_transaction
                    and ledger_transaction.delivery_status
                    in {"sent", "duplicate"}
                ):
                    if self.show_transactions:
                        transaction_rows.append((
                            ledger_transaction.date,
                            self._format_amount(
                                ledger_transaction.amount,
                                ledger_transaction.currency,
                            ),
                            (
                                "income"
                                if Decimal(ledger_transaction.amount) > 0
                                else "expense"
                            ),
                            ledger_transaction.description,
                            (
                                "Duplicate"
                                if ledger_transaction.delivery_status == "duplicate"
                                else "Created"
                            ),
                        ))
                    continue

                if self.api_client is None or not mapping.sure_account_id:
                    error_message = (
                        "Push delivery requires a Sure account mapping"
                    )
                    if ledger_transaction:
                        update_delivery_result(
                            ledger_transaction.id,
                            "failed",
                            message=error_message,
                        )
                    raise ValueError(error_message)

                transaction = Transaction.from_ofx_data(
                    sure_account_id=mapping.sure_account_id,
                    data=data,
                    external_id=item["fingerprint"],
                    source="sure-sync",
                )

                account_claimed_ids = claimed_external_ids.get(
                    mapping.account_ref,
                    set(),
                )
                existing_transaction_id = (
                    self.api_client.find_unclaimed_transaction_id(
                        transaction,
                        sure_transactions.get(mapping.account_ref, []),
                        account_claimed_ids,
                    )
                    if self.api_client is not None
                    else None
                )
                if existing_transaction_id:
                    account_claimed_ids.add(existing_transaction_id)
                    if not self.dry_run:
                        update_delivery_result(
                            ledger_transaction.id,
                            "duplicate",
                            message="Matched existing Sure transaction",
                            external_id=existing_transaction_id,
                        )
                        upsert_account_sync(mapping.account_ref)
                        if self.account_activity_callback:
                            self.account_activity_callback(
                                mapping.account_ref,
                                item["date"],
                            )
                    if self.show_transactions:
                        transaction_rows.append((
                            item["date"],
                            self._format_amount(
                                data.get("amount"),
                                data.get("currency"),
                            ),
                            transaction.nature or "",
                            transaction.name or "",
                            "Duplicate",
                        ))
                    continue

                try:
                    if self.dry_run:
                        is_duplicate = False
                    else:
                        result = self.api_client.create_transaction(
                            transaction=transaction
                        )
                except Exception as error:
                    if ledger_transaction:
                        update_delivery_result(
                            ledger_transaction.id,
                            "failed",
                            message=redact_secrets(error),
                        )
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
                    if self.dry_run:
                        result_label = (
                            "Duplicate" if is_duplicate else "Would create"
                        )
                    elif result.is_duplicate:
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

                if self.dry_run:
                    continue

                status = (
                    "duplicate"
                    if result.is_duplicate
                    else "sent" if result.is_successful else "failed"
                )
                update_delivery_result(
                    ledger_transaction.id,
                    status,
                    message=result.message,
                    external_id=getattr(result, "external_id", None),
                )
                upsert_account_sync(mapping.account_ref)
                if self.account_activity_callback:
                    self.account_activity_callback(
                        mapping.account_ref,
                        transaction.date,
                    )

            if self.dry_run:
                log(
                    f"Dry run complete for {file_name}; "
                    "file left in place and no changes made"
                )
            else:
                move(
                    file_path,
                    archive_file(
                        PROCESSED_DIR,
                        bank_name,
                        account_name,
                        file_name,
                        archive_from_date,
                        archive_to_date,
                    )
                )
                self.stats.on_success(
                    file_name,
                    os.path.join(DATA_PATH, "stats.json"),
                )

        except ValueError as e:
            log(f"Unsupported file {file_name}: {type(e).__name__}")
            if self.dry_run:
                log(f"Dry run left {file_name} unchanged")
            else:
                move(
                    file_path,
                    archive_file(
                        FAILED_DIR,
                        bank_name,
                        account_name,
                        file_name
                    )
                )
                self.stats.on_failure(
                    file_name,
                    e,
                    os.path.join(DATA_PATH, "stats.json"),
                )
        except Exception as e:
            log(f"Error processing {file_name}: {type(e).__name__}")
            if self.dry_run:
                log(f"Dry run left {file_name} unchanged")
            else:
                move(
                    file_path,
                    archive_file(
                        FAILED_DIR,
                        bank_name,
                        account_name,
                        file_name
                    )
                )
                self.stats.on_failure(
                    file_name,
                    e,
                    os.path.join(DATA_PATH, "stats.json"),
                )
        finally:
            if (
                not self.dry_run
                and file_path.lower().endswith(".csv")
                and not os.path.exists(file_path)
            ):
                metadata_path = csv_metadata_path(file_path)
                if os.path.exists(metadata_path):
                    try:
                        os.unlink(metadata_path)
                    except OSError:
                        logger.exception(
                            "Unable to remove CSV upload metadata"
                        )
            if self.show_transactions:
                self._log_transaction_table(transaction_rows)

    @staticmethod
    def _format_amount(transaction, currency=None):
        amount_value = (
            transaction.amount
            if hasattr(transaction, "amount")
            else transaction
        )
        amount = (
            f"{float(amount_value):,.2f}"
            if amount_value is not None
            else ""
        )
        currency = (
            transaction.currency or ""
            if hasattr(transaction, "amount")
            else currency or ""
        )
        return f"{amount} {currency}".strip()

    @staticmethod
    def _date_text(value):
        if isinstance(value, datetime):
            return value.date().isoformat()
        if isinstance(value, date):
            return value.isoformat()
        return str(value)[:10]

    def _load_valid_mappings(self):
        sure_account_ids = {
            str(account["id"])
            for account in self.api_client.get_accounts()
        }
        mappings = {}
        for mapping in get_accounts():
            ref = account_ref(mapping.bank_id, mapping.account_id)
            if mapping.delivery_mode == "simplefin":
                mappings[ref] = mapping
                continue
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