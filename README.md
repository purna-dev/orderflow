# OrderFlow

[![Verify OrderFlow](https://github.com/purna-dev/orderflow/actions/workflows/verify.yml/badge.svg)](https://github.com/purna-dev/orderflow/actions/workflows/verify.yml)

**What happens when a payment succeeds but the reply never arrives?** Place a test order, lose the payment reply and inspect both attempts. The timeline should show one charge and one sold unit.

OrderFlow is a standalone checkout simulator with a React and TypeScript console, a FastAPI service, PostgreSQL and optional RabbitMQ workers. It includes a product catalog and a simulated ledger and receipt inbox. No external payment or messaging account is needed.

## Run locally

Install Git and Docker with Compose v2. From PowerShell or a terminal, run the following.

```sh
git clone https://github.com/purna-dev/orderflow.git
cd orderflow
docker compose up --build -d --wait
docker compose ps
```

Open [the checkout console](http://127.0.0.1:8010) or [the API explorer](http://127.0.0.1:8010/docs). The compact stack starts a database, an API serving the web bundle and a single worker. Stop with `docker compose down`. A named volume keeps your orders.

### First experiment

1. Click **Add product**. Create a product with code `DEMO-01` and five units.
2. Select **Lost payment reply** and **Place order**. Look for the message confirming the existing charge. Open **Worker attempts**. The payment task should have two attempts.
3. Click **Retry same request**. The API returns the original order ID. The stock counter stays unchanged.
4. Choose **Failure after payment** and place a new order. A refund restores the reserved unit.
5. Choose **Payment outage**. After three failures open **Show parked orders**, select the order and choose **Restore and replay**. Observe the receipt and the replay count.

| Scenario | Expected ledger | Final inventory |
| --- | --- | --- |
| Successful payment | One charge | Sold |
| Card declined | Empty | Released |
| Lost payment reply | One charge after retry | Sold |
| Failure after payment | One charge and one refund | Released |
| Payment outage | Empty until replay, then one charge | Reserved until replay, then sold |
| Any scenario without stock | Empty | Unavailable |

## Distributed mode

Stop compact mode first. The overlay turns the polling worker into an outbox relay and starts RabbitMQ plus separate inventory, payments and notifications consumers.

```sh
docker compose down
docker compose -f compose.yaml -f compose.distributed.yaml up --build -d --wait
```

The browser URL stays the same. Run `python ops/smoke.py` with Python 3.12 to exercise all five scenarios. It creates a fresh product, resubmits every request and verifies three sold and two available units. Stop with the same pair of Compose files.

```sh
docker compose -f compose.yaml -f compose.distributed.yaml down
```

## High-level design

```mermaid
flowchart TD
    UI["React console"] --> API["FastAPI"]
    API --> DB[("PostgreSQL")]
    DB --> Relay["Outbox relay"]
    Relay --> Broker["RabbitMQ"]
    Broker --> I["Inventory worker"]
    Broker --> P["Payment worker"]
    Broker --> N["Notification worker"]
    I --> DB
    P --> DB
    N --> DB
```

The compact worker polls the same durable jobs directly. Both modes share a PostgreSQL database. Separate processes make worker restarts and duplicate deliveries observable. A real payment provider also needs an external idempotency key and reconciliation after timeouts.

## Low-level design

- [HTTP commands](orderflow/api.py) bind each checkout to a client-generated UUID. Reusing the UUID with a different buyer, SKU or scenario returns 409. The order, first job and timeline entry commit together.
- [Inventory and saga](orderflow/saga.py) reserve a unit with a conditional update. A failed shipment schedules a refund before release. Each handler checks its expected state and commits its effect and next job together. A failed handler rolls back to a savepoint before scheduling a retry.
- [Worker transport](orderflow/worker.py) uses publisher confirmation and a 20-second publication lease. An unacknowledged task may arrive again. The consumer locks its specific job and acknowledges after the transaction completes. A completed job is a no-op on redelivery.
- [Database constraints](platform_api/schema.sql) limit each order to one charge, one refund and one receipt. The catalog checks that supplied units equal available plus reserved plus sold units in one query.
- [React console](web/src/checkout.tsx) generates an ID for each new intent, retains it across an unsuccessful submission and uses the original ID for a deliberate retry. It polls the selected trace and lists parked jobs separately from recent orders.

### API contract

All routes below use `/api/v1`. An HTTP 202 means that checkout was accepted. Wait for the trace to show a terminal state and receipt.

| Route | Purpose |
| --- | --- |
| GET /products | Product availability and balance |
| POST /products | Create a SKU with a name and starting stock from 1 through 10,000 |
| POST /orders | Submit one unit with a request ID, buyer, SKU and scenario |
| GET /orders | Latest 50 orders. Add `?parked=true` for the 50 oldest unresolved orders |
| GET /orders/{id} | Consistent snapshot of job attempts, events, ledger and receipt |
| POST /orders/{id}/replay | Resume a parked job. Only one concurrent replay can win |

Example request body for `POST /api/v1/orders` on a seeded product.

```json
{
  "request_id": "2879d5eb-115a-422b-b297-18752ccf6852",
  "sku": "HDP-01",
  "buyer": "asha",
  "scenario": "lost_reply"
}
```

## Testing and operations

[GitHub Actions](.github/workflows/verify.yml) runs PostgreSQL tests, builds Docker images, drives checkout at two browser widths and verifies broker delivery. To run the [integration suite](tests/test_orderflow.py) locally, use Python 3.12, install `python -m pip install -r requirements.txt pytest` and set `DATABASE_URL` to a dedicated disposable PostgreSQL 16 database with no workers. Run `python -m pytest -q`.

The API binds to loopback in Compose. For local debugging use `docker compose logs --tail=80 api worker` and [health](http://127.0.0.1:8010/health). For a separate environment, use a new database, private credentials and a strong `OPERATOR_TOKEN`. An optional distinct `VIEWER_TOKEN` grants GET access when the operator key is set. Use the Dockerfile for the API and the same image with `python -m orderflow.worker all` for a compact background worker. Add identity, access controls, monitoring, backups and rate limits before public use.

This standalone edition adapts the checkout workflow from [LastUnit](https://github.com/purna-dev/lastunit). It needs no sibling repository. Use a separate database so its catalog stays isolated.
