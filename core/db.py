import os
from datetime import datetime, timezone
from sqlalchemy import inspect, text
from core.config import DATA_PATH
from core.account_config import (
    account_ref,
    config_is_initialized,
    load_accounts,
    save_accounts,
)
from core.models.account import Account
from core.models.account_sync import AccountSync
from core.models.account_balance import AccountBalance
from core.models.transaction_db import Transaction
from core.helpers.transaction_fingerprint import (
    signed_amount,
    transaction_fingerprint,
)
from sqlmodel import SQLModel, create_engine

DB_PATH = os.path.join(DATA_PATH, "sure-sync.db")
SQLITE_URL = f"sqlite:///{DB_PATH}"
engine = create_engine(SQLITE_URL)


def _as_utc_datetime(value: str | datetime | None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def _migrate_legacy_account_table():
    with engine.connect() as connection:
        tables = set(inspect(connection).get_table_names())
        legacy_accounts = (
            connection.execute(
                text(
                    'SELECT id, sure_account_id, bank_name, account_id, '
                    'account_name, bank_id, notes FROM "account"'
                )
            ).mappings().all()
            if "account" in tables
            else []
        )

    if legacy_accounts:
        config_initialized = config_is_initialized()
        configured_accounts = load_accounts() if config_initialized else []
        configured_refs = {
            account_ref(account.bank_id, account.account_id)
            for account in configured_accounts
        }

    legacy_by_id = {}
    legacy_by_ref = {}
    conflicting_refs = set()
    for row in legacy_accounts:
        ref = account_ref(row["bank_id"], row["account_id"])
        legacy_by_id[row["id"]] = ref
        account = Account(
            sure_account_id=row["sure_account_id"],
            bank_name=row["bank_name"],
            account_id=row["account_id"],
            account_name=row["account_name"],
            bank_id=row["bank_id"],
            notes=row["notes"],
        )
        existing = legacy_by_ref.get(ref)
        if existing is not None and existing != account:
            conflicting_refs.add(ref)
        else:
            legacy_by_ref[ref] = account

    if legacy_accounts:
        unresolved_conflicts = conflicting_refs - configured_refs
        if unresolved_conflicts:
            refs = ", ".join(sorted(unresolved_conflicts))
            raise RuntimeError(
                "Cannot migrate duplicate legacy account mappings without an "
                f"explicit config.yml choice: {refs}"
            )

        additions = [
            account
            for ref, account in legacy_by_ref.items()
            if ref not in configured_refs
        ]
        if additions or not config_initialized:
            save_accounts([*configured_accounts, *additions])

    with engine.begin() as connection:
        tables = set(inspect(connection).get_table_names())
        _migrate_account_sync_table(connection, tables, legacy_by_id)
        tables = set(inspect(connection).get_table_names())
        _migrate_transactions_table(connection, tables, legacy_by_id)
        if "account" in tables:
            connection.execute(text('DROP TABLE "account"'))


def _legacy_account_ref(row, legacy_by_id):
    if row.get("account_ref") is not None:
        return row["account_ref"]
    account_id = row.get("account_id")
    if account_id is None:
        raise RuntimeError("Cannot migrate history row without an account reference")
    return legacy_by_id.get(
        account_id,
        f"legacy-account-id:{account_id}",
    )


def _replace_table(connection, old_name, model, migrated_rows):
    tables = set(inspect(connection).get_table_names())
    target_name = model.__tablename__
    legacy_table_name = f"__legacy_{old_name}"
    if legacy_table_name in tables:
        raise RuntimeError(
            f"Cannot migrate {old_name}: found unfinished legacy table"
        )
    if target_name != old_name and target_name in tables:
        raise RuntimeError(
            f"Cannot migrate {old_name}: target table {target_name} already exists"
        )
    connection.execute(
        text(f'ALTER TABLE "{old_name}" RENAME TO "{legacy_table_name}"')
    )
    model.__table__.create(connection)
    if migrated_rows:
        connection.execute(model.__table__.insert(), migrated_rows)
    connection.execute(text(f'DROP TABLE "{legacy_table_name}"'))


def _migrate_account_sync_table(connection, tables, legacy_by_id):
    candidates = [
        table_name
        for table_name in ("account_sync", "accountsync")
        if table_name in tables
    ]
    if not candidates:
        return
    if len(candidates) > 1:
        columns = {
            column["name"]
            for column in inspect(connection).get_columns("account_sync")
        }
        expected = {"id", "account_ref", "last_synced_at", "created_at"}
        if not expected <= columns:
            raise RuntimeError(
                "Cannot merge accountsync: account_sync has an incompatible schema"
            )
        _merge_account_sync_rows(connection, legacy_by_id)
        connection.execute(text('DROP TABLE "accountsync"'))
        return

    table_name = candidates[0]
    columns = {
        column["name"]
        for column in inspect(connection).get_columns(table_name)
    }
    expected = {"id", "account_ref", "last_synced_at", "created_at"}
    if table_name == "account_sync" and expected <= columns:
        return

    rows = connection.execute(
        text(f'SELECT * FROM "{table_name}"')
    ).mappings().all()
    migrated_rows = []
    for row in rows:
        migrated_rows.append({
            "id": row.get("id"),
            "account_ref": _legacy_account_ref(row, legacy_by_id),
            "last_synced_at": _as_utc_datetime(row["last_synced_at"]),
            "created_at": _as_utc_datetime(row["created_at"]),
        })
    _replace_table(connection, table_name, AccountSync, migrated_rows)


def _merge_account_sync_rows(connection, legacy_by_id):
    legacy_rows = connection.execute(
        text('SELECT * FROM "accountsync"')
    ).mappings().all()
    latest_by_ref = {}
    for row in legacy_rows:
        ref = _legacy_account_ref(row, legacy_by_id)
        last_synced_at = _as_utc_datetime(row["last_synced_at"])
        created_at = _as_utc_datetime(row["created_at"])
        current = latest_by_ref.get(ref)
        if current is None:
            latest_by_ref[ref] = (last_synced_at, created_at)
        else:
            latest_by_ref[ref] = (
                max(current[0], last_synced_at),
                min(current[1], created_at),
            )

    for ref, (last_synced_at, created_at) in latest_by_ref.items():
        existing = connection.execute(
            text(
                'SELECT id, last_synced_at, created_at FROM "account_sync" '
                "WHERE account_ref = :account_ref ORDER BY last_synced_at DESC "
                "LIMIT 1"
            ),
            {"account_ref": ref},
        ).mappings().first()
        if existing is None:
            connection.execute(
                text(
                    'INSERT INTO "account_sync" '
                    "(account_ref, last_synced_at, created_at) "
                    "VALUES (:account_ref, :last_synced_at, :created_at)"
                ),
                {
                    "account_ref": ref,
                    "last_synced_at": last_synced_at,
                    "created_at": created_at,
                },
            )
            continue

        updated_last_synced_at = max(
            _as_utc_datetime(existing["last_synced_at"]),
            last_synced_at,
        )
        updated_created_at = min(
            _as_utc_datetime(existing["created_at"]),
            created_at,
        )
        connection.execute(
            text(
                'UPDATE "account_sync" SET last_synced_at = :last_synced_at, '
                "created_at = :created_at WHERE account_ref = :account_ref"
            ),
            {
                "account_ref": ref,
                "last_synced_at": updated_last_synced_at,
                "created_at": updated_created_at,
            },
        )


def _migrate_transactions_table(connection, tables, legacy_by_id):
    candidates = [
        table_name
        for table_name in ("transactions", "transaction")
        if table_name in tables
    ]
    if not candidates:
        return
    if len(candidates) > 1:
        columns = {
            column["name"]
            for column in inspect(connection).get_columns("transactions")
        }
        expected = {
            "id",
            "account_ref",
            "source_format",
            "source_transaction_id",
            "fingerprint",
            "date",
            "description",
            "amount",
            "currency",
            "payee",
            "is_pending",
            "delivery_mode",
            "delivery_status",
            "external_id",
            "message",
            "created_at",
            "last_attempt_at",
        }
        if not expected <= columns:
            raise RuntimeError(
                "Cannot merge transaction: transactions has an incompatible schema"
            )
        legacy_rows = connection.execute(
            text('SELECT * FROM "transaction" ORDER BY id')
        ).mappings().all()
        for row in _convert_legacy_transactions(legacy_rows, legacy_by_id):
            _merge_transaction_row(connection, row)
        connection.execute(text('DROP TABLE "transaction"'))
        return

    table_name = candidates[0]
    columns = {
        column["name"]
        for column in inspect(connection).get_columns(table_name)
    }
    expected = {
        "id",
        "account_ref",
        "source_format",
        "source_transaction_id",
        "fingerprint",
        "date",
        "description",
        "amount",
        "currency",
        "payee",
        "is_pending",
        "delivery_mode",
        "delivery_status",
        "external_id",
        "message",
        "created_at",
        "last_attempt_at",
    }
    if table_name == "transactions" and expected <= columns:
        return

    rows = connection.execute(
        text(f'SELECT * FROM "{table_name}" ORDER BY id')
    ).mappings().all()
    migrated_rows = _convert_legacy_transactions(rows, legacy_by_id)
    _replace_table(connection, table_name, Transaction, migrated_rows)


def _convert_legacy_transactions(rows, legacy_by_id):
    migrated_rows = []
    occurrences = {}
    for row in rows:
        ref = _legacy_account_ref(row, legacy_by_id)
        old_nature = row.get("nature", "expense")
        amount = signed_amount(row.get("amount", "0"), old_nature)
        transaction_date = str(row.get("date") or "")[:10]
        description = row.get("description") or ""
        currency = row.get("currency") or ""
        payee = row.get("payee")
        base_fingerprint = transaction_fingerprint(
            account_ref=ref,
            transaction_date=transaction_date,
            amount=amount,
            currency=currency,
            description=description,
            payee=payee,
        )
        occurrence_key = (ref, base_fingerprint)
        occurrence = occurrences.get(occurrence_key, 0) + 1
        occurrences[occurrence_key] = occurrence
        created_at = _as_utc_datetime(row["created_at"])
        transaction_id = row.get("source_transaction_id")
        fingerprint = transaction_fingerprint(
            account_ref=ref,
            transaction_date=transaction_date,
            amount=amount,
            currency=currency,
            description=description,
            payee=payee,
            occurrence=occurrence,
            source_transaction_id=transaction_id,
        )
        is_duplicate = bool(row.get("is_duplicate", False))
        is_successful = bool(row.get("is_successful", True))
        delivery_status = (
            row.get("delivery_status")
            or (
                "duplicate"
                if is_duplicate
                else "sent" if is_successful else "failed"
            )
        )
        migrated_rows.append({
            "id": row.get("id"),
            "account_ref": ref,
            "source_format": row.get("source_format") or "legacy",
            "source_transaction_id": transaction_id,
            "fingerprint": row.get("fingerprint") or fingerprint,
            "date": transaction_date,
            "description": description,
            "amount": amount,
            "currency": currency,
            "payee": payee,
            "is_pending": bool(row.get("is_pending", False)),
            "delivery_mode": row.get("delivery_mode") or "push",
            "delivery_status": delivery_status,
            "external_id": row.get("external_id"),
            "message": row.get("message"),
            "created_at": created_at,
            "last_attempt_at": (
                _as_utc_datetime(row["last_attempt_at"])
                if row.get("last_attempt_at")
                else created_at
            ),
        })
    return migrated_rows


def _merge_transaction_row(connection, row):
    existing = connection.execute(
        text(
            'SELECT id, delivery_status FROM "transactions" '
            "WHERE account_ref = :account_ref AND "
            "(fingerprint = :fingerprint OR "
            "(:source_transaction_id IS NOT NULL AND "
            "source_transaction_id = :source_transaction_id)) LIMIT 1"
        ),
        {
            "account_ref": row["account_ref"],
            "fingerprint": row["fingerprint"],
            "source_transaction_id": row["source_transaction_id"],
        },
    ).mappings().first()
    if existing is not None:
        if (
            existing["delivery_status"] == "pending"
            and row["delivery_status"] in {"sent", "duplicate"}
        ):
            connection.execute(
                text(
                    'UPDATE "transactions" SET delivery_status = :status, '
                    "message = :message, external_id = :external_id, "
                    "last_attempt_at = :last_attempt_at WHERE id = :id"
                ),
                {
                    "id": existing["id"],
                    "status": row["delivery_status"],
                    "message": row["message"],
                    "external_id": row["external_id"],
                    "last_attempt_at": row["last_attempt_at"],
                },
            )
        return

    values = {key: value for key, value in row.items() if key != "id"}
    connection.execute(Transaction.__table__.insert().values(**values))


def init_db():
    directory = os.path.dirname(DB_PATH)
    if not os.path.exists(directory):
        os.makedirs(directory, exist_ok=True)

    if os.name == "nt":
        _migrate_legacy_account_table()
        SQLModel.metadata.create_all(engine)
        return

    if os.path.exists(DB_PATH):
        os.chmod(DB_PATH, 0o600)

    previous_umask = os.umask(0o177)
    try:
        _migrate_legacy_account_table()
        SQLModel.metadata.create_all(engine)
    finally:
        os.umask(previous_umask)

    if os.path.exists(DB_PATH):
        os.chmod(DB_PATH, 0o600)