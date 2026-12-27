"""verified-prefix-gate: persistent substrate for AI features — stable
prefix packing, deterministic verification, cost-per-verified-task telemetry.
Zero dependencies. Models are swappable adapters; the substrate persists."""
from prefixgate.core import (CostModel, PrefixPacker, Result, StateStore,
                             TelemetryLedger, VerificationGate)

__version__ = "0.1.0"
__all__ = ["PrefixPacker", "VerificationGate", "TelemetryLedger", "StateStore",
           "CostModel", "Result", "__version__"]