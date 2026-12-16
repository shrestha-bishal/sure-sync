import argparse
import getpass
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

from core.helpers.logger import redact_secrets
from sure_sync import __version__

from dotenv import load_dotenv, set_key
from platformdirs import user_config_path, user_data_path, user_downloads_path
from requests.exceptions import RequestException
from yaml import YAMLError

DEFAULT_API_URL = "http://localhost:3000/api/v1/"
DEFAULT_WEB_BIND_ADDRESS = "127.0.0.1"
DEFAULT_WEB_PORT = 9000
DEFAULT_SIMPLEFIN_BIND_ADDRESS = "127.0.0.1"
DEFAULT_SIMPLEFIN_PORT = 9001


def build_parser():
    parser = argparse.ArgumentParser(
        prog="sure-sync",
        description=(
            "Import OFX, QFX, and CSV transactions into Sure, "
            "or run the SimpleFIN API server."
        ),
    )
    parser.add_argument(
        "-v",
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "--home",
        type=Path,
        help="shared Sure Sync home directory",
    )
    parser.add_argument(
        "--config",
        type=Path,
        help="path to config.yml",
    )
    parser.add_argument(
        "--env",
        type=Path,
        help="path to the .env file",
    )
    parser.add_argument(
        "--data",
        type=Path,
        help="path to the persistent data directory",
    )

    commands = parser.add_subparsers(dest="command", required=True)

    config_parser = commands.add_parser(
        "config",
        help="initialize or validate configuration",
    )
    config_commands = config_parser.add_subparsers(
        dest="config_command",
        required=True,
    )
    config_commands.add_parser("init", help="create the initial configuration")
    config_commands.add_parser("validate", help="validate configuration")

    accounts_parser = commands.add_parser(
        "accounts",
        help="inspect account mappings",
    )
    account_commands = accounts_parser.add_subparsers(
        dest="accounts_command",
        required=True,
    )
    account_commands.add_parser("list", help="list configured account mappings")

    worker_parser = commands.add_parser(
        "worker",
        help="process OFX, QFX, and CSV files",
    )
    worker_commands = worker_parser.add_subparsers(
        dest="worker_command",
        required=True,
    )
    process_parser = worker_commands.add_parser(
        "process",
        help="process pending OFX, QFX, and CSV files and exit",
    )
    process_parser.add_argument(
        "--transactions",
        action="store_true",
        help="show transaction results in a table",
    )
    process_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="preview transactions without changing Sure or local state",
    )
    watch_parser = worker_commands.add_parser(
        "watch",
        help="process pending files and watch for new OFX, QFX, and CSV files",
    )
    watch_parser.add_argument(
        "--transactions",
        action="store_true",
        help="show transaction details in a table",
    )
    watch_parser.add_argument(
        "--accounts",
        action="store_true",
        help="show a live account overview while watching",
    )

    web_parser = commands.add_parser(
        "web",
        help="run the optional web dashboard",
    )
    web_parser.add_argument(
        "--host",
        default=None,
        help=f"interface to bind (default: {DEFAULT_WEB_BIND_ADDRESS})",
    )
    web_parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_WEB_PORT,
        help=f"port to bind (default: {DEFAULT_WEB_PORT})",
    )

    simplefin_parser = commands.add_parser(
        "simplefin",
        help="serve the optional SimpleFIN API",
    )
    simplefin_commands = simplefin_parser.add_subparsers(
        dest="simplefin_command",
        required=True,
    )
    simplefin_serve_parser = simplefin_commands.add_parser(
        "serve",
        help="run the SimpleFIN API server",
    )
    simplefin_serve_parser.add_argument(
        "--host",
        default=None,
        help=(
            "interface to bind "
            f"(default: {DEFAULT_SIMPLEFIN_BIND_ADDRESS})"
        ),
    )
    simplefin_serve_parser.add_argument(
        "--port",
        type=int,
        default=None,
        help=f"port to bind (default: {DEFAULT_SIMPLEFIN_PORT})",
    )
    simplefin_serve_parser.add_argument(
        "--public-base-url",
        default=None,
        help="public origin used in setup and access URLs",
    )
    simplefin_token_parser = simplefin_commands.add_parser(
        "token",
        help="create and print a one-time SimpleFIN setup token",
    )
    simplefin_token_parser.add_argument(
        "--public-base-url",
        default=None,
        help="public origin used in the claim URL",
    )

    return parser


