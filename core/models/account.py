from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import field_serializer, field_validator, model_validator
from sqlmodel import Field, SQLModel


def account_ref(bank_id: str | None, account_id: str) -> str:
    if not account_id:
        raise ValueError("account_id must not be empty")
    return f"{bank_id or ''}:{account_id}"


class CsvImport(SQLModel):
    template: str = Field(min_length=1)
    filename_pattern: str | None = Field(default=None, min_length=1)


class OpeningBalance(SQLModel):
    amount: Decimal
    date: date

    @field_validator("amount")
    @classmethod
    def amount_must_be_finite(cls, value):
        if not value.is_finite():
            raise ValueError("Opening balance amount must be finite")
        return value

    @field_serializer("amount")
    def serialize_amount(self, value):
        return format(value, "f")


OpeningBalanceChoice = OpeningBalance | Literal["none"]


class Account(SQLModel):
    sure_account_id: str | None = Field(default=None, min_length=1)
    bank_name: str
    account_id: str = Field(min_length=1)
    account_name: str
    bank_id: str | None = None
    notes: str | None = None
    delivery_mode: Literal["push", "simplefin"] = "push"
    csv_import: CsvImport | None = None
    opening_balance: OpeningBalanceChoice = "none"

    @model_validator(mode="after")
    def require_sure_account_for_push(self):
        if self.delivery_mode == "push" and not self.sure_account_id:
            raise ValueError("Push delivery requires sure_account_id")
        return self

    @property
    def account_ref(self) -> str:
        return account_ref(self.bank_id, self.account_id)