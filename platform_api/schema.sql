CREATE SCHEMA IF NOT EXISTS flow;
CREATE TABLE IF NOT EXISTS flow.products (
  sku text PRIMARY KEY, name text NOT NULL,
  supplied integer NOT NULL CHECK(supplied>0),
  available integer NOT NULL CHECK(available BETWEEN 0 AND supplied)
);
INSERT INTO flow.products(sku,name,supplied,available) VALUES
  ('HDP-01','Studio headphones',12,12),
  ('KEY-02','Mechanical keyboard',8,8),
  ('MIC-03','Desktop microphone',6,6)
ON CONFLICT (sku) DO NOTHING;
CREATE TABLE IF NOT EXISTS flow.orders (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  request_id uuid NOT NULL UNIQUE,
  sku text NOT NULL REFERENCES flow.products(sku),
  buyer text NOT NULL,
  inventory text NOT NULL DEFAULT 'pending' CHECK(inventory IN
      ('pending','reserved','sold','released','unavailable')),
  scenario text NOT NULL CHECK (scenario IN ('success','decline','lost_reply','fulfilment_error','outage')),
  status text NOT NULL DEFAULT 'queued' CHECK(status IN
    ('queued','paying','paid','refunding','releasing','cancelled','complete','sold_out')),
  created timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS flow.jobs (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  order_id uuid NOT NULL REFERENCES flow.orders(id),
  task text NOT NULL, role text NOT NULL,
  state text NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','done','dead')),
  next_run timestamptz NOT NULL DEFAULT now(), attempts smallint NOT NULL DEFAULT 0,
  published_until timestamptz, replays integer NOT NULL DEFAULT 0, UNIQUE(order_id,task)
);
CREATE INDEX IF NOT EXISTS job_schedule ON flow.jobs(next_run) WHERE state='pending';
CREATE INDEX IF NOT EXISTS parked_jobs ON flow.jobs(order_id) WHERE state='dead';
CREATE INDEX IF NOT EXISTS recent_orders ON flow.orders(created DESC,id DESC);
CREATE TABLE IF NOT EXISTS flow.timeline (
  seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  order_id uuid NOT NULL REFERENCES flow.orders(id),
  event text NOT NULL, role text NOT NULL, created timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS order_history ON flow.timeline(order_id,seq);
CREATE TABLE IF NOT EXISTS flow.ledger (
  order_id uuid NOT NULL REFERENCES flow.orders(id),
  kind text NOT NULL CHECK (kind IN ('charge','refund')),
  created timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (order_id,kind)
);
CREATE TABLE IF NOT EXISTS flow.notifications (
  order_id uuid PRIMARY KEY REFERENCES flow.orders(id), message text NOT NULL
);