def _default_home() -> Path:
    return Path(user_data_path("sure-sync", appauthor=False))


def _home_pointer_path() -> Path:
    return Path(user_config_path("sure-sync", appauthor=False)) / "home"


def _remembered_home() -> Path | None:
    pointer = _home_pointer_path()
    if not pointer.is_file():
        return None
    value = pointer.read_text(encoding="utf-8").strip()
    return Path(value).expanduser() if value else None


def _resolve_home(value: Path | None) -> Path:
    home = value or _remembered_home() or _default_home()
    return home.expanduser().resolve()


def _resolve_runtime_paths(args):
    home = _resolve_home(args.home)
    env_path = (args.env or home / ".env").expanduser().resolve()
    load_dotenv(dotenv_path=env_path, override=False)

    config_path = (
        args.config
        or os.environ.get("CONFIG_PATH")
        or home / "config.yml"
    )
    data_path = (
        args.data
        or os.environ.get("DATA_PATH")
        or home / "data"
    )
    consume_path = os.environ.get("CONSUME_PATH")
    if not consume_path:
        consume_path = str(Path(user_downloads_path()) / "consume")
        os.environ["CONSUME_PATH"] = consume_path
    if not os.environ.get("API_URL"):
        os.environ["API_URL"] = DEFAULT_API_URL
    if not os.environ.get("WEB_BIND_ADDRESS"):
        os.environ["WEB_BIND_ADDRESS"] = DEFAULT_WEB_BIND_ADDRESS
    if not os.environ.get("LOG_TRANSACTION_DETAILS"):
        os.environ["LOG_TRANSACTION_DETAILS"] = "false"

    config_path = Path(config_path).expanduser().resolve()
    data_path = Path(data_path).expanduser().resolve()
    os.environ["CONFIG_PATH"] = str(config_path)
    os.environ["DATA_PATH"] = str(data_path)

    return {
        "home": home,
        "env": env_path,
        "config": config_path,
        "data": data_path,
        "consume": Path(consume_path).expanduser().resolve(),
    }


def _prompt_path(label: str, default: Path) -> Path:
    response = input(f"{label} [{default}]: ").strip()
    return Path(response).expanduser().resolve() if response else default


def _write_env_value(env_path: Path, key: str, value: str) -> None:
    set_key(str(env_path), key, value, quote_mode="always")


