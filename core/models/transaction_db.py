from sqlmodel import SQLModel, Field
from sqlalchemy import UniqueConstraint
from datetime import datetime, timezone

class Transaction(SQLModel, table=True):
    __tablename__ = "transactions"
    __table_args__ = (
        UniqueConstraint(
            "account_ref",
            "source_transaction_id",
            name="uq_transactions_account_source_id",
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    account_ref: str = Field(index=True)
    source_format: str
    source_transaction_id: str | None = Field(default=None, index=True)
    fingerprint: str = Field(unique=True, index=True)
    date: str = Field(index=True)
    description: str
    amount: str
    currency: str
    payee: str | None = Field(default=None)
    is_pending: bool = Field(default=False)
    delivery_mode: str
    delivery_status: str | None = Field(default=None)
    external_id: str | None = Field(default=None)
    message: str | None = Field(default=None)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    last_attempt_at: datetime | None = Field(default=None)

