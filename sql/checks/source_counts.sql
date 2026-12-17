-- Loaded rows versus the manifest's expected rows, for partitions that are present.
-- Missing partitions are reported by partition_presence.sql, not here.
SELECT p.region,
       m.expected_rows,
       COALESCE(s.actual_rows, 0) AS actual_rows
FROM partitions AS p
JOIN manifests AS m
  ON m.business_date = p.business_date AND m.region = p.region
LEFT JOIN (
    SELECT region, COUNT(*) AS actual_rows
    FROM sales
    WHERE business_date = :business_date
    GROUP BY region
) AS s ON s.region = p.region
WHERE p.business_date = :business_date
ORDER BY p.region;