def _initialize(args) -> int:
    if args.home is not None:
        home = _resolve_home(args.home)
    else:
        home = _prompt_path(
            "Where should Sure Sync store its files?",
            _resolve_home(None),
        )

    env_path = args.env.expanduser().resolve() if args.env else home / ".env"
    if env_path.is_file():
        load_dotenv(dotenv_path=env_path, override=False)

    config_path = Path(
        args.config
        or os.environ.get("CONFIG_PATH")
        or home / "config.yml"
    ).expanduser().resolve()
    data_path = Path(
        args.data
        or os.environ.get("DATA_PATH")
        or home / "data"
    ).expanduser().resolve()
    existing_consume = os.environ.get("CONSUME_PATH")
    default_consume = Path(
        existing_consume or Path(user_downloads_path()) / "consume"
    ).expanduser().resolve()
    config_exists = config_path.exists()
    env_exists = env_path.exists()
    current_api_url = os.environ.get("API_URL") or DEFAULT_API_URL
    if env_exists:
        api_url = current_api_url
        api_key = os.environ.get("API_KEY", "")
        consume_path = default_consume
    else:
        api_url = input(f"Sure API URL [{current_api_url}]: ").strip() or current_api_url
        api_key = os.environ.get("API_KEY", "")
        if not api_key:
            api_key = getpass.getpass(
                "Sure API key (input hidden; leave blank to add later): "
            )

        consume_path = _prompt_path("Watch folder", default_consume)

    print("\nSure Sync setup:")
    print(f"  Config:  {config_path}")
    print(f"  Env:     {env_path}")
    print(f"  Data:    {data_path}")
    print(f"  Watch:   {consume_path}")
    if config_exists:
        print("  Existing config was preserved.")
    if env_exists:
        print("  Existing env file was preserved.")
    confirmation = input("Create these files and folders? [Y/n] ").strip().lower()
    if confirmation not in {"", "y", "yes"}:
        print("Setup cancelled; no files or folders were created.")
        return 0

    if not config_exists:
        config_path.parent.mkdir(parents=True, exist_ok=True)
        with config_path.open("x", encoding="utf-8") as config_file:
            config_file.write("accounts: []\n")

    if not env_exists:
        env_path.parent.mkdir(parents=True, exist_ok=True)
        _write_env_value(env_path, "API_URL", api_url)
        _write_env_value(env_path, "API_KEY", api_key)
        _write_env_value(env_path, "CONSUME_PATH", str(consume_path))
        _write_env_value(env_path, "DATA_PATH", str(data_path))
        _write_env_value(env_path, "CONFIG_PATH", str(config_path))
        _write_env_value(
            env_path,
            "WEB_BIND_ADDRESS",
            os.environ.get("WEB_BIND_ADDRESS", DEFAULT_WEB_BIND_ADDRESS),
        )
        _write_env_value(
            env_path,
            "LOG_TRANSACTION_DETAILS",
            os.environ.get("LOG_TRANSACTION_DETAILS", "false"),
        )

    if os.name != "nt":
        env_path.chmod(0o600)
        config_path.chmod(0o600)

    config_path.parent.mkdir(parents=True, exist_ok=True)
    data_path.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        database_path = data_path / "sure-sync.db"
        if database_path.is_file():
            database_path.chmod(0o600)
    consume_path.mkdir(parents=True, exist_ok=True)
    (consume_path / "processed").mkdir(exist_ok=True)
    (consume_path / "failed").mkdir(exist_ok=True)

    pointer = _home_pointer_path()
    pointer.parent.mkdir(parents=True, exist_ok=True)
    pointer.write_text(f"{home}\n", encoding="utf-8")
    print("Setup complete.")
    return 0


def _validate_config(paths) -> int:
    from core.account_config import (
        accounts_with_non_past_opening_balance_date,
        accounts_missing_opening_balance,
        load_accounts,
    )
    from core.clients.api_client import ApiClient

    errors = []
    warnings = []
    if not paths["config"].is_file():
        errors.append(f"Config file not found: {paths['config']}")
        accounts = []
    else:
        try:
            accounts = load_accounts()
        except (OSError, ValueError, YAMLError) as error:
            errors.append(f"Invalid account configuration: {error}")
            accounts = []
        else:
            warnings = [
                f"Account mapping '{account_ref}' has no decided opening_balance; "
                "treating it as 'none'."
                for account_ref in accounts_missing_opening_balance()
            ]
            warnings.extend(
                f"Account mapping '{account_ref}' has an opening_balance date "
                "that is today or in the future; dashboard saves require a "
                "completed day."
                for account_ref in accounts_with_non_past_opening_balance_date(
                    accounts
                )
            )

    api_url = os.environ.get("API_URL", "").strip()
    parsed_url = urlparse(api_url)
    if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
        errors.append("API_URL must be a valid http or https URL.")
    if not os.environ.get("API_KEY", "").strip():
        errors.append("API_KEY is not set.")

    for label, path in (
        ("Data directory", paths["data"]),
        ("Watch folder", paths["consume"]),
    ):
        if not path.is_dir():
            errors.append(f"{label} does not exist: {path}")

    if not errors:
        try:
            sure_accounts = ApiClient(
                base_url=api_url,
                api_key=os.environ["API_KEY"],
            ).get_accounts()
        except RequestException as error:
            response = getattr(error, "response", None)
            status_code = getattr(response, "status_code", None)
            reason = f"HTTP {status_code}" if status_code else type(error).__name__
            errors.append(f"Sure API validation failed ({reason}).")
        else:
            sure_account_ids = {
                str(account["id"])
                for account in sure_accounts
                if isinstance(account, dict) and "id" in account
            }
            invalid_count = sum(
                account.sure_account_id not in sure_account_ids
                for account in accounts
            )
            if invalid_count:
                errors.append(
                    f"{invalid_count} account mapping(s) reference "
                    "Sure accounts not returned by the API."
                )

    for warning in warnings:
        print(f"WARNING: {redact_secrets(warning)}")
    if errors:
        for error in errors:
            print(f"ERROR: {redact_secrets(error)}", file=sys.stderr)
        return 1

    print("Configuration is valid.")
    print(f"Account mappings: {len(accounts)}")
    print(f"Config: {paths['config']}")
    print(f"Data: {paths['data']}")
    print(f"Watch: {paths['consume']}")
    return 0


