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
from core.models.transaction_db import Transaction
from sqlmodel import SQLModel, create_engine

DB_PATH = os.path.join(DATA_PATH, "sure-sync.db")
SQLITE_URL = f"sqlite:///{DB_PATH}"
engine = create_engine(SQLITE_URL)


def _as_utc_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def _migrate_legacy_account_table():
    with engine.connect() as connection:
        tables = set(inspect(connection).get_table_names())
        if "account" not in tables:
            return

        legacy_accounts = connection.execute(
            text(
                'SELECT id, sure_account_id, bank_name, account_id, '
                'account_name, bank_id, notes FROM "account"'
            )
        ).mappings().all()

    legacy_by_id = {}
    legacy_by_ref = {}
    conflicting_refs = set()
    for row in legacy_accounts:
        account = Account(
            sure_account_id=row["sure_account_id"],
            bank_name=row["bank_name"],
            account_id=row["account_id"],
            account_name=row["account_name"],
            bank_id=row["bank_id"],
            notes=row["notes"],
        )
        ref = account_ref(account.bank_id, account.account_id)
        legacy_by_id[row["id"]] = ref
        existing = legacy_by_ref.get(ref)
        if existing and existing != account:
            conflicting_refs.add(ref)
        else:
            legacy_by_ref[ref] = account

    config_initialized = config_is_initialized()
    configured_accounts = load_accounts() if config_initialized else []
    configured_refs = {
        account_ref(account.bank_id, account.account_id)
        for account in configured_accounts
    }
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
    if additions or (legacy_accounts and not config_initialized):
        save_accounts([*configured_accounts, *additions])

    with engine.begin() as connection:
        for model in (AccountSync, Transaction):
            table_name = model.__tablename__
            if table_name not in set(inspect(connection).get_table_names()):
                continue

            columns = {
                column["name"]
                for column in inspect(connection).get_columns(table_name)
            }
            if "account_ref" in columns:
                continue
            if "account_id" not in columns:
                raise RuntimeError(
                    f"Cannot migrate {table_name}: missing account_id column"
                )

            rows = connection.execute(
                text(f'SELECT * FROM "{table_name}"')
            ).mappings().all()
            migrated_rows = []
            for row in rows:
                ref = legacy_by_id.get(row["account_id"])
                if ref is None:
                    ref = f"legacy-account-id:{row['account_id']}"

                migrated_row = {
                    column.name: (
                        _as_utc_datetime(row[column.name])
                        if isinstance(row[column.name], str)
                        and column.name in {"created_at", "last_synced_at"}
                        else row[column.name]
                    )
                    for column in model.__table__.columns
                    if column.name != "account_ref" and column.name in row
                }
                migrated_row["account_ref"] = ref
                migrated_rows.append(migrated_row)

            legacy_table_name = f"__legacy_{table_name}"
            if legacy_table_name in set(inspect(connection).get_table_names()):
                raise RuntimeError(
                    f"Cannot migrate {table_name}: found unfinished legacy table"
                )

            connection.execute(
                text(
                    f'ALTER TABLE "{table_name}" '
                    f'RENAME TO "{legacy_table_name}"'
                )
            )
            model.__table__.create(connection)
            if migrated_rows:
                connection.execute(model.__table__.insert(), migrated_rows)
            connection.execute(text(f'DROP TABLE "{legacy_table_name}"'))

        connection.execute(text('DROP TABLE "account"'))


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