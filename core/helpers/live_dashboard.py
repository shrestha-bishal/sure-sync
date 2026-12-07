from collections import deque

from rich import box
from rich.console import Console, Group
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text


class LiveWorkerDashboard:
    def __init__(
        self,
        account_rows=None,
        valid_count=0,
        total_count=0,
        console=None,
    ):
        self.account_rows = list(account_rows or [])
        self.valid_count = valid_count
        self.total_count = total_count
        self.accounts_loaded = account_rows is not None
        self.console = console or Console()
        self.events = deque(maxlen=40)
        self.live = Live(
            self._render(),
            console=self.console,
            refresh_per_second=4,
            transient=False,
            vertical_overflow="ellipsis",
        )

    def set_accounts(self, account_rows, valid_count, total_count):
        self.account_rows = list(account_rows)
        self.valid_count = valid_count
        self.total_count = total_count
        self.accounts_loaded = True
        self.live.update(self._render(), refresh=True)

    def start(self):
        self.live.start()

    def stop(self):
        self.live.stop()

    def __call__(self, formatted_message):
        timestamp, separator, message = formatted_message.partition(" | ")
        self.events.append((timestamp if separator else "", message))
        self.live.update(self._render(), refresh=True)

    def table(self, title, headings, rows):
        table = Table(box=box.SIMPLE_HEAVY, expand=True)
        for heading in headings:
            table.add_column(heading, overflow="ellipsis", no_wrap=True)
        for row in rows:
            table.add_row(*row)
        self.events.append((
            "",
            Group(Text(title, style="bold cyan"), table),
        ))
        self.live.update(self._render(), refresh=True)

    def update_account_activity(self, account_ref, latest_transaction, activity):
        for row in self.account_rows:
            if row["account_ref"] == account_ref:
                if latest_transaction and (
                    row["latest_transaction"] in {"None", "Unavailable"}
                    or latest_transaction > row["latest_transaction"]
                ):
                    row["latest_transaction"] = latest_transaction
                row["last_activity"] = activity
                break
        self.live.update(self._render(), refresh=True)

    def _render(self):
        header = Text(
            f"SURE SYNC  |  WATCHING  |  Accounts: "
            f"{self.valid_count}/{self.total_count} valid",
            style="bold white on blue",
        )

        accounts = Table(box=box.SIMPLE_HEAVY, expand=True)
        for heading in (
            "Account",
            "Bank / source",
            "Sure account",
            "Latest txn",
            "Last activity",
            "Mapping",
        ):
            accounts.add_column(heading, overflow="ellipsis", no_wrap=True)
        for row in self.account_rows:
            accounts.add_row(
                row["account"],
                row["source"],
                row["sure_account"],
                row["latest_transaction"],
                row["last_activity"],
                row["mapping"],
            )
        if not self.account_rows and self.accounts_loaded:
            accounts.add_row("No account mappings configured", "", "", "", "", "")
        elif not self.account_rows:
            accounts.add_row("Loading account overview...", "", "", "", "", "")

        event_renderables = []
        for timestamp, message in self.events:
            if isinstance(message, Group):
                event_renderables.append(message)
            else:
                line = Text()
                if timestamp:
                    line.append(timestamp + "  ", style="dim")
                line.append(message)
                event_renderables.append(line)
        if not event_renderables:
            event_renderables.append(Text("Starting worker...", style="dim"))

        return Group(
            header,
            Panel(accounts, title="Accounts", border_style="cyan"),
            Panel(
                Group(*event_renderables),
                title="Activity",
                border_style="blue",
            ),
        )
