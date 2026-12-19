"""Pydantic v2 request/response schemas for CyberFin V2 API."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


class TransactionIngestRequest(BaseModel):
    tx_id: Optional[str] = None
    sender_id: str = Field(..., min_length=1)
    receiver_id: str = Field(..., min_length=1)
    amount: float = Field(..., gt=0)
    currency: str = Field(default="INR", min_length=3, max_length=8)
    channel: Literal["UPI", "IMPS", "NEFT", "RTGS", "WIRE"] = "UPI"
    device_id: Optional[str] = None
    ip_address: Optional[str] = None
    timestamp: Optional[str] = None


class CyberEventIngestRequest(BaseModel):
    event_id: Optional[str] = None
    account_id: str = Field(..., min_length=1)
    device_id: str = Field(..., min_length=1)
    event_type: Literal[
        "LOGIN_SUCCESS",
        "LOGIN_FAILED",
        "PASSWORD_RESET",
        "NEW_BENEFICIARY",
        "SIM_SWAP",
        "RAT_SESSION_ACTIVE",
        "VPN_TOR_LOGIN",
    ]
    ip_address: str = Field(..., min_length=3)
    geo_lat: float = Field(default=19.076)
    geo_lon: float = Field(default=72.8777)
    geo_city: str = Field(default="Mumbai")
    geo_country: str = Field(default="India")
    is_vpn_or_tor: bool = False
    behavioral_anomaly_score: float = Field(default=0.1, ge=0.0, le=1.0)
    timestamp: Optional[str] = None


class CaseUpdateRequest(BaseModel):
    status: Optional[
        Literal["OPEN", "IN_REVIEW", "ESCALATED", "CONFIRMED_MULE", "FALSE_POSITIVE", "CLOSED"]
    ] = None
    assigned_analyst: Optional[str] = None
    analyst_notes: Optional[str] = None
    actor: str = Field(default="analyst")


class AccountStatusActionRequest(BaseModel):
    reason: str = Field(default="Compliance analyst action")
    performed_by: str = Field(default="analyst")


class SimulatorStartRequest(BaseModel):
    interval_seconds: float = Field(default=2.0, ge=0.5, le=30.0)
