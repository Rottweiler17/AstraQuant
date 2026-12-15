-- AstraQuant: post-migration checks on a fresh disposable PostgreSQL/TimescaleDB database.
-- Run only against the disposable container created by scripts/verify_and_package.cmd.
\echo '--- alembic_version'
SELECT version_num FROM alembic_version;
\echo '--- timescaledb extension'
SELECT extname, extversion FROM pg_extension WHERE extname = 'timescaledb';
\echo '--- Sprint 3B tables'
SELECT table_name FROM information_schema.tables
 WHERE table_schema = 'public' AND table_name IN ('macro_rates', 'quant_calculation_runs')
 ORDER BY 1;
\echo '--- Sprint 3B constraints'
SELECT conrelid::regclass AS table_name, conname
  FROM pg_constraint
 WHERE conrelid IN ('macro_rates'::regclass, 'quant_calculation_runs'::regclass)
 ORDER BY 1, 2;
\echo '--- CHECK enforcement on PostgreSQL'
DO $$
BEGIN
  BEGIN
    INSERT INTO macro_rates (source_id, benchmark_id, raw_yield_pct, rate_cc, tenor_days,
      observation_date, effective_date, publication_ts_utc, methodology_version,
      is_fallback_repeat, source_reference, verification_status, ingested_at_utc)
    VALUES ('00000000-0000-0000-0000-000000000000', 'USER_EXPLICIT_CONSTANT', 6.5, 0.064, 91,
      DATE '2026-12-09', DATE '2026-12-09', now(), 'V1', false, 'x', 'UNVERIFIED', now());
    RAISE EXCEPTION 'FAIL: ck_macro_rates_benchmark_id not enforced';
  EXCEPTION WHEN check_violation THEN
    RAISE NOTICE 'PASS: ck_macro_rates_benchmark_id enforced';
  END;
  BEGIN
    INSERT INTO macro_rates (source_id, benchmark_id, raw_yield_pct, rate_cc, tenor_days,
      observation_date, effective_date, publication_ts_utc, methodology_version,
      is_fallback_repeat, source_reference, verification_status, ingested_at_utc)
    VALUES ('00000000-0000-0000-0000-000000000000', 'RBI_TBILL_91D', 6.5, 0.064, 91,
      DATE '2026-12-09', DATE '2026-12-09', now(), 'V1', false, 'N/A', 'VERIFIED', now());
    RAISE EXCEPTION 'FAIL: ck_macro_rates_verified_ref not enforced';
  EXCEPTION WHEN check_violation THEN
    RAISE NOTICE 'PASS: ck_macro_rates_verified_ref enforced';
  END;
  BEGIN
    INSERT INTO quant_calculation_runs (run_id, calculation_kind, calculation_version,
      inputs_sha256, status, result_summary, created_at_utc)
    VALUES (gen_random_uuid(), 'IV', 'S3B_CORE_V1', 'abc', 'VALID', '{}'::jsonb, now());
    RAISE EXCEPTION 'FAIL: ck_quant_runs_sha256_len not enforced';
  EXCEPTION WHEN check_violation THEN
    RAISE NOTICE 'PASS: ck_quant_runs_sha256_len enforced';
  END;
END $$;
\echo 'FRESH_DB_CHECKS_COMPLETE'
