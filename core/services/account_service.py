from sqlmodel import Session, select
from core.db import engine
from core.models.account import Account
from core.models.account_sync import AccountSync
from core.account_config import account_ref, load_accounts, save_accounts
from datetime import datetime, timezone


class DuplicateAccountMapping(ValueError):
    pass


def create_account(account: Account) -> bool:
    accounts = load_accounts()
    new_ref = account_ref(account.bank_id, account.account_id)
    if any(account_ref(existing.bank_id, existing.account_id) == new_ref for existing in accounts):
        raise DuplicateAccountMapping(f"Account mapping '{new_ref}' already exists")

    save_accounts([*accounts, account])
    return True

def get_accounts():
    return load_accounts()

def get_account_by_ref(ref: str) -> Account | None:
    for account in load_accounts():
        if account_ref(account.bank_id, account.account_id) == ref:
            return account
    return None

def update_account(ref: str, updated_data: Account) -> bool:
    accounts = load_accounts()
    index = next(
        (
            index
            for index, account in enumerate(accounts)
            if account_ref(account.bank_id, account.account_id) == ref
        ),
        None,
    )
    if index is None:
        return False

    if "csv_template" not in updated_data.model_fields_set:
        updated_data = updated_data.model_copy(
            update={"csv_template": accounts[index].csv_template}
        )

    updated_ref = account_ref(updated_data.bank_id, updated_data.account_id)
    if any(
        account_ref(account.bank_id, account.account_id) == updated_ref
        for item_index, account in enumerate(accounts)
        if item_index != index
    ):
        raise DuplicateAccountMapping(
            f"Account mapping '{updated_ref}' already exists"
        )

    accounts[index] = updated_data
    save_accounts(accounts)
    return True

def delete_account(ref: str) -> bool:
    accounts = load_accounts()
    remaining = [
        account
        for account in accounts
        if account_ref(account.bank_id, account.account_id) != ref
    ]
    if len(remaining) == len(accounts):
        return False

    save_accounts(remaining)
    return True

def upsert_account_sync(account_ref_value: str):
    with Session(engine) as session:
        statement = select(AccountSync).where(
            AccountSync.account_ref == account_ref_value
        )
        account_sync = session.execute(statement).scalar_one_or_none()

        if not account_sync:
            account_sync = AccountSync(account_ref=account_ref_value)

        account_sync.last_synced_at = datetime.now(timezone.utc)
        session.add(account_sync)
        session.commit()
        session.refresh(account_sync)

        return account_sync

def get_account_sync():
    with Session(engine) as session:
        statement = select(AccountSync)
        results = session.exec(statement)
        return results.all()