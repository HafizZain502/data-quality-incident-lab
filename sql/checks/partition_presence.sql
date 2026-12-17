-- Required regions with no loaded partition for the business date.
-- A partition that loaded zero rows counts as present.
SELECT r.region
FROM required_regions AS r
LEFT JOIN partitions AS p
  ON p.region = r.region AND p.business_date = :business_date
WHERE p.region IS NULL
ORDER BY r.region;
