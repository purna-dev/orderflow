"""Tests run against a disposable PostgreSQL instance with workers stopped."""

import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from orderflow.saga import handle
from orderflow.worker import poll
from platform_api import main
from platform_api.db import pool


@pytest.fixture(scope="session")
def api():
    with TestClient(main.app, base_url="http://testserver/api/v1/") as client:
        yield client


def new_product(api, stock=1):
    sku = uuid4().hex[:10].upper()
    reply = api.post("products", json={"sku": sku, "name": "Test item", "stock": stock})
    assert reply.status_code == 201
    return sku


def catalog(api, sku):
    return next(p for p in api.get("products").json() if p["sku"] == sku)


def intent(sku, scenario="success"):
    return {
        "sku": sku,
        "buyer": "asha",
        "request_id": str(uuid4()),
        "scenario": scenario,
    }


def drain(api, oid):
    for _ in range(14):
        with pool.connection() as db:
            db.execute("UPDATE flow.jobs SET next_run=now() WHERE order_id=%s", (oid,))
        poll()
        data = api.get("orders/" + oid).json()
        if all(j["state"] != "pending" for j in data["jobs"]):
            return data
    pytest.fail("Order did not settle")


@pytest.mark.parametrize(
    "scenario,final,ledger,remaining",
    [
        ("success", "complete", ["charge"], 0),
        ("decline", "cancelled", [], 1),
        ("lost_reply", "complete", ["charge"], 0),
        ("fulfilment_error", "cancelled", ["charge", "refund"], 1),
        ("outage", "complete", ["charge"], 0),
    ],
)
def test_checkout(api, scenario, final, ledger, remaining):
    sku = new_product(api)
    cmd = intent(sku, scenario)
    order = api.post("orders", json=cmd)
    assert order.status_code == 202
    oid = order.json()["id"]
    trace = drain(api, oid)
    if scenario == "outage":
        assert trace["notification"] is None and trace["inventory"] == "reserved"
        assert (
            trace["jobs"][-1]["state"] == "dead" and trace["jobs"][-1]["attempts"] == 3
        )
        assert oid in {o["id"] for o in api.get("orders?parked=true").json()}
        with ThreadPoolExecutor(2) as threads:
            results = list(
                threads.map(lambda _: api.post(f"orders/{oid}/replay"), range(2))
            )
        assert sorted(r.status_code for r in results) == [200, 409]
        trace = drain(api, oid)
        assert trace["jobs"][1]["replays"] == 1
    assert trace["notification"] == trace["status"] == final
    assert [r["kind"] for r in trace["ledger"]] == ledger
    if scenario == "lost_reply":
        assert trace["jobs"][1]["attempts"] == 2
    assert api.post("orders", json=cmd).json()["id"] == oid
    assert api.post("orders", json={**cmd, "buyer": "other"}).status_code == 409
    product = catalog(api, sku)
    assert (
        product["balanced"]
        and product["available"] == remaining
        and product["reserved"] == 0
    )
    assert api.post(f"orders/{oid}/replay").status_code == 409


def test_duplicate_requests(api):
    cmd = intent(new_product(api))
    barrier = Barrier(10, timeout=15)

    def submit(_):
        barrier.wait()
        return api.post("orders", json=cmd).json()["id"]

    with ThreadPoolExecutor(10) as threads:
        ids = set(threads.map(submit, range(10)))
    assert len(ids) == 1
    trace = drain(api, ids.pop())
    assert len(trace["ledger"]) == 1 and len(trace["jobs"]) == 4


def test_competing_jobs_for_the_last_unit(api):
    sku = new_product(api)
    ids = [api.post("orders", json=intent(sku)).json()["id"] for _ in range(8)]
    with pool.connection() as db:
        jobs = db.execute(
            "SELECT id FROM flow.jobs WHERE task='claim' AND state='pending'"
        ).fetchall()
    assert len(jobs) == 8
    with ThreadPoolExecutor(8) as threads:
        assert all(threads.map(lambda j: handle(j["id"], "inventory"), jobs))
    traces = [drain(api, oid) for oid in ids]
    assert sum(t["notification"] == "sold_out" for t in traces) == 7
    assert sum(len(t["ledger"]) for t in traces) == 1
    product = catalog(api, sku)
    assert product["balanced"] and product["sold"] == 1


def test_invalid_checkout(api):
    assert api.post("orders", json=intent("MISSING")).status_code == 404
    assert api.post("orders", json=intent("HDP-01", "bad")).status_code == 422
    assert (
        api.post("products", json={"sku": "X", "name": "Test", "stock": 0}).status_code
        == 422
    )
    assert (
        api.post(
            "products", json={"sku": "HDP-01", "name": "Test", "stock": 2}
        ).status_code
        == 409
    )


def test_permissions(api, monkeypatch):
    monkeypatch.setattr(main, "KEY", "operator")
    monkeypatch.setattr(main, "VIEW", "read")
    h = {"Authorization": "Bearer read"}
    assert api.get("orders").status_code == 401
    assert api.get("orders", headers=h).status_code == 200
    assert api.post("orders", json=intent("HDP-01"), headers=h).status_code == 403


def test_consumer_waits_for_publisher(api):
    oid = api.post("orders", json=intent(new_product(api))).json()["id"]
    with ThreadPoolExecutor(1) as threads:
        with pool.connection() as relay:
            job = relay.execute(
                "SELECT id FROM flow.jobs WHERE order_id=%s FOR UPDATE", (oid,)
            ).fetchone()["id"]
            pending = threads.submit(handle, job, "inventory")
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if relay.execute(
                    "SELECT 1 FROM pg_stat_activity WHERE pg_backend_pid()=ANY(pg_blocking_pids(pid))"
                ).fetchone():
                    break
                time.sleep(0.02)
            assert not pending.done()
        assert pending.result(timeout=6)
    assert not handle(job, "inventory")
    assert drain(api, oid)["status"] == "complete"
