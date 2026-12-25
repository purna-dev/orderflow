"""Order entry and recovery. A request ID represents one checkout intent."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from platform_api.db import audit, pool, required

from .saga import enqueue

router = APIRouter(tags=["OrderFlow"])


class Product(BaseModel):
    sku: str = Field(pattern=r"^[A-Z0-9-]{1,24}$")
    name: str = Field(pattern=r"\S", max_length=60)
    stock: int = Field(ge=1, le=10000, strict=True)


class Checkout(BaseModel):
    request_id: UUID
    sku: str = Field(pattern=r"^[A-Z0-9-]{1,24}$")
    buyer: str = Field(pattern=r"^[A-Za-z0-9_-]{1,36}$")
    scenario: Literal[
        "success", "decline", "lost_reply", "fulfilment_error", "outage"
    ] = "success"


@router.get("/products")
def products():
    # One MVCC snapshot covers the counter and the orders that explain it.
    with pool.connection() as db:
        return db.execute("""SELECT p.*, count(*) FILTER (WHERE inventory='reserved') reserved,
            count(*) FILTER (WHERE inventory='sold') sold,
            p.available + count(*) FILTER (WHERE inventory IN ('reserved','sold')) = p.supplied AS balanced
            FROM flow.products p LEFT JOIN flow.orders o USING(sku)
            GROUP BY p.sku ORDER BY p.sku""").fetchall()


@router.post("/products", status_code=201)
def create(body: Product):
    with pool.connection() as db:
        row = db.execute(
            """INSERT INTO flow.products(sku,name,supplied,available)
             VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING *""",
            (body.sku, body.name.strip(), body.stock, body.stock),
        ).fetchone()
        if not row:
            raise HTTPException(409, "SKU exists. Choose a different code.")
        return row


@router.post("/orders", status_code=202)
def submit(body: Checkout):
    with pool.connection() as db:
        required(
            db.execute(
                "SELECT sku FROM flow.products WHERE sku=%s", (body.sku,)
            ).fetchone(),
            "Product not found",
        )
        fresh = db.execute(
            """INSERT INTO flow.orders(request_id,sku,buyer,scenario) VALUES(%s,%s,%s,%s)
             ON CONFLICT(request_id) DO NOTHING RETURNING *""",
            (body.request_id, body.sku, body.buyer, body.scenario),
        ).fetchone()
        if not fresh:
            old = db.execute(
                "SELECT * FROM flow.orders WHERE request_id=%s", (body.request_id,)
            ).fetchone()
            if any(
                old[field] != getattr(body, field)
                for field in ("sku", "buyer", "scenario")
            ):
                raise HTTPException(
                    409, "A different order already uses this request ID"
                )
            return old
        audit(db, fresh["id"], "orders", "Checkout accepted")
        enqueue(db, fresh["id"], "claim")
        return fresh


@router.get("/orders")
def recent(parked: bool = False):
    with pool.connection() as db:
        return db.execute(
            """SELECT o.*,s.name, (p.order_id IS NOT NULL) stalled
          FROM flow.orders o JOIN flow.products s ON s.sku=o.sku
          LEFT JOIN (SELECT DISTINCT order_id FROM flow.jobs WHERE state='dead') p ON p.order_id=o.id
          WHERE NOT %s OR p.order_id IS NOT NULL
          ORDER BY CASE WHEN %s THEN o.created END ASC, o.created DESC, o.id DESC LIMIT 50""",
            (parked, parked),
        ).fetchall()


@router.get("/orders/{oid}")
def inspect(oid: UUID):
    with pool.connection() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        order = required(
            db.execute(
                """SELECT o.*,s.name,n.message AS notification
           FROM flow.orders o JOIN flow.products s ON s.sku=o.sku
           LEFT JOIN flow.notifications n ON n.order_id=o.id
           WHERE o.id=%s""",
                (oid,),
            ).fetchone()
        )
        order["timeline"] = db.execute(
            "SELECT * FROM flow.timeline WHERE order_id=%s ORDER BY seq", (oid,)
        ).fetchall()
        order["ledger"] = db.execute(
            "SELECT kind,created FROM flow.ledger WHERE order_id=%s ORDER BY created",
            (oid,),
        ).fetchall()
        order["jobs"] = db.execute(
            "SELECT task,state,attempts,replays FROM flow.jobs WHERE order_id=%s ORDER BY id",
            (oid,),
        ).fetchall()
        return order


@router.post("/orders/{oid}/replay")
def replay(oid: UUID):
    with pool.connection() as db:
        updated = db.execute(
            """UPDATE flow.jobs SET state='pending', attempts=0, replays=replays+1, next_run=now(),
           published_until=NULL WHERE order_id=%s AND state='dead' RETURNING task""",
            (oid,),
        ).fetchone()
        if not updated:
            raise HTTPException(409, "No parked task for this order")
        audit(db, oid, "orders", "Operator replayed the parked task")
        return updated
