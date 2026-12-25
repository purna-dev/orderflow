import { useState, useEffect } from "react";
import { createRoot } from "react-dom/client";
import { ArrowUpRight, KeyRound, Route } from "lucide-react";
import { api } from "./api";
import "@fontsource-variable/manrope";
import "@fontsource/ibm-plex-mono/500.css";
import "./style.css";
import { Checkout } from "./checkout";
function App() {
  const [health, setHealth] = useState<{
    auth: boolean;
  }>();
  const [ask, setAsk] = useState(false);
  const [key, setKey] = useState("");
  useEffect(() => {
    const login = () => setAsk(true);
    addEventListener("need-key", login);
    function check() {
      api<{ auth: boolean }>("/health")
        .then((h) => {
          setHealth(h);
          if (h.auth && !sessionStorage.getItem("orderflow-key")) login();
        })
        .catch(() => setHealth(undefined));
    }
    check();
    const timer = setInterval(check, 15000);
    return () => {
      clearInterval(timer);
      removeEventListener("need-key", login);
    };
  }, []);
  return (
    <>
      <header>
        <div className="bar shell">
          <div className="brand">
            <Route size={25} strokeWidth={2.6} />
            OrderFlow
          </div>
          <div className="right">
            <small className={health ? "connected" : "disconnected"}>
              {health ? "API online" : "Connecting"}
            </small>
            {health?.auth && (
              <button
                aria-label="Change access key"
                onClick={() => setAsk(true)}
              >
                <KeyRound size={16} />
              </button>
            )}
          </div>
        </div>
      </header>
      <main className="shell">
        <div className="intro">
          <div>
            <div className="eyebrow">Order operations</div>
            <h1>Checkout trace</h1>
            <p>
              Place an order and follow inventory, payments and receipts across
              workers.
            </p>
          </div>
          <a className="docs" href="/docs" target="_blank" rel="noreferrer">
            API docs <ArrowUpRight size={15} />
          </a>
        </div>
        {ask ? (
          <form
            className="panel inline"
            onSubmit={(e) => {
              e.preventDefault();
              sessionStorage.setItem("orderflow-key", key);
              setAsk(false);
              setKey("");
              location.reload();
            }}
          >
            <label>
              Demo access key
              <input
                type="password"
                value={key}
                onChange={(e) => setKey(e.target.value)}
                required
              />
            </label>
            <button>Connect</button>
          </form>
        ) : (
          <Checkout />
        )}
        <footer>Simulated orders · No real charges or messages</footer>
      </main>
    </>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
