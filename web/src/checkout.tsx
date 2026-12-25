import { useEffect, useState } from "react";
import { ArrowRight, Check, RotateCcw, Route, Plus } from "lucide-react";
import {
  api,
  useLive,
  useAction,
  fmt,
  scenarios,
  type Order,
  type Product,
  type Trace,
} from "./api";

export function Checkout() {
  const {
    data: catalog,
    error,
    refresh,
  } = useLive<Product[]>("products", 1700);
  const [sku, choose] = useState("");
  const [buyer, setBuyer] = useState("asha");
  const [mode, scenario] = useState("success");
  const [adding, add] = useState(false);
  const [id, select] = useState("");
  const [intent, reset] = useState(() => crypto.randomUUID());
  const { busy, notice, failed, run } = useAction();
  const product = catalog?.find((p) => p.sku === sku) || catalog?.[0];
  return (
    <>
      <section className="panel">
        <div className="line">
          <h2>{adding ? "New product" : "Place a test order"}</h2>
          <button className="link" disabled={busy} onClick={() => add(!adding)}>
            {adding ? (
              "Back to checkout"
            ) : (
              <>
                <Plus size={15} />
                Add product
              </>
            )}
          </button>
        </div>
        {adding ? (
          <form
            key="add"
            className="checkout"
            onSubmit={(e) => {
              e.preventDefault();
              const data = new FormData(e.currentTarget);
              run(async () => {
                const p = await api<Product>("products", {
                  sku: String(data.get("sku")).toUpperCase(),
                  name: data.get("name"),
                  stock: Number(data.get("stock")),
                });
                await refresh();
                choose(p.sku);
                add(false);
                reset(crypto.randomUUID());
                return "Product created";
              });
            }}
          >
            <label>
              Product name
              <input name="name" required maxLength={60} />
            </label>
            <label>
              Product code
              <input
                name="sku"
                required
                maxLength={24}
                pattern="[A-Za-z0-9\-]+"
              />
            </label>
            <label>
              Stock
              <input
                name="stock"
                required
                type="number"
                defaultValue="5"
                min={1}
                max={10000}
              />
            </label>
            <button disabled={busy}>Create product</button>
          </form>
        ) : (
          <form
            key="order"
            className="checkout"
            onChange={() => reset(crypto.randomUUID())}
            onSubmit={(e) => {
              e.preventDefault();
              if (!product) return;
              run(async () => {
                const placed = await api<Order>("orders", {
                  request_id: intent,
                  sku: product.sku,
                  buyer,
                  scenario: mode,
                });
                select(placed.id);
                reset(crypto.randomUUID());
                await refresh();
                return "Accepted · #" + placed.id.slice(0, 8);
              });
            }}
          >
            <label>
              Product
              <select
                disabled={busy}
                value={product?.sku || ""}
                onChange={(e) => choose(e.target.value)}
              >
                {catalog?.map((p) => (
                  <option key={p.sku} value={p.sku}>
                    {p.name} · {p.sku}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Buyer ID
              <input
                disabled={busy}
                required
                pattern="[A-Za-z0-9_\-]+"
                maxLength={36}
                value={buyer}
                onChange={(e) => setBuyer(e.target.value)}
              />
            </label>
            <label>
              Checkout scenario
              <select
                disabled={busy}
                value={mode}
                onChange={(e) => scenario(e.target.value)}
              >
                {Object.entries(scenarios).map(([key, label]) => (
                  <option key={key} value={key}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <button disabled={busy || !product}>
              Place order <ArrowRight size={15} />
            </button>
          </form>
        )}
        {!adding && product && (
          <div className="line stock">
            <span>
              {product.available} available · {product.reserved} reserved ·{" "}
              {product.sold} sold
            </span>
            <span className="tag">
              {product.balanced ? "Balanced" : "Check stock"}
            </span>
          </div>
        )}
        {(error || notice) && (
          <p role="status" className={error || failed ? "err" : "result"}>
            {error || notice}
          </p>
        )}
      </section>
      <div className="lower">
        <Orders id={id} select={select} />
      </div>
    </>
  );
}
function Orders({ id, select }: { id: string; select: (id: string) => void }) {
  const [parked, showParked] = useState(false);
  const {
    data: list,
    error,
    refresh: reloadOrders,
  } = useLive<Order[]>(parked ? "orders?parked=true" : "orders");
  const {
    data: o,
    error: problem,
    refresh,
  } = useLive<Trace>(id ? "orders/" + id : "", 1100);
  const { busy, notice, run } = useAction();
  useEffect(() => {
    showParked(false);
    void reloadOrders();
  }, [id]);
  useEffect(() => {
    if (!id && list?.[0]) select(list[0].id);
  }, [list, id]);
  return (
    <>
      <div className="grid orders">
        <section className="panel">
          <div className="line">
            <h2>{parked ? "Parked orders" : "Recent orders"}</h2>
          </div>
          <button
            className="link"
            disabled={busy}
            onClick={() => showParked(!parked)}
          >
            {parked ? "Show recent orders" : "Show parked orders"}
          </button>
          {error && <p className="err">{error}</p>}
          <div className="stack">
            {list?.map((r) => (
              <button
                key={r.id}
                className={"record " + (id === r.id ? "selected" : "")}
                disabled={busy}
                onClick={() => select(r.id)}
              >
                <div>
                  <b>{r.buyer}</b>
                  <small>
                    {scenarios[r.scenario]} · {fmt(r.created)}
                  </small>
                </div>
                <span className={"tag " + r.status}>
                  {r.stalled ? "Parked" : r.status}
                </span>
              </button>
            ))}
          </div>
          {list?.length === 0 && (
            <p>
              {parked ? "No parked orders." : "Place your first order above."}
            </p>
          )}
        </section>
        <section className="panel">
          {problem && <p className="err">{problem}</p>}
          {o ? (
            <>
              <div className="line">
                <h2>{o.name}</h2>
                <span className="mono">#{o.id.slice(0, 8)}</span>
              </div>
              <p>
                {o.buyer} · {scenarios[o.scenario]}
              </p>
              <p className="hint">
                {o.notification
                  ? "Demo inbox · " + o.notification
                  : "Receipt pending"}
              </p>
              <div className="stats">
                <span>
                  Inventory<b>{o.inventory}</b>
                </span>
                <span>
                  Charges
                  <b>{o.ledger.filter((x) => x.kind === "charge").length}</b>
                </span>
                <span>
                  Refunds
                  <b>{o.ledger.filter((x) => x.kind === "refund").length}</b>
                </span>
              </div>
              <h3>Event timeline</h3>
              <ol>
                {o.timeline.map((e, i) => (
                  <li key={i}>
                    <i>
                      <Check size={12} />
                    </i>
                    <div>
                      <b>{e.event}</b>
                      <small>
                        {e.role} · {fmt(e.created)}
                      </small>
                    </div>
                  </li>
                ))}
              </ol>
              {o.jobs.some((j) => j.state === "dead") && (
                <button
                  disabled={busy}
                  onClick={() =>
                    run(async () => {
                      await api("orders/" + o.id + "/replay", {});
                      await Promise.all([refresh(), reloadOrders()]);
                    })
                  }
                >
                  <RotateCcw size={15} />
                  Restore and replay
                </button>
              )}
              <button
                className="link"
                disabled={busy}
                onClick={() =>
                  run(async () => {
                    const res = await api<Order>("orders", {
                      sku: o.sku,
                      buyer: o.buyer,
                      scenario: o.scenario,
                      request_id: o.request_id,
                    });
                    if (res.id !== o.id) throw Error("The order ID changed.");
                    return "Same order returned · no duplicate";
                  })
                }
              >
                Retry same request
              </button>
              <p role="status">{notice}</p>
              <details>
                <summary>Worker attempts</summary>
                {o.jobs.map((j) => (
                  <p key={j.task}>
                    {j.task} · {j.attempts} · {j.state}
                    {j.replays > 0 && " · replays " + j.replays}
                  </p>
                ))}
              </details>
            </>
          ) : (
            <div className="empty">
              <Route />
              <h3>Select an order</h3>
              <p>Track the inventory, payment and notification events here.</p>
            </div>
          )}
        </section>
      </div>
    </>
  );
}
