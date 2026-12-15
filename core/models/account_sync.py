from sqlmodel import SQLModel, Field, Session, create_engine
from datetime import datetime, timezone

class AccountSync(SQLModel, table=True):
    __tablename__ = "account_sync"

    id: int | None = Field(default=None, primary_key=True)
    account_ref: str
    last_synced_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))