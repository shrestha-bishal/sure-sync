import os
import sys
import time
from datetime import datetime
from requests.exceptions import RequestException
from watchdog.observers.polling import PollingObserver as Observer
from worker.handlers.transaction_file_handler import TransactionFileHandler
from core.helpers.logger import (
    log,
    log_table,
    mask_account_ref,
    mask_identifier,
    use_log_sink,
)
from core.config import CONSUME_PATH, PROCESSED_DIR, FAILED_DIR, API_URL, API_KEY, DATA_PATH
from core.db import init_db
from core.clients.api_client import ApiClient
from core.models.stats import AppStats
from core.services.account_service import get_account_sync, get_accounts
from core.account_config import account_ref
from core.helpers.live_dashboard import LiveWorkerDashboard
from worker.processors.ofx_processor import OFXProcessor
from worker.parsers.parser import Parser


def _account_overview(api_client, mappings, valid_mappings):
    sync_by_ref = {
        sync.account_ref: sync.last_synced_at
        for sync in get_account_sync()
    }
    rows = []
    for mapping in mappings:
        ref = account_ref(mapping.bank_id, mapping.account_id)
        is_valid = ref in valid_mappings
        latest_transaction = "Unavailable"
        if mapping.delivery_mode == "simplefin":
            latest_transaction = "Provided by SimpleFIN"
        elif is_valid:
            try:
                response = api_client.get_transactions(
                    params={"account_id": mapping.sure_account_id}
                )
            except RequestException as error:
                log(
                    f"Unable to fetch latest transaction for "
                    f"{mapping.account_name} ({type(error).__name__})"
                )
            else:
                transactions = response.get("transactions", [])
                if transactions:
                    value = transactions[0].get("date")
                    latest_transaction = str(value)[:10] if value else "Unavailable"
                else:
                    latest_transaction = "None"

        last_activity = sync_by_ref.get(ref)
        if last_activity is None:
            last_activity = "Never"
        else:
            last_activity = last_activity.astimezone().strftime("%Y-%m-%d %H:%M")

        rows.append({
            "account_ref": ref,
            "account": mapping.account_name,
            "source": (
                f"{mapping.bank_name} "
                f"{mask_identifier(mapping.account_id)}"
            ),
            "sure_account": (
                "SimpleFIN"
                if mapping.delivery_mode == "simplefin"
                else mask_identifier(mapping.sure_account_id)
            ),
            "latest_transaction": latest_transaction,
            "last_activity": last_activity,
            "mapping": (
                "SimpleFIN"
                if mapping.delivery_mode == "simplefin"
                else "Valid" if is_valid else "Invalid"
            ),
        })
    return rows


def run_worker(
    watch: bool = True,
    show_transactions: bool = False,
    show_accounts: bool = False,
    dry_run: bool = False,
):
    if dry_run and watch:
        raise ValueError("Dry run is only supported by worker process")

    dashboard = None
    if (
        show_accounts
        and watch
        and getattr(sys.stdout, "isatty", lambda: False)()
    ):
        dashboard = LiveWorkerDashboard()
        dashboard.start()

    try:
        with use_log_sink(dashboard):
            _run_worker(
                watch=watch,
                show_transactions=show_transactions,
                show_accounts=show_accounts,
                dry_run=dry_run,
                dashboard=dashboard,
            )
    finally:
        if dashboard is not None:
            dashboard.stop()


