-- A small skewed dataset, the same rows on every build: random() is
-- seeded, and every INSERT reads generate_series in order.
\set ON_ERROR_STOP on
SELECT setseed(0.42);

CREATE TABLE customers (
    id      integer PRIMARY KEY,
    name    text NOT NULL,
    country text NOT NULL
);

CREATE TABLE orders (
    id          integer PRIMARY KEY,
    customer_id integer NOT NULL REFERENCES customers (id),
    status      text NOT NULL,
    created_at  date NOT NULL,
    total       numeric(10, 2) NOT NULL
);

INSERT INTO customers
SELECT n,
       'customer ' || n,
       CASE WHEN random() < 0.7 THEN 'US'
            WHEN random() < 0.5 THEN 'DE'
            ELSE 'TH' END
FROM generate_series(1, 20000) AS n;

-- 1% of orders are returned; a few customers place most orders.
INSERT INTO orders
SELECT n,
       1 + floor(20000 * power(random(), 3))::integer,
       CASE WHEN random() < 0.01 THEN 'returned'
            WHEN random() < 0.10 THEN 'open'
            ELSE 'shipped' END,
       DATE '2025-01-01' + (n / 1000),
       round((random() * 500)::numeric, 2)
FROM generate_series(1, 400000) AS n;

CREATE INDEX orders_customer_id_idx ON orders (customer_id);
CREATE INDEX orders_status_idx ON orders (status);

-- ANALYZE samples 300 rows per unit of this target, at random. At
-- 10000 the sample is larger than either table, so it reads every row
-- and two builds get the same statistics, hence the same estimates.
SET default_statistics_target = 10000;
VACUUM (FREEZE, ANALYZE);

SELECT relname, relpages, reltuples::bigint
FROM pg_class
WHERE relname IN ('customers', 'orders')
ORDER BY relname;

-- Third table for the three-way join: three items per order.
CREATE TABLE order_items (
    order_id   integer NOT NULL REFERENCES orders (id),
    line       integer NOT NULL,
    product_id integer NOT NULL,
    quantity   integer NOT NULL,
    PRIMARY KEY (order_id, line)
);

INSERT INTO order_items
SELECT o, l, 1 + floor(2000 * random())::integer, 1 + floor(5 * random())::integer
FROM generate_series(1, 400000) AS o, generate_series(1, 3) AS l;

VACUUM (FREEZE, ANALYZE) order_items;

-- Every page in shared buffers, so no run is a first, cold one.
CREATE EXTENSION pg_prewarm;
SELECT count(pg_prewarm(c.oid)) AS relations_warmed
FROM pg_class c
WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'i');
