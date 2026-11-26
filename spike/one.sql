-- One plan: the advice in :advice (empty for the planner's own choice),
-- executed for real. No timings, so two runs can be compared byte for
-- byte.
LOAD 'pg_plan_advice';
SET statement_timeout = '60s';
SET pg_plan_advice.advice = :'advice';
EXPLAIN (ANALYZE, BUFFERS, TIMING OFF, SUMMARY OFF, PLAN_ADVICE)
SELECT o.id, c.name
FROM orders o
JOIN customers c ON c.id = o.customer_id
WHERE o.status = 'returned';
