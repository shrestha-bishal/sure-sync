from datetime import date, datetime, timezone

from sqlalchemy import Text
from sqlmodel import Field, SQLModel


class AccountBalance(SQLModel, table=True):
    __tablename__ = "account_balance"

    account_ref: str = Field(primary_key=True)
    amount: str = Field(sa_type=Text)
    as_of: date
    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