def _run_worker(watch, show_transactions, show_accounts, dry_run, dashboard):
    log("App started")
    log("Worker configuration loaded")

    if dry_run:
        if not os.path.isdir(CONSUME_PATH):
            raise FileNotFoundError(
                f"Watch folder does not exist: {CONSUME_PATH}"
            )
        log("Dry run enabled; no local or Sure data will be changed")
    else:
        os.makedirs(CONSUME_PATH, exist_ok=True)
        os.makedirs(PROCESSED_DIR, exist_ok=True)
        os.makedirs(FAILED_DIR, exist_ok=True)

    log(f"Consume directory   : {CONSUME_PATH}")
    log(f"Processed directory : {PROCESSED_DIR}")
    log(f"Failed directory    : {FAILED_DIR}")

    parser = Parser()
    if not dry_run:
        init_db()

    log("Retrieving mapped accounts")
    account_mappings = get_accounts()
    log(f"Found {len(account_mappings)} account mappings")
    push_mappings = [
        mapping
        for mapping in account_mappings
        if mapping.delivery_mode == "push"
    ]

    api_client = None
    sure_account_ids = set()
    if push_mappings:
        if not API_URL:
            raise ValueError("API_URL environment variable is not set")
        if not API_KEY:
            raise ValueError("API_KEY environment variable is not set")
        api_client = ApiClient(base_url=API_URL, api_key=API_KEY)
        if show_transactions:
            api_client.transaction_client.log_transaction_details = False
        log("Fetching Sure account information")
        sure_accounts = api_client.get_accounts()
        sure_account_ids = {str(account["id"]) for account in sure_accounts}
        log(f"Found {len(sure_accounts)} Sure accounts")
    elif account_mappings:
        log("No Push accounts configured; Sure API is not required")

    log("Validating account mappings")
    valid_mappings = {}
    invalid_mappings = []

    for mapping in account_mappings:
        key = account_ref(mapping.bank_id, mapping.account_id)
        if mapping.delivery_mode == "simplefin":
            valid_mappings[key] = mapping
            continue
        if mapping.sure_account_id in sure_account_ids:
            valid_mappings[key] = mapping
        else:
            log(
                f"Mapping for "
                f"'{mask_account_ref(mapping.bank_id, mapping.account_id)}' "
                f"points to non-existent Sure account ID "
                f"'{mask_identifier(mapping.sure_account_id)}'"
            )
            invalid_mappings.append(key)

    log(f"{len(valid_mappings)} valid account mappings will be used")
    if invalid_mappings:
        log(
            f"{len(invalid_mappings)} account mapping(s) are invalid "
            "and will be skipped"
        )

    account_activity_callback = None
    if show_accounts:
        account_rows = _account_overview(
            api_client,
            account_mappings,
            valid_mappings,
        )
        if dashboard is not None:
            dashboard.set_accounts(
                account_rows,
                len(valid_mappings),
                len(account_mappings),
            )
            account_activity_callback = (
                lambda ref, latest: dashboard.update_account_activity(
                    ref,
                    str(latest)[:10] if latest else "",
                    datetime.now().astimezone().strftime("%Y-%m-%d %H:%M"),
                )
            )
        elif account_rows:
            log_table(
                "Accounts",
                (
                    "Account",
                    "Bank / source",
                    "Sure account",
                    "Latest txn",
                    "Last activity",
                    "Mapping",
                ),
                [
                    (
                        row["account"],
                        row["source"],
                        row["sure_account"],
                        row["latest_transaction"],
                        row["last_activity"],
                        row["mapping"],
                    )
                    for row in account_rows
                ],
            )
        else:
            log("No account mappings configured")

    stats = None
    if not dry_run:
        stats = AppStats.load(os.path.join(DATA_PATH, "stats.json"), valid_mappings)
        stats.save(os.path.join(DATA_PATH, "stats.json"))

    processor = OFXProcessor(
        parser=parser,
        api_client=api_client,
        valid_mappings=valid_mappings,
        stats=stats,
        show_transactions=show_transactions,
        account_activity_callback=account_activity_callback,
        dry_run=dry_run,
    )
    handler = TransactionFileHandler(processor.process)

    handler.process_existing_files(CONSUME_PATH)
    if not watch:
        return

    observer = Observer()
    observer.schedule(handler, CONSUME_PATH, recursive=False)
    observer.start()

    log(f"Watching directory: {CONSUME_PATH}")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        observer.stop()
    finally:
        observer.join()


if __name__ == "__main__":
    run_worker()