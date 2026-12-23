-- Data controls. Every row returned is an exception that is logged and shown in the report.
-- Raw rows are never edited; `clean_positions` applies the documented treatment.

CREATE VIEW deduped AS
SELECT * FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY position_id ORDER BY rowid) AS copy FROM positions)
WHERE copy = 1;

CREATE VIEW exceptions AS
SELECT 'Duplicate position' AS control, position_id AS item, COUNT(*) || ' copies' AS detail,
       'Extra copies dropped' AS treatment
FROM positions GROUP BY position_id HAVING COUNT(*) > 1
UNION ALL
SELECT 'Invalid NAIC designation', position_id, COALESCE(naic, 'missing'), 'Treated as NAIC 6 until fixed'
FROM deduped WHERE naic IS NULL OR naic NOT IN (SELECT naic FROM factors)
UNION ALL
SELECT 'Price outside 40-160% of book', position_id, ROUND(100 * market_value / book_value) || '% of book',
       'Book value used as market value'
FROM deduped WHERE market_value NOT BETWEEN 0.4 * book_value AND 1.6 * book_value
UNION ALL
SELECT 'Valuation older than 95 days', position_id, valuation_date, 'Mark used; needs refresh'
FROM deduped WHERE julianday('{as_of}') - julianday(valuation_date) > 95
UNION ALL
SELECT 'Book value does not tie to ledger', legal_entity || ' / ' || asset_class,
       printf('%+.1f $mm vs ledger', COALESCE(p.book_value, 0) - l.book_value), 'Open: not adjusted'
FROM ledger l LEFT JOIN (SELECT legal_entity, asset_class, SUM(book_value) AS book_value
                         FROM deduped GROUP BY 1, 2) p USING (legal_entity, asset_class)
WHERE ABS(COALESCE(p.book_value, 0) - l.book_value) > 1.0
UNION ALL
SELECT 'Holding missing from ledger', legal_entity || ' / ' || asset_class,
       printf('%.1f $mm', SUM(book_value)), 'Open: not adjusted'
FROM deduped WHERE (legal_entity, asset_class) NOT IN (SELECT legal_entity, asset_class FROM ledger)
GROUP BY legal_entity, asset_class;

CREATE VIEW clean_positions AS
SELECT position_id, legal_entity, asset_class, issuer, sector, geography, currency,
       CASE WHEN naic IN (SELECT naic FROM factors) THEN naic ELSE '6' END AS naic,
       prior_naic, book_value,
       CASE WHEN market_value BETWEEN 0.4 * book_value AND 1.6 * book_value
            THEN market_value ELSE book_value END AS market_value,
       spread_bp, rate_duration, spread_duration, convexity, liquidity_tier, ltv, debt_yield, maturity, is_pik
FROM deduped;
