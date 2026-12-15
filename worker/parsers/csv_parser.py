import csv
import fnmatch
import json
import logging
import os
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

from core.account_config import load_accounts, load_csv_templates

logger = logging.getLogger(__name__)


def csv_metadata_path(file_path):
    directory = os.path.dirname(file_path)
    filename = os.path.basename(file_path)
    return os.path.join(directory, f".{filename}.csv-import.json")


class CsvParser:
    def parse(
        self,
        file_path,
        template_name=None,
        template_override=None,
        account_override=None,
        collect_errors=False,
        validate_account_identifier=True,
    ):
        if template_override is None:
            template_name, template, _ = self._find_template(
                file_path,
                template_name,
            )
        else:
            if not isinstance(template_name, str) or not template_name:
                raise ValueError("CSV template name is required")
            if not isinstance(template_override, dict):
                raise ValueError("CSV template definition must be an object")
            template = template_override
        delimiter = template.get("delimiter", ",")
        encoding = template.get("encoding", "utf-8-sig")
        skip_rows = template.get("skip_rows", 0)
        date_format = template.get("date_format")

        if (
            not isinstance(delimiter, str)
            or len(delimiter) != 1
            or delimiter in "\r\n"
        ):
            raise ValueError(
                f"CSV template '{template_name}' delimiter must be one character"
            )
        if not isinstance(encoding, str) or not encoding:
            raise ValueError(
                f"CSV template '{template_name}' encoding must be a non-empty string"
            )
        if type(skip_rows) is not int or skip_rows < 0:
            raise ValueError(
                f"CSV template '{template_name}' skip_rows must be a non-negative integer"
            )
        if not isinstance(date_format, str) or not date_format:
            raise ValueError(
                f"CSV template '{template_name}' requires a date_format"
            )
        currency = self._get_currency(
            template_name,
            template.get("currency"),
        )

        columns = template.get("columns")
        if not isinstance(columns, dict):
            raise ValueError(
                f"CSV template '{template_name}' requires a columns mapping"
            )
        amount_config = template.get("amount")
        if not isinstance(amount_config, dict):
            raise ValueError(
                f"CSV template '{template_name}' requires an amount mapping"
            )

        amount_columns = self._get_amount_columns(
            template_name,
            amount_config,
        )
        column_headers = self._get_column_headers(
            template_name,
            columns,
            amount_columns,
        )
        account = account_override
        if account is None:
            account = self._get_account(template_name, template.get("account"))

        decimal_separator = template.get("decimal_separator", ".")
        default_thousands_separator = (
            "," if decimal_separator == "." else "."
        )
        thousands_separator = template.get(
            "thousands_separator",
            default_thousands_separator,
        )
        self._validate_number_separators(
            template_name,
            decimal_separator,
            thousands_separator,
        )

        transactions = []
        balance_candidates = []
        validation_errors = []
        error_count = 0
        with open(file_path, "r", encoding=encoding, newline="") as csv_file:
            for _ in range(skip_rows):
                if csv_file.readline() == "":
                    raise ValueError(
                        f"CSV template '{template_name}' skips past the end of the file"
                    )

            reader = csv.DictReader(csv_file, delimiter=delimiter)
            headers = self._normalize_headers(reader.fieldnames, template_name)
            reader.fieldnames = headers
            self._validate_headers(
                template_name,
                headers,
                column_headers,
            )

            for row in reader:
                row_number = reader.line_num + skip_rows
                if not row or not any(
                    value and value.strip()
                    for value in row.values()
                    if isinstance(value, str)
                ):
                    continue
                try:
                    transaction = self._parse_row(
                        row,
                        row_number,
                        template_name,
                        account,
                        column_headers,
                        amount_columns,
                        currency,
                        date_format,
                        decimal_separator,
                        thousands_separator,
                        validate_account_identifier,
                    )
                except ValueError as error:
                    if not collect_errors:
                        raise
                    error_count += 1
                    if len(validation_errors) < 100:
                        error_message = str(error)
                        column_match = re.search(
                            r"column '(.+)'",
                            error_message,
                        )
                        validation_errors.append({
                            "row": row_number,
                            "message": error_message,
                            "column": (
                                column_match.group(1)
                                if column_match
                                else None
                            ),
                            "values": [row.get(header) or "" for header in headers],
                        })
                    continue
                transactions.append(transaction)
                if transaction.get("account_balance") is not None:
                    balance_candidates.append((
                        transaction["balance_as_of"],
                        len(transactions) - 1,
                        transaction["account_balance"],
                    ))

        if collect_errors:
            return {
                "error_count": error_count,
                "errors": validation_errors,
            }
        for transaction in transactions:
            transaction.pop("account_balance", None)
            transaction.pop("balance_as_of", None)
        if balance_candidates:
            latest_balance = max(
                balance_candidates,
                key=lambda candidate: (
                    candidate[0],
                    candidate[1],
                ),
            )
            balance_as_of, transaction_index, balance = latest_balance
            transactions[transaction_index]["account_balance"] = balance
            transactions[transaction_index]["balance_as_of"] = balance_as_of
        return transactions

    @staticmethod
    def _find_template(file_path, selected_template=None):
        templates = load_csv_templates()
        metadata_path = csv_metadata_path(file_path)
        metadata = {}
        if os.path.isfile(metadata_path):
            try:
                with open(metadata_path, "r", encoding="utf-8") as metadata_file:
                    metadata = json.load(metadata_file)
            except (OSError, json.JSONDecodeError) as error:
                raise ValueError(
                    f"Unable to read CSV import metadata for "
                    f"'{os.path.basename(file_path)}'"
                ) from error
            if not isinstance(metadata, dict):
                raise ValueError("CSV import metadata must be a JSON object")

        if selected_template is None:
            if metadata:
                selected_template = metadata.get("csv_template")
                if selected_template is not None and not isinstance(selected_template, str):
                    raise ValueError("CSV import metadata has no template name")

        if selected_template is not None:
            template = templates.get(selected_template)
            if not isinstance(template, dict):
                raise ValueError(
                    f"CSV template '{selected_template}' is not configured"
                )
            return selected_template, template, metadata

        filename = os.path.basename(file_path).casefold()
        matches = []

        for account in load_accounts():
            csv_import = account.csv_import
            if csv_import is None:
                continue
            pattern = csv_import.filename_pattern
            if not isinstance(pattern, str) or not pattern.strip():
                raise ValueError(
                    f"Account '{account.account_ref}' has an invalid "
                    "CSV filename_pattern"
                )
            if fnmatch.fnmatchcase(filename, pattern.casefold()):
                template = templates.get(csv_import.template)
                if not isinstance(template, dict):
                    raise ValueError(
                        f"CSV template '{csv_import.template}' configured for "
                        f"account '{account.account_ref}' is not configured"
                    )
                matches.append((csv_import.template, template))

        if len(matches) > 1:
            names = ", ".join(name for name, _ in matches)
            raise ValueError(
                f"Filename matches multiple CSV templates: {names}"
            )
        if matches:
            name, template = matches[0]
            return name, template, metadata

        raise ValueError(
            f"No CSV template matches filename '{os.path.basename(file_path)}'"
        )

    @staticmethod
    def _get_account(template_name, source_account_ref):
        matching_account_imports = [
            account
            for account in load_accounts()
            if (
                account.csv_import is not None
                and account.csv_import.template == template_name
            )
        ]

        if not matching_account_imports:
            raise ValueError(
                f"CSV template '{template_name}' is not configured for "
                "a single account"
            )
        if len(matching_account_imports) > 1:
            refs = ", ".join(
                account.account_ref for account in matching_account_imports
            )
            raise ValueError(
                f"CSV template '{template_name}' is configured for "
                f"multiple accounts: {refs}"
            )
        return matching_account_imports[0]

    @staticmethod
    def _get_amount_columns(template_name, amount_config):
        amount_column = amount_config.get("column")
        if not isinstance(amount_column, str) or not amount_column.strip():
            raise ValueError(
                f"CSV template '{template_name}' amount.column "
                "must be a non-empty string"
            )
        amount_column = amount_column.strip()
        positive_is = amount_config.get("positive_is")
        if (
            not isinstance(positive_is, str)
            or positive_is not in {"income", "expense"}
        ):
            raise ValueError(
                f"CSV template '{template_name}' amount.positive_is "
                "must be 'income' or 'expense'"
            )
        return {
            "column": amount_column,
            "positive_is": positive_is,
        }

    @staticmethod
    def _get_column_headers(template_name, columns, amount_columns):
        required = ("date", "description")
        result = {}
        for field in required:
            value = columns.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(
                    f"CSV template '{template_name}' requires columns.{field}"
                )
            result[field] = value.strip()

        account_column = columns.get("account")
        if account_column is not None and (
            not isinstance(account_column, str) or not account_column.strip()
        ):
            raise ValueError(
                f"CSV template '{template_name}' columns.account must be a "
                "non-empty string or null"
            )
        result["account"] = account_column.strip() if account_column else None
        balance_column = columns.get("balance")
        result["balance"] = (
            balance_column.strip()
            if isinstance(balance_column, str) and balance_column.strip()
            else None
        )

        result.update({
            key: value
            for key, value in amount_columns.items()
            if key.endswith("_column") or key == "column"
        })
        return result

    @staticmethod
    def _get_currency(template_name, currency):
        if (
            not isinstance(currency, str)
            or not re.fullmatch(r"[A-Za-z]{3}", currency.strip())
        ):
            raise ValueError(
                f"CSV template '{template_name}' requires a three-letter currency"
            )
        return currency.strip().upper()

    @staticmethod
    def _normalize_headers(headers, template_name):
        if not headers:
            raise ValueError(
                f"CSV template '{template_name}' could not find a header row"
            )
        normalized = [header.strip() if header else "" for header in headers]
        if len(set(normalized)) != len(normalized):
            raise ValueError(
                f"CSV template '{template_name}' has duplicate column headers"
            )
        return normalized

    @staticmethod
    def _validate_headers(template_name, headers, column_headers):
        required_headers = {
            value
            for key, value in column_headers.items()
            if key != "balance"
            if value is not None
        }
        missing = sorted(required_headers.difference(headers))
        if missing:
            raise ValueError(
                f"CSV template '{template_name}' is missing columns: "
                f"{', '.join(missing)}"
            )

    @staticmethod
    def _validate_number_separators(
        template_name,
        decimal_separator,
        thousands_separator,
    ):
        valid_separators = {".", ","}
        if (
            not isinstance(decimal_separator, str)
            or not isinstance(thousands_separator, str)
            or decimal_separator not in valid_separators
            or thousands_separator not in valid_separators | {""}
            or decimal_separator == thousands_separator
        ):
            raise ValueError(
                f"CSV template '{template_name}' has invalid number separators"
            )

    @staticmethod
    def _parse_decimal(
        value,
        template_name,
        row_number,
        column,
        decimal_separator,
        thousands_separator,
    ):
        raw_value = str(value or "").strip()
        if not raw_value:
            raise ValueError(
                f"CSV template '{template_name}' row {row_number} has no amount "
                f"in column '{column}'"
            )

        is_parenthesized = raw_value.startswith("(") and raw_value.endswith(")")
        normalized = re.sub(r"[^\d,.\-+]", "", raw_value)
        if thousands_separator:
            normalized = normalized.replace(thousands_separator, "")
        if decimal_separator != ".":
            normalized = normalized.replace(decimal_separator, ".")
        try:
            amount = Decimal(normalized)
        except InvalidOperation as error:
            raise ValueError(
                f"CSV template '{template_name}' row {row_number} has an invalid "
                f"amount in column '{column}'"
            ) from error
        if not amount.is_finite():
            raise ValueError(
                f"CSV template '{template_name}' row {row_number} has an invalid "
                f"amount in column '{column}'"
            )
        if is_parenthesized:
            amount = -abs(amount)
        return amount

    def _parse_row(
        self,
        row,
        row_number,
        template_name,
        account,
        column_headers,
        amount_columns,
        currency,
        date_format,
        decimal_separator,
        thousands_separator,
        validate_account_identifier,
    ):
        try:
            transaction_date = datetime.strptime(
                (row.get(column_headers["date"]) or "").strip(),
                date_format,
            )
        except ValueError as error:
            raise ValueError(
                f"CSV template '{template_name}' row {row_number} has an invalid "
                f"date in column '{column_headers['date']}'"
            ) from error

        description = (row.get(column_headers["description"]) or "").strip()
        if column_headers["account"]:
            csv_account_value = (
                row.get(column_headers["account"]) or ""
            ).strip()
            if not csv_account_value:
                raise ValueError(
                    f"CSV template '{template_name}' row {row_number} has no "
                    f"account identifier in column '{column_headers['account']}'"
                )
            if (
                validate_account_identifier
                and csv_account_value != account.account_id
            ):
                raise ValueError(
                    f"CSV template '{template_name}' row {row_number} has an "
                    "account identifier that does not match the configured account "
                    f"in column '{column_headers['account']}'"
                )
        amount = self._parse_decimal(
            row.get(amount_columns["column"]),
            template_name,
            row_number,
            amount_columns["column"],
            decimal_separator,
            thousands_separator,
        )
        balance = None
        balance_column = column_headers.get("balance")
        balance_value = (
            row.get(balance_column)
            if balance_column and balance_column in row
            else None
        )
        if balance_value and balance_value.strip():
            try:
                balance = self._parse_decimal(
                    balance_value,
                    template_name,
                    row_number,
                    balance_column,
                    decimal_separator,
                    thousands_separator,
                )
            except ValueError:
                logger.warning(
                    "Ignoring invalid optional CSV balance in template '%s' "
                    "row %s",
                    template_name,
                    row_number,
                )
        nature = amount_columns["positive_is"]
        if amount < 0:
            nature = "expense" if nature == "income" else "income"

        parsed_transaction = {
            "bank_id": account.bank_id,
            "account_id": account.account_id,
            "type": "credit" if nature == "income" else "debit",
            "date": transaction_date,
            "amount": amount,
            "description": description,
            "payee": None,
            "is_pending": False,
            "currency": currency,
        }
        if balance is not None:
            parsed_transaction["account_balance"] = balance
            parsed_transaction["balance_as_of"] = transaction_date.date()
        return parsed_transaction
