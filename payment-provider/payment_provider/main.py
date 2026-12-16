"""Mock зовнішнього платіжного провайдера: власний формат API, ідемпотентність за ключем."""
import asyncio
import os
import secrets
import time
from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

TIMEOUT_DELAY = float(os.getenv("PAYMENT_PROVIDER_TIMEOUT_DELAY_SECONDS", "40"))

# Демо-картки: токен -> (результат, код відмови, затримка)
CARDS = {
    "tok_visa_ok": ("approved", None, 0.3),
    "tok_declined": ("declined", "do_not_honor", 0.3),
    "tok_insufficient": ("declined", "insufficient_funds", 0.3),
    "tok_timeout": ("approved", None, TIMEOUT_DELAY),  # провайдер «висне», списання проходить пізно
}

app = FastAPI(title="Payment Provider (mock)")
charges: dict[str, dict] = {}  # idempotency_key -> charge
refunds: dict[str, dict] = {}  # charge_id -> refund


class ChargeRequest(BaseModel):
    amount_minor: int = Field(gt=0, description="Amount in minor units (kopiyky)")
    currency: Literal["UAH"]
    source: str = Field(description="Card token")
    idempotency_key: str = Field(min_length=1)
    description: str | None = None


class RefundRequest(BaseModel):
    charge_id: str


def _view(charge: dict) -> dict:
    # Затримане списання завершується, коли минув його час
    if charge["status"] == "processing" and time.monotonic() >= charge["ready_at"]:
        charge["status"] = charge.pop("final_status")
    return {k: v for k, v in charge.items() if k not in ("ready_at", "final_status")}


@app.post("/v1/charges")
async def create_charge(body: ChargeRequest) -> dict:
    existing = charges.get(body.idempotency_key)
    if existing:
        if existing["amount_minor"] != body.amount_minor:
            raise HTTPException(409, "idempotency_key reused with different parameters")
        return _view(existing)  # повтор не списує вдруге

    status, decline_code, delay = CARDS.get(body.source, ("declined", "invalid_card", 0.3))
    charge = {"id": "ch_" + secrets.token_hex(8), "status": "processing", "final_status": status,
              "decline_code": decline_code, "amount_minor": body.amount_minor, "currency": body.currency,
              "ready_at": time.monotonic() + delay}
    charges[body.idempotency_key] = charge
    await asyncio.sleep(delay)
    return _view(charge)


@app.post("/v1/refunds")
async def create_refund(body: RefundRequest) -> dict:
    if body.charge_id in refunds:
        return refunds[body.charge_id]
    charge = next((c for c in charges.values() if c["id"] == body.charge_id), None)
    if charge is None:
        raise HTTPException(404, "charge not found")
    if _view(charge)["status"] != "approved":
        raise HTTPException(409, "only approved charges can be refunded")
    refunds[body.charge_id] = {"id": "re_" + secrets.token_hex(8), "charge_id": body.charge_id, "status": "succeeded"}
    return refunds[body.charge_id]


@app.get("/health")
async def health() -> dict:
    return {"status": "UP"}
