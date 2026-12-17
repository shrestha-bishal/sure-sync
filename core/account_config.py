import errno
import os
import tempfile
from contextlib import contextmanager

import yaml

from core.config import CONFIG_PATH
from core.models.account import Account, account_ref


@contextmanager
def _file_lock(file_obj, exclusive: bool):
    try:
        import fcntl
    except ImportError:
        import msvcrt

        file_obj.seek(0)
        lock_mode = msvcrt.LK_LOCK if exclusive else msvcrt.LK_RLCK
        msvcrt.locking(file_obj.fileno(), lock_mode, 1)
        try:
            yield
        finally:
            file_obj.seek(0)
            msvcrt.locking(file_obj.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        lock_mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
        fcntl.flock(file_obj.fileno(), lock_mode)
        try:
            yield
        finally:
            fcntl.flock(file_obj.fileno(), fcntl.LOCK_UN)


def _normalize_account(account: Account) -> Account:
    data = account.model_dump()
    if not data.get("bank_id"):
        data["bank_id"] = None
    return Account.model_validate(data)


def _read_config():
    with open(CONFIG_PATH, "r", encoding="utf-8") as config_file:
        with _file_lock(config_file, exclusive=False):
            config_file.seek(0)
            return yaml.safe_load(config_file)


def load_accounts() -> list[Account]:
    data = _read_config()
    if data is None:
        return []
    if not isinstance(data, dict):
        raise ValueError("Account config must be a YAML object")

    raw_accounts = data.get("accounts")
    if not isinstance(raw_accounts, list):
        raise ValueError("Account config must contain an 'accounts' list")

    accounts = []
    refs = set()
    for raw_account in raw_accounts:
        account = _normalize_account(Account.model_validate(raw_account))
        if account.delivery_mode == "push" and not account.sure_account_id:
            raise ValueError("Each account mapping requires sure_account_id")

        ref = account_ref(account.bank_id, account.account_id)
        if ref in refs:
            raise ValueError(f"Duplicate account mapping for '{ref}'")
        refs.add(ref)
        accounts.append(account)

    return accounts


def load_csv_templates() -> dict:
    data = _read_config()
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError("Account config must be a YAML object")

    templates = data.get("csv_templates", {})
    if templates is None:
        return {}
    if not isinstance(templates, dict):
        raise ValueError("'csv_templates' must be a YAML mapping")
    return templates


def _write_config(config: dict) -> None:
    serialized_config = yaml.safe_dump(
        config,
        sort_keys=False,
        allow_unicode=True,
    )

    config_directory = os.path.dirname(os.path.abspath(CONFIG_PATH))
    os.makedirs(config_directory, exist_ok=True)

    temporary_path = None
    use_direct_write = False
    try:
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=config_directory,
                delete=False,
            ) as temporary_file:
                temporary_path = temporary_file.name
                temporary_file.write(serialized_config)

            try:
                os.replace(temporary_path, CONFIG_PATH)
                temporary_path = None
                use_direct_write = False
            except OSError as error:
                if error.errno not in {
                    errno.EBUSY,
                    errno.EXDEV,
                    errno.EACCES,
                    errno.EPERM,
                }:
                    raise
                use_direct_write = True
        except OSError as error:
            if error.errno not in {
                errno.EBUSY,
                errno.EXDEV,
                errno.EACCES,
                errno.EPERM,
            }:
                raise
            use_direct_write = True

        if use_direct_write:
            with open(CONFIG_PATH, "r+", encoding="utf-8") as config_file:
                with _file_lock(config_file, exclusive=True):
                    config_file.seek(0)
                    config_file.write(serialized_config)
                    config_file.truncate()
                    config_file.flush()
                    os.fsync(config_file.fileno())

    finally:
        if temporary_path and os.path.exists(temporary_path):
            os.unlink(temporary_path)


def _validate_csv_template_patterns(templates: dict) -> None:
    patterns = {}
    for template_name, template in templates.items():
        if not isinstance(template, dict):
            continue
        pattern = template.get("filename_pattern")
        if pattern is None:
            continue
        if not isinstance(pattern, str) or not pattern.strip():
            raise ValueError(
                f"CSV template '{template_name}' has an invalid filename_pattern"
            )
        pattern = pattern.strip()
        normalized_pattern = pattern.casefold()
        if normalized_pattern in patterns:
            raise ValueError(
                f"CSV filename pattern '{pattern}' is already assigned to "
                f"template '{patterns[normalized_pattern]}'"
            )
        patterns[normalized_pattern] = template_name


def _load_config_for_update():
    try:
        config = _read_config()
    except FileNotFoundError:
        config = {}
    if config is None:
        return {}
    if not isinstance(config, dict):
        raise ValueError("Account config must be a YAML object")
    return config


def save_accounts(accounts: list[Account]) -> None:
    refs = set()
    serialized_accounts = []
    for account in accounts:
        account = _normalize_account(Account.model_validate(account))
        ref = account_ref(account.bank_id, account.account_id)
        if account.delivery_mode == "push" and not account.sure_account_id:
            raise ValueError("Each account mapping requires sure_account_id")
        if ref in refs:
            raise ValueError(f"Duplicate account mapping for '{ref}'")
        refs.add(ref)
        serialized_accounts.append(account.model_dump())

    config = _load_config_for_update()
    config["accounts"] = serialized_accounts
    _write_config(config)


def save_csv_templates(templates: dict) -> None:
    if not isinstance(templates, dict):
        raise ValueError("'csv_templates' must be a YAML mapping")
    _validate_csv_template_patterns(templates)
    config = _load_config_for_update()
    config["csv_templates"] = templates
    _write_config(config)


def save_csv_template_for_account(
    template_name: str,
    template: dict,
    selected_account_ref: str,
) -> dict:
    config = _load_config_for_update()
    raw_accounts = config.get("accounts")
    if not isinstance(raw_accounts, list):
        raise ValueError("Account config must contain an 'accounts' list")

    accounts = [
        _normalize_account(Account.model_validate(raw_account))
        for raw_account in raw_accounts
    ]
    selected_index = next(
        (
            index
            for index, account in enumerate(accounts)
            if account_ref(account.bank_id, account.account_id)
            == selected_account_ref
        ),
        None,
    )
    if selected_index is None:
        raise ValueError(
            f"Selected account '{selected_account_ref}' is not configured"
        )

    filename_pattern = template.get("filename_pattern")
    if not isinstance(filename_pattern, str) or not filename_pattern.strip():
        raise ValueError("CSV filename pattern is required")
    filename_pattern = filename_pattern.strip()

    saved_template = dict(template)
    saved_template["account"] = selected_account_ref
    saved_template["filename_pattern"] = filename_pattern

    templates = config.get("csv_templates", {})
    if templates is None:
        templates = {}
    if not isinstance(templates, dict):
        raise ValueError("'csv_templates' must be a YAML mapping")
    templates[template_name] = saved_template
    _validate_csv_template_patterns(templates)

    config["csv_templates"] = templates
    _write_config(config)
    return saved_template


def config_is_initialized() -> bool:
    if not os.path.isfile(CONFIG_PATH):
        return False
    with open(CONFIG_PATH, "r", encoding="utf-8") as config_file:
        return bool(config_file.read().strip())
