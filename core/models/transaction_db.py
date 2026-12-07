from sqlmodel import SQLModel, Field, Session, create_engine
from datetime import datetime, timezone
from typing import Optional

class Transaction(SQLModel, table=True):
        id: int | None = Field(default=None, primary_key=True)
        account_ref: str
        date: str
        description: str
        amount: float
        currency: str
        nature: str
        is_successful: bool = Field(default=True)
        is_duplicate: bool = Field(default=False)
        message: Optional[str] = Field(default=None)
   
        created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