def _list_accounts():
    from core.account_config import load_accounts
    from core.db import init_db
    from core.services.balance_service import get_balance

    init_db()
    accounts = load_accounts()
    if not accounts:
        print("No account mappings configured.")
        return

    headings = (
        "Bank ID",
        "Account number",
        "Bank",
        "Account",
        "Sure account ID",
        "Balance",
        "Balance date",
        "Balance source",
    )
    rows = [
        (
            account.bank_id or "-",
            account.account_id,
            account.bank_name,
            account.account_name,
            account.sure_account_id or "-",
            format(balance.amount, "f") if balance.amount is not None else "-",
            balance.as_of.isoformat() if balance.as_of else "-",
            balance.source,
        )
        for account in accounts
        for balance in [get_balance(account.account_ref)]
    ]
    widths = [
        max(len(headings[index]), *(len(row[index]) for row in rows))
        for index in range(len(headings))
    ]
    print("  ".join(value.ljust(widths[index]) for index, value in enumerate(headings)))
    print("  ".join("-" * width for width in widths))
    for row in rows:
        print("  ".join(value.ljust(widths[index]) for index, value in enumerate(row)))
    print(f"\n{len(rows)} account mapping(s)")


def _run_web(args):
    import uvicorn
    from web.app import validate_web_auth

    host = args.host or os.environ.get(
        "WEB_BIND_ADDRESS",
        DEFAULT_WEB_BIND_ADDRESS,
    )
    validate_web_auth(host)
    from web.app import app

    uvicorn.run(app, host=host, port=args.port)


def _run_simplefin(args, data_directory):
    from sure_sync.simplefin_server import (
        create_setup_token,
        serve_simplefin,
    )

    port = getattr(args, "port", None)
    if port is None:
        port = int(os.environ.get("SIMPLEFIN_PORT", DEFAULT_SIMPLEFIN_PORT))
    public_base_url = (
        args.public_base_url
        or os.environ.get("SIMPLEFIN_PUBLIC_BASE_URL")
        or f"http://127.0.0.1:{port}"
    )

    if args.simplefin_command == "token":
        print(create_setup_token(data_directory, public_base_url))
        return 0

    host = args.host or os.environ.get(
        "SIMPLEFIN_BIND_ADDRESS",
        DEFAULT_SIMPLEFIN_BIND_ADDRESS,
    )
    serve_simplefin(data_directory, public_base_url, host, port)
    return 0


def _dispatch(args, paths) -> int:
    if args.command == "config":
        return _validate_config(paths)

    if args.command == "accounts":
        _list_accounts()
        return 0

    if args.command == "worker":
        from worker.main import run_worker

        run_worker(
            watch=args.worker_command == "watch",
            show_transactions=args.transactions,
            show_accounts=getattr(args, "accounts", False),
            dry_run=getattr(args, "dry_run", False),
        )
        return 0

    if args.command == "web":
        _run_web(args)
        return 0

    if args.command == "simplefin":
        return _run_simplefin(args, paths["data"])

    raise ValueError(f"Unknown command: {args.command}")


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "config" and args.config_command == "init":
            return _initialize(args)
        paths = _resolve_runtime_paths(args)
        return _dispatch(args, paths)
    except (
        OSError,
        ValueError,
        RuntimeError,
        RequestException,
        YAMLError,
    ) as error:
        print(f"Error: {redact_secrets(error)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
