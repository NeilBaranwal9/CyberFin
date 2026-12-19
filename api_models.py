from pydantic import BaseModel, Field


class FreezeAccountRequest(BaseModel):
    reason: str = Field(default="Risk score exceeded threshold")
    performed_by: str = Field(default="analyst")


class TransactionRequest(BaseModel):
    from_account: str = Field(..., min_length=1)
    to_account: str = Field(..., min_length=1)
    amount: float = Field(..., gt=0)
