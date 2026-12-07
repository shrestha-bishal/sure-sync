from contextlib import contextmanager
from datetime import datetime

_log_sink = None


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
    line = f"{datetime.now().isoformat(timespec='seconds')} | {msg}"
    if _log_sink is None:
        print(line, flush=True)
    else:
        _log_sink(line)


def log_table(title, headings, rows):
    if _log_sink is not None and hasattr(_log_sink, "table"):
        _log_sink.table(title, headings, rows)
        return

    log(f"{title}:")
    widths = [
        max(len(headings[index]), *(len(row[index]) for row in rows))
        for index in range(len(headings))
    ]
    log("  ".join(
        heading.ljust(widths[index])
        for index, heading in enumerate(headings)
    ))
    log("  ".join("-" * width for width in widths))
    for row in rows:
        log("  ".join(
            value.ljust(widths[index])
            for index, value in enumerate(row)
        ))


@contextmanager
def use_log_sink(sink):
    global _log_sink
    previous_sink = _log_sink
    _log_sink = sink
    try:
        yield
    finally:
        _log_sink = previous_sink