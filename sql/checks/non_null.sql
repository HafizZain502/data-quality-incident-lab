-- Null counts for business fields that must always be filled.
-- customer_id is intentionally absent: guest orders have no customer.
SELECT COALESCE(SUM(order_id IS NULL), 0)     AS order_id,
       COALESCE(SUM(order_ts_utc IS NULL), 0) AS order_ts_utc,
       COALESCE(SUM(amount_cents IS NULL), 0) AS amount_cents
FROM sales
WHERE business_date = :business_date;
