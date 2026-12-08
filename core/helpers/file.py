import os
import shutil
import json
import re
from core.helpers.logger import log
from datetime import datetime

_INVALID_PATH_CHARS = re.compile(r'[<>:"|?*\x00-\x1f]')
_WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}


def _safe_path_component(value):
    component = str(value or "").strip()
    component = component.replace("/", "_").replace("\\", "_")
    while ".." in component:
        component = component.replace("..", "")
    component = _INVALID_PATH_CHARS.sub("_", component).strip().rstrip(".")
    if not re.sub(r"[_. -]", "", component):
        return "unknown"
    if not component:
        return "unknown"
    if component.split(".", 1)[0].upper() in _WINDOWS_RESERVED_NAMES:
        component = f"_{component}"
    return component


def move(src_path, dest_path):
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    shutil.move(src_path, dest_path)
    log(f"Moved {os.path.basename(src_path)} to {dest_path}")

def write_json(file_path: str, data: dict):
    try:
        dir_name = os.path.dirname(file_path)
        if dir_name:
            os.makedirs(dir_name, exist_ok=True)
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4)
    except Exception as e:
        log(f"Error writing JSON to {file_path}: {e}")
        raise e

def read_json(file_path: str) -> dict:
    if not os.path.exists(file_path):
        return {}
    
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        log(f"Error reading JSON from {file_path}: {e}")
        return {}

def archive_file(base_dir, bank_name, account_name, file_name, from_date=None, to_date=None):
    now = datetime.now()

    base_dir = os.path.abspath(base_dir)
    archive_dir = os.path.join(
        base_dir,
        _safe_path_component(bank_name),
        _safe_path_component(account_name),
        str(now.year),
        now.strftime("%B")
    )
    archive_dir = os.path.abspath(archive_dir)
    if os.path.commonpath((base_dir, archive_dir)) != base_dir:
        raise ValueError("Archive path escapes its base directory")

    os.makedirs(archive_dir, exist_ok=True)

    if from_date is not None and to_date is not None:
        date_range = (
            f"{from_date.strftime('%d%b%Y')}-"
            f"{to_date.strftime('%d%b%Y')}"
        )
        _, ext = os.path.splitext(file_name)
        new_file_name = f"Transactions {date_range}{ext}"
    else:
        timestamp = now.strftime("%Y%m%d_%H%M%S")
        new_file_name = f"Failed {timestamp} {file_name}"

    return os.path.join(
        archive_dir,
        new_file_name
    )
