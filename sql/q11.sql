-- Q11: Number of raw rows with timestamps stamped in UTC
-- Detected by ISO-8601 UTC format (YYYY-MM-DDTHH:MM:SSZ) and cross-checked vs source_system.
SELECT
    COUNT(*) AS raw_rows,
    COUNT(*) FILTER (WHERE regexp_matches(created_at, '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$')) AS utc_rows_by_format,
    COUNT(*) FILTER (WHERE source_system = 'legacy_pos') AS legacy_pos_rows,
    COUNT(*) FILTER (WHERE regexp_matches(created_at, '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$') <> (source_system = 'legacy_pos')) AS format_vs_source_mismatches
FROM raw_orders;
