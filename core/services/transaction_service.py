from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from core.db import engine
from core.models.transaction_db import Transaction as TransactionDb


def store_imported_transaction(
    *,
    account_ref,
    source_format,
    source_transaction_id,
    fingerprint,
    date,
    description,
    amount,
    currency,
    payee,
    is_pending,
    delivery_mode,
):
    with Session(engine) as session:
        statement = select(TransactionDb).where(
            TransactionDb.account_ref == account_ref,
            (
                TransactionDb.source_transaction_id == source_transaction_id
                if source_transaction_id
                else TransactionDb.fingerprint == fingerprint
            ),
        )
        existing = session.exec(statement).first()
        if existing:
            if existing.is_pending and not is_pending:
                existing.date = date
                existing.description = description
                existing.amount = str(Decimal(str(amount)))
                existing.currency = currency
                existing.payee = payee
                existing.is_pending = False
                session.add(existing)
                session.commit()
                session.refresh(existing)
            return existing, False

        transaction = TransactionDb(
            account_ref=account_ref,
            source_format=source_format,
            source_transaction_id=source_transaction_id,
            fingerprint=fingerprint,
            date=date,
            description=description,
            amount=str(Decimal(str(amount))),
            currency=currency,
            payee=payee,
            is_pending=is_pending,
            delivery_mode=delivery_mode,
            delivery_status=(
                "pending" if delivery_mode == "push" else None
            ),
        )
        session.add(transaction)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            statement = select(TransactionDb).where(
                TransactionDb.account_ref == account_ref,
                (
                    TransactionDb.source_transaction_id
                    == source_transaction_id
                    if source_transaction_id
                    else TransactionDb.fingerprint == fingerprint
                ),
            )
            existing = session.exec(statement).first()
            if existing:
                return existing, False
            raise
        session.refresh(transaction)
        return transaction, True


def update_delivery_result(
    transaction_id,
    status,
    message=None,
    external_id=None,
):
    with Session(engine) as session:
        transaction = session.get(TransactionDb, transaction_id)
        if transaction is None:
            raise ValueError(f"Unknown transaction id: {transaction_id}")
        transaction.delivery_status = status
        transaction.message = message
        transaction.external_id = external_id
        transaction.last_attempt_at = datetime.now(timezone.utc)
        session.add(transaction)
        session.commit()
        session.refresh(transaction)
        return transaction


def mark_transactions_attempted(transaction_ids):
    if not transaction_ids:
        return
    with Session(engine) as session:
        transactions = session.exec(
            select(TransactionDb).where(
                TransactionDb.id.in_(transaction_ids)
            )
        ).all()
        now = datetime.now(timezone.utc)
        for transaction in transactions:
            transaction.last_attempt_at = now
            session.add(transaction)
        session.commit()


def get_claimed_external_ids(account_ref):
    with Session(engine) as session:
        statement = select(TransactionDb.external_id).where(
            TransactionDb.account_ref == account_ref,
            TransactionDb.external_id.is_not(None),
        )
        return {
            str(external_id)
            for external_id in session.exec(statement).all()
            if external_id
        }


def get_simplefin_transactions(
    account_ref,
    start_date=None,
    end_date=None,
):
    with Session(engine) as session:
        statement = select(TransactionDb).where(
            TransactionDb.account_ref == account_ref,
            TransactionDb.delivery_mode == "simplefin",
        )
        if start_date:
            statement = statement.where(TransactionDb.date >= start_date)
        if end_date:
            statement = statement.where(TransactionDb.date < end_date)
        statement = statement.order_by(
            TransactionDb.date.asc(),
            TransactionDb.id.asc(),
        )
        return session.exec(statement).all()


def get_all_transactions(start_date=None, end_date=None):
    with Session(engine) as session:
        statement = select(TransactionDb)
        if start_date:
            statement = statement.where(TransactionDb.created_at > parse_dt(start_date))
        if end_date:
            statement = statement.where(TransactionDb.created_at <= parse_dt(end_date))

        statement = statement.order_by(TransactionDb.created_at.asc())
        
        return session.exec(statement).all()


def get_transactions_page(
    *,
    search_query="",
    matching_account_refs=None,
    page=1,
    page_size=25,
):
    filters = []
    if search_query:
        escaped_query = (
            search_query.replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )
        pattern = f"%{escaped_query}%"
        search_fields = [
            TransactionDb.account_ref,
            TransactionDb.amount,
            TransactionDb.currency,
            TransactionDb.date,
            TransactionDb.description,
            TransactionDb.delivery_mode,
            TransactionDb.delivery_status,
            TransactionDb.external_id,
            TransactionDb.fingerprint,
            TransactionDb.message,
            TransactionDb.payee,
            TransactionDb.source_format,
            TransactionDb.source_transaction_id,
        ]
        search_conditions = [
            field.ilike(pattern, escape="\\")
            for field in search_fields
        ]
        amount_query = "".join(
            character
            for character in search_query
            if character in "0123456789.+-"
        )
        if amount_query and amount_query != search_query:
            search_conditions.append(
                TransactionDb.amount.ilike(f"%{amount_query}%")
            )
        if matching_account_refs:
            search_conditions.append(
                TransactionDb.account_ref.in_(matching_account_refs)
            )
        filters.append(or_(*search_conditions))

    page_size = max(1, page_size)
    page = max(1, page)
    with Session(engine) as session:
        count_statement = (
            select(func.count())
            .select_from(TransactionDb)
            .where(*filters)
        )
        total_count = session.exec(count_statement).one()
        total_pages = max(1, (total_count + page_size - 1) // page_size)
        page = min(page, total_pages)

        statement = (
            select(TransactionDb)
            .where(*filters)
            .order_by(
                TransactionDb.created_at.desc(),
                TransactionDb.id.desc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        transactions = session.exec(statement).all()
        return transactions, total_count, page, total_pages


def get_transactions_updated_since(since):
    with Session(engine) as session:
        statement = (
            select(TransactionDb)
            .where(
                or_(
                    TransactionDb.created_at >= since,
                    TransactionDb.last_attempt_at >= since,
                )
            )
            .order_by(
                TransactionDb.created_at.asc(),
                TransactionDb.id.asc(),
            )
        )
        return session.exec(statement).all()


def parse_dt(value: str):
    return datetime.fromisoformat(value)