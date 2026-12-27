# Changelog

## 0.1.1 — 2026-12-27
- Added `pyrightconfig.json` (extraPaths at the package root,
  `reportMissingImports: error`) so imports resolve for any cloner/editor —
  fixes the Pylance missing-import diagnostics.
- `VerificationGate` now accepts a structural `PackerProtocol` (prefix /
  digest / pack) instead of a concrete `PrefixPacker`, so duck-typed packers
  type-check cleanly. pyright: 0 errors / 0 warnings.

## 0.1.0 — 2026-12-27
- Initial release: PrefixPacker (immutable prefix / volatile tail + stability
  history), VerificationGate (deterministic pass/fail, bounded retries),
  TelemetryLedger (JSONL; cache hit rate, retry waste, cost per verified task),
  StateStore (atomic persistent JSON state), CostModel (labeled simulation
  prices). Zero dependencies. Simulated live-order before/after benchmark.