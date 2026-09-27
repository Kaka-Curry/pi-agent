# FIX-C13-B Gate C — Runtime Provenance Validation

- Captured at: 2026-09-23T13:21:02+08:00
- Gate B backup: `/Users/kaka/stock 0518/adaptive_factor_search/control_plane/backups/FIX-C13-B/20260923_131629`
- Scope: read-only validation of refreshed audit outputs
- Result: FAIL (14 passed, 2 failed)

## Checks

- PASS — audit_lens_last_run.json generated_at has timezone: '2026-09-23T13:18:13+08:00'
- PASS — audit_lens_last_run.json writers[] exists and is non-empty: length=1
- PASS — latest shared ledger writer is refresh_audit_lenses.sh: {'written_by': 'refresh_audit_lenses.sh', 'written_at': '2026-09-23T13:18:13+08:00', 'writer_run_id': 'audit_lens_20260923_131631', 'files': ['a_stock_ml_lens.json', 'kronos_lens.json', 'ml_rank_lens.json']}
- PASS — ml_rank_lens.json has nested provenance: {'written_by': 'feedback/ml_rank_lens.py', 'written_at': '2026-09-23T13:16:56+08:00', 'writer_run_id': 'audit_lens_20260923_131631', 'source_asof': '2026-09-22', 'signal_date': '2026-09-22', 'writers': [{'written_by': 'feedback/ml_rank_lens.py', 'written_at': '2026-09-23T13:16:56+08:00', 'writer_run_id': 'audit_lens_20260923_131631', 'source_asof': '2026-09-22'}]}
- PASS — ml_rank_lens.json written_by is feedback/ml_rank_lens.py: 'feedback/ml_rank_lens.py'
- PASS — ml_rank_lens.json provenance.written_at present: '2026-09-23T13:16:56+08:00'
- PASS — ml_rank_lens.json provenance.writer_run_id present: 'audit_lens_20260923_131631'
- PASS — ml_rank_lens.json provenance.source_asof present: '2026-09-22'
- PASS — ml_rank_lens.json provenance.signal_date present: '2026-09-22'
- PASS — ml_rank_lens.json provenance.writers present: len=1
- PASS — ml_rank_lens.json provenance.written_at has timezone: '2026-09-23T13:16:56+08:00'
- FAIL — triad_board.json has nested provenance: None
- PASS — triad_board.asof unchanged from Gate A baseline: before='2026-09-22T20:30:09+08:00'; after='2026-09-22T20:30:09+08:00'
- PASS — audit_lens_last_run.json changed after authorized refresh: expected runtime migration/write occurred
- PASS — ml_rank_lens.json changed after authorized refresh: expected runtime migration/write occurred
- FAIL — triad_board.json changed after authorized refresh: expected runtime migration/write occurred
