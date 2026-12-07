from datetime import datetime


def mask_identifier(value: str | int | None) -> str:
    if value is None or value == "":
        return ""
    value = str(value)
    if len(value) <= 4:
        return "xxx"
    return f"xxx{value[-4:]}"


def mask_account_ref(
    bank_id: str | int | None,
    account_id: str | int | None,
) -> str:
    return f"{mask_identifier(bank_id)}:{mask_identifier(account_id)}"


def log(msg):
    print(f"{datetime.now().isoformat(timespec='seconds')} | {msg}", flush=True)