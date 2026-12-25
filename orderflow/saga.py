"""Transactional outbox and state machine. Task handlers execute in independently runnable workers."""

from platform_api.db import audit, pool

ROLES = {
    "claim": "inventory",
    "pay": "payments",
    "ship": "inventory",
    "refund": "payments",
    "release": "inventory",
    "notify": "notifications",
}
EXPECTED = {
    "claim": "queued",
    "pay": "paying",
    "ship": "paid",
    "refund": "refunding",
    "release": "releasing",
}
LIMIT = 3


def enqueue(db, oid, task):
    db.execute(
        """INSERT INTO flow.jobs(order_id,task,role) VALUES(%s,%s,%s)
               ON CONFLICT(order_id,task) DO NOTHING""",
        (oid, task, ROLES[task]),
    )


def retry(db, job, reason):
    attempts = job["attempts"] + 1
    state = "dead" if attempts >= LIMIT else "pending"
    db.execute(
        """UPDATE flow.jobs SET attempts=%s,state=%s,published_until=NULL,
               next_run=clock_timestamp()+make_interval(secs=>%s) WHERE id=%s""",
        (attempts, state, 2 ** (attempts - 1), job["id"]),
    )
    audit(
        db,
        job["order_id"],
        job["role"],
        reason + (" · parked for replay" if state == "dead" else " · retry scheduled"),
    )


def handle(job_id, role=None):
    # A delivered ID is specific. Wait for its publisher to commit before acknowledging it.
    with pool.connection() as db:
        job = db.execute(
            """SELECT * FROM flow.jobs WHERE id=%s AND state='pending'
          AND next_run<=now() FOR UPDATE""",
            (job_id,),
        ).fetchone()
        if not job or (role and job["role"] != role):
            return False
        try:
            # A savepoint rolls back partial effects before retry scheduling.
            with db.transaction():
                step(db, job)
        except Exception:
            import logging

            logging.getLogger(__name__).exception("Task %s failed", job_id)
            retry(db, job, "Worker error")
        return True


def step(db, job):
    oid, task, role = job["order_id"], job["task"], job["role"]
    order = db.execute(
        "SELECT * FROM flow.orders WHERE id=%s FOR UPDATE", (oid,)
    ).fetchone()
    scenario = order["scenario"]
    if task in EXPECTED and order["status"] != EXPECTED[task]:
        raise RuntimeError("Unexpected state for task")

    def move(status, message, following):
        db.execute("UPDATE flow.orders SET status=%s WHERE id=%s", (status, oid))
        audit(db, oid, role, message)
        enqueue(db, oid, following)

    def inventory(previous, following):
        row = db.execute(
            "UPDATE flow.orders SET inventory=%s WHERE id=%s AND inventory=%s RETURNING id",
            (following, oid, previous),
        ).fetchone()
        if row is None:
            raise RuntimeError("Inventory transition refused")

    if task == "claim":
        # The conditional write arbitrates concurrent requests for the last unit.
        unit = db.execute(
            """UPDATE flow.products SET available=available-1
            WHERE sku=%s AND available>0 RETURNING sku""",
            (order["sku"],),
        ).fetchone()
        if unit:
            inventory("pending", "reserved")
            move("paying", "Unit reserved for checkout", "pay")
        else:
            inventory("pending", "unavailable")
            move("sold_out", "No stock available", "notify")
    elif task == "ship":
        if scenario == "fulfilment_error":
            move("refunding", "Fulfilment unavailable after charge", "refund")
        else:
            inventory("reserved", "sold")
            move("complete", "Sale completed", "notify")
    elif task == "release":
        inventory("reserved", "released")
        db.execute(
            "UPDATE flow.products SET available=available+1 WHERE sku=%s",
            (order["sku"],),
        )
        move("cancelled", "Unit returned to inventory", "notify")
    elif task == "pay":
        if scenario == "decline":
            move("releasing", "Payment declined", "release")
        elif scenario == "outage" and job["replays"] == 0:
            return retry(db, job, "Simulated payment outage")
        else:
            # The ledger stands in for the provider's durable idempotency record.
            fresh = db.execute(
                """INSERT INTO flow.ledger(order_id,kind) VALUES(%s,'charge')
                ON CONFLICT DO NOTHING RETURNING kind""",
                (oid,),
            ).fetchone()
            if scenario == "lost_reply" and fresh:
                return retry(db, job, "Charge recorded, reply lost")
            move(
                "paid",
                "Payment captured"
                if fresh
                else "Existing charge verified without charging twice",
                "ship",
            )
    elif task == "refund":
        db.execute(
            "INSERT INTO flow.ledger(order_id,kind) VALUES(%s,'refund') ON CONFLICT DO NOTHING",
            (oid,),
        )
        move("releasing", "Refund recorded", "release")
    elif task == "notify":
        db.execute(
            "INSERT INTO flow.notifications VALUES(%s,%s) ON CONFLICT DO NOTHING",
            (oid, order["status"]),
        )
        audit(db, oid, role, "Receipt delivered to the demo inbox")
    else:
        raise RuntimeError("Unknown task")
    db.execute(
        "UPDATE flow.jobs SET state='done',attempts=attempts+1 WHERE id=%s",
        (job["id"],),
    )
