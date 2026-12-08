import os

CONSUME_PATH = os.getenv("CONSUME_PATH", "/app/consume")
PROCESSED_DIR = os.path.join(CONSUME_PATH, "processed")
FAILED_DIR = os.path.join(CONSUME_PATH, "failed")

API_URL = os.getenv("API_URL", None)
API_KEY = os.getenv("API_KEY", None)
LOG_TRANSACTION_DETAILS = os.getenv(
    "LOG_TRANSACTION_DETAILS",
    "false",
).strip().lower() in {"1", "true", "yes", "on"}
WEB_BIND_ADDRESS = os.getenv("WEB_BIND_ADDRESS", "127.0.0.1")
WEB_USERNAME = os.getenv("WEB_USERNAME", "").strip()
WEB_PASSWORD = os.getenv("WEB_PASSWORD", "").strip()

DATA_PATH = os.getenv("DATA_PATH", "/app/data")
CONFIG_PATH = os.getenv(
    "CONFIG_PATH",
    os.path.join(os.path.dirname(os.path.dirname(__file__)), "config.yml"),
)