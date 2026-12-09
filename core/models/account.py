from sqlmodel import Field, SQLModel


def account_ref(bank_id: str | None, account_id: str) -> str:
    if not account_id:
        raise ValueError("account_id must not be empty")
    return f"{bank_id or ''}:{account_id}"


class Account(SQLModel):
    sure_account_id: str = Field(min_length=1)
    bank_name: str
    account_id: str = Field(min_length=1)
    account_name: str
    bank_id: str | None = None
    notes: str | None = None
    csv_template: str | None = None

    @property
    def account_ref(self) -> str:
        return account_ref(self.bank_id, self.account_id)