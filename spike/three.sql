-- One plan of the three-way join, under the advice in :advice.
LOAD 'pg_plan_advice';
SET statement_timeout = '2s';
SET pg_plan_advice.advice = :'advice';
EXPLAIN (ANALYZE, BUFFERS, TIMING OFF, SUMMARY OFF, PLAN_ADVICE)
SELECT o.id, c.name, i.quantity
FROM orders o
JOIN customers c ON c.id = o.customer_id
JOIN order_items i ON i.order_id = o.id
WHERE o.status = 'returned' AND c.country = 'TH';
