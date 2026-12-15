import io
import re

from ofxparse import OfxParser as OfxLibParser


_LEDGER_BALANCE_BLOCK = re.compile(
    rb"(?is)<LEDGERBAL\b[^>]*>.*?"
    rb"(?:</LEDGERBAL\s*>|(?=<AVAILBAL\b)|(?=</STMTRS\s*>))"
)


class OfxParser:
    def parse(self, file_path):
        try:
            with open(file_path, "rb") as source_file:
                ofx = OfxLibParser.parse(source_file)
        except Exception as original_error:
            try:
                with open(file_path, "rb") as source_file:
                    contents = source_file.read()
            except OSError:
                raise original_error
            contents, removed_blocks = _LEDGER_BALANCE_BLOCK.subn(
                b"",
                contents,
            )
            if not removed_blocks:
                raise original_error
            try:
                ofx = OfxLibParser.parse(io.BytesIO(contents))
            except Exception:
                raise original_error

        data = []
        for account in ofx.accounts:
            statement = account.statement
            balance_saved = False
            for transaction in account.statement.transactions:
                parsed_transaction = {
                    "bank_id":account.routing_number,
                    "account_id": account.account_id,
                    "transaction_id": transaction.id,
                    "type": transaction.type,
                    "date": transaction.date,
                    "amount": transaction.amount,
                    "description": transaction.memo,
                    "payee": getattr(transaction, "payee", None),
                    "is_pending": (
                        str(getattr(transaction, "status", "")).lower()
                        == "pending"
                    ),
                    "currency": account.statement.currency
                }
                balance = getattr(statement, "balance", None)
                balance_date = getattr(statement, "balance_date", None)
                if (
                    not balance_saved
                    and balance is not None
                    and balance_date is not None
                ):
                    parsed_transaction["account_balance"] = balance
                    parsed_transaction["balance_as_of"] = balance_date
                    balance_saved = True
                data.append(parsed_transaction)
        return data