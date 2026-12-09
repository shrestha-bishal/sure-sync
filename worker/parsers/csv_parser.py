import csv
import fnmatch
import json
import os
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

from core.account_config import account_ref, load_accounts, load_csv_templates


def csv_metadata_path(file_path):
    directory = os.path.dirname(file_path)
    filename = os.path.basename(file_path)
    return os.path.join(directory, f".{filename}.csv-import.json")


class CsvParser:
    def parse(self, file_path, template_name=None):
        template_name, template = self._find_template(file_path, template_name)
        delimiter = template.get("delimiter", ",")
        encoding = template.get("encoding", "utf-8-sig")
        skip_rows = template.get("skip_rows", 0)
        date_format = template.get("date_format")
        currency_default = template.get("currency")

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
        if currency_default is not None and not isinstance(currency_default, str):
            raise ValueError(
                f"CSV template '{template_name}' currency must be a string"
            )
        currency_default = currency_default.strip() if currency_default else None
        if not column_headers.get("currency") and not currency_default:
            raise ValueError(
                f"CSV template '{template_name}' requires a currency column or default"
            )
        account_mappings = self._get_account_mappings(
            template_name,
            columns,
            template.get("account_mappings"),
        )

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
                transactions.append(
                    self._parse_row(
                        row,
                        row_number,
                        template_name,
                        account_mappings,
                        column_headers,
                        amount_columns,
                        date_format,
                        currency_default,
                        decimal_separator,
                        thousands_separator,
                    )
                )

        return transactions

    @staticmethod
    def _find_template(file_path, selected_template=None):
        templates = load_csv_templates()
        if selected_template is None:
            metadata_path = csv_metadata_path(file_path)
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
                selected_template = metadata.get("csv_template")
                if not isinstance(selected_template, str):
                    raise ValueError("CSV import metadata has no template name")

        if selected_template is not None:
            template = templates.get(selected_template)
            if not isinstance(template, dict):
                raise ValueError(
                    f"CSV template '{selected_template}' is not configured"
                )
            return selected_template, template

        filename = os.path.basename(file_path).casefold()
        matches = []
        for name, template in templates.items():
            if not isinstance(name, str) or not isinstance(template, dict):
                raise ValueError("Each CSV template must be a named YAML mapping")
            pattern = template.get("filename_pattern")
            if pattern is None:
                continue
            if not isinstance(pattern, str) or not pattern:
                raise ValueError(
                    f"CSV template '{name}' requires a filename_pattern"
                )
            if fnmatch.fnmatchcase(filename, pattern.casefold()):
                matches.append((name, template))

        if not matches:
            raise ValueError(
                f"No CSV template matches filename '{os.path.basename(file_path)}'"
            )
        if len(matches) > 1:
            names = ", ".join(name for name, _ in matches)
            raise ValueError(
                f"Filename matches multiple CSV templates: {names}"
            )
        return matches[0]

    @staticmethod
    def _get_account_mappings(template_name, columns, mappings):
        account_column = columns.get("account")
        if not isinstance(account_column, str) or not account_column.strip():
            raise ValueError(
                f"CSV template '{template_name}' requires columns.account"
            )
        if not isinstance(mappings, dict) or not mappings:
            raise ValueError(
                f"CSV template '{template_name}' requires account_mappings"
            )

        accounts_by_ref = {
            account_ref(account.bank_id, account.account_id): account
            for account in load_accounts()
        }
        account_mappings = {}
        for csv_value, source_account_ref in mappings.items():
            if not isinstance(csv_value, str) or not csv_value.strip():
                raise ValueError(
                    f"CSV template '{template_name}' account mapping values "
                    "must be non-empty strings"
                )
            if not isinstance(source_account_ref, str):
                raise ValueError(
                    f"CSV template '{template_name}' account mappings must "
                    "reference configured accounts"
                )
            account = accounts_by_ref.get(source_account_ref)
            if account is None:
                raise ValueError(
                    f"CSV template '{template_name}' references an unknown "
                    "configured account"
                )
            account_mappings[csv_value.strip()] = account
        return account_mappings

    @staticmethod
    def _get_amount_columns(template_name, amount_config):
        amount_column = amount_config.get("column")
        debit_column = amount_config.get("debit_column")
        credit_column = amount_config.get("credit_column")

        for key, value in (
            ("column", amount_column),
            ("debit_column", debit_column),
            ("credit_column", credit_column),
        ):
            if value is not None and (
                not isinstance(value, str) or not value.strip()
            ):
                raise ValueError(
                    f"CSV template '{template_name}' amount.{key} "
                    "must be a non-empty string"
                )
        amount_column = amount_column.strip() if amount_column else None
        debit_column = debit_column.strip() if debit_column else None
        credit_column = credit_column.strip() if credit_column else None

        if amount_column:
            if debit_column or credit_column:
                raise ValueError(
                    f"CSV template '{template_name}' must use either an amount "
                    "column or debit/credit columns"
                )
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

        if debit_column and credit_column:
            return {
                "debit_column": debit_column,
                "credit_column": credit_column,
            }
        raise ValueError(
            f"CSV template '{template_name}' requires amount.column with "
            "positive_is, or both debit_column and credit_column"
        )

    @staticmethod
    def _get_column_headers(template_name, columns, amount_columns):
        required = ("date", "description", "account")
        result = {}
        for field in required:
            value = columns.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(
                    f"CSV template '{template_name}' requires columns.{field}"
                )
            result[field] = value.strip()

        for field in ("currency", "id"):
            value = columns.get(field)
            if value is not None and (
                not isinstance(value, str) or not value.strip()
            ):
                raise ValueError(
                    f"CSV template '{template_name}' columns.{field} "
                    "must be a non-empty string or null"
                )
            result[field] = value.strip() if value else None

        result.update({
            key: value
            for key, value in amount_columns.items()
            if key.endswith("_column") or key == "column"
        })
        return result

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
            for value in column_headers.values()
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
        account_mappings,
        column_headers,
        amount_columns,
        date_format,
        currency_default,
        decimal_separator,
        thousands_separator,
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
        csv_account_value = (
            row.get(column_headers["account"]) or ""
        ).strip()
        account = account_mappings.get(csv_account_value)
        if account is None:
            raise ValueError(
                f"CSV template '{template_name}' row {row_number} has an "
                "unmapped account value"
            )
        transaction_id = (
            (row.get(column_headers["id"]) or "").strip()
            if column_headers["id"]
            else None
        )
        currency_header = column_headers["currency"]
        currency = (
            (row.get(currency_header) or "").strip()
            if currency_header
            else ""
        ) or currency_default
        if not currency:
            raise ValueError(
                f"CSV template '{template_name}' row {row_number} has no currency"
            )

        if "column" in amount_columns:
            amount = self._parse_decimal(
                row.get(amount_columns["column"]),
                template_name,
                row_number,
                amount_columns["column"],
                decimal_separator,
                thousands_separator,
            )
            nature = amount_columns["positive_is"]
            if amount < 0:
                nature = "expense" if nature == "income" else "income"
        else:
            debit_value = (row.get(amount_columns["debit_column"]) or "").strip()
            credit_value = (row.get(amount_columns["credit_column"]) or "").strip()
            if debit_value and credit_value:
                raise ValueError(
                    f"CSV template '{template_name}' row {row_number} has both "
                    "debit and credit amounts"
                )
            if not debit_value and not credit_value:
                raise ValueError(
                    f"CSV template '{template_name}' row {row_number} has no "
                    "debit or credit amount"
                )
            if debit_value:
                amount = -abs(self._parse_decimal(
                    debit_value,
                    template_name,
                    row_number,
                    amount_columns["debit_column"],
                    decimal_separator,
                    thousands_separator,
                ))
                nature = "expense"
            else:
                amount = abs(self._parse_decimal(
                    credit_value,
                    template_name,
                    row_number,
                    amount_columns["credit_column"],
                    decimal_separator,
                    thousands_separator,
                ))
                nature = "income"

        return {
            "bank_id": account.bank_id,
            "account_id": account.account_id,
            "transaction_id": transaction_id,
            "type": "credit" if nature == "income" else "debit",
            "date": transaction_date,
            "amount": amount,
            "description": description,
            "payee": None,
            "currency": str(currency).upper(),
        }
