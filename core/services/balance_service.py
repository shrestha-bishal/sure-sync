from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from core.account_config import load_accounts
from core.db import engine
from core.models.account import OpeningBalance
from core.models.account_balance import AccountBalance
from core.models.transaction_db import Transaction


@dataclass(frozen=True)
class Balance:
    amount: Decimal | None
    as_of: date | None
    source: str


def save_bank_balance(account_ref, amount, as_of):
    amount = Decimal(str(amount))
    if not amount.is_finite():
        raise ValueError("Bank balance amount must be finite")
    if isinstance(as_of, datetime):
        as_of = as_of.date()
    elif isinstance(as_of, str):
        as_of = date.fromisoformat(as_of[:10])
    if not isinstance(as_of, date):
        raise ValueError("Bank balance date is required")

    with Session(engine) as session:
        existing = session.exec(
            select(AccountBalance).where(
                AccountBalance.account_ref == account_ref
            )
        ).first()
        if existing:
            if as_of < existing.as_of:
                return False
            existing.amount = format(amount, "f")
            existing.as_of = as_of
            existing.updated_at = datetime.now(timezone.utc)
            session.add(existing)
            session.commit()
            return True

        session.add(AccountBalance(
            account_ref=account_ref,
            amount=format(amount, "f"),
            as_of=as_of,
        ))
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            return save_bank_balance(account_ref, amount, as_of)
        return True


def has_bank_reported_balance(account_ref: str) -> bool:
    with Session(engine) as session:
        return session.get(AccountBalance, account_ref) is not None


def get_balance(account_ref):
    with Session(engine) as session:
        bank_balance = session.exec(
            select(AccountBalance).where(
                AccountBalance.account_ref == account_ref
            )
        ).first()
        if bank_balance:
            later_transactions = session.exec(
                select(Transaction).where(
                    Transaction.account_ref == account_ref,
                    Transaction.date > bank_balance.as_of.isoformat(),
                    Transaction.is_pending.is_(False),
                )
            ).all()
            if later_transactions:
                amount = Decimal(bank_balance.amount) + sum(
                    (
                        Decimal(transaction.amount)
                        for transaction in later_transactions
                    ),
                    Decimal("0"),
                )
                latest_date = max(
                    date.fromisoformat(transaction.date[:10])
                    for transaction in later_transactions
                )
                return Balance(
                    amount=amount,
                    as_of=latest_date,
                    source="estimated",
                )
            return Balance(
                amount=Decimal(bank_balance.amount),
                as_of=bank_balance.as_of,
                source="bank",
            )

        account = next(
            (
                account
                for account in load_accounts()
                if account.account_ref == account_ref
            ),
            None,
        )
        opening_balance = (
            account.opening_balance
            if account is not None
            else None
        )
        if not isinstance(opening_balance, OpeningBalance):
            return Balance(amount=None, as_of=None, source="unknown")

        transactions = session.exec(
            select(Transaction).where(
                Transaction.account_ref == account_ref,
                Transaction.date > opening_balance.date.isoformat(),
                Transaction.is_pending.is_(False),
            )
        ).all()
        amount = opening_balance.amount + sum(
            (Decimal(transaction.amount) for transaction in transactions),
            Decimal("0"),
        )
        latest_date = max(
            (date.fromisoformat(transaction.date[:10]) for transaction in transactions),
            default=opening_balance.date,
        )
        return Balance(
            amount=amount,
            as_of=latest_date,
            source="estimated",
        )
