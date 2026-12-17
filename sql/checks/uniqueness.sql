-- order_id must be unique across all regions of a business date.
SELECT order_id, COUNT(*) AS copies
FROM sales
WHERE business_date = :business_date
  AND order_id IS NOT NULL
GROUP BY order_id
HAVING COUNT(*) > 1
ORDER BY order_id;
