-- Control total per present region versus the manifest, with an integer tolerance:
--   |actual - expected| * 10000 <= MAX(abs_cents * 10000, |expected| * bps)
-- Null amounts are excluded from the sum (and caught by non_null.sql).
SELECT p.region,
       m.control_total_cents                     AS expected_cents,
       COALESCE(s.actual_cents, 0)               AS actual_cents,
       COALESCE(s.actual_cents, 0) - m.control_total_cents AS diff_cents,
       CASE WHEN ABS(COALESCE(s.actual_cents, 0) - m.control_total_cents) * 10000
                 <= MAX(:abs_cents * 10000, ABS(m.control_total_cents) * :bps)
            THEN 1 ELSE 0 END                    AS within_tolerance
FROM partitions AS p
JOIN manifests AS m
  ON m.business_date = p.business_date AND m.region = p.region
LEFT JOIN (
    SELECT region, SUM(amount_cents) AS actual_cents
    FROM sales
    WHERE business_date = :business_date
    GROUP BY region
) AS s ON s.region = p.region
WHERE p.business_date = :business_date
ORDER BY p.region;
