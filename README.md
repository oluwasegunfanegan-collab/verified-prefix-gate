# verified-prefix-gate

**A persistent substrate for AI features: stable prefix packing, deterministic
verification gates, and cost-per-verified-task telemetry. Zero dependencies.
Models are swappable adapters; the substrate is what persists.**

If your production AI feature handles live orders, tickets, or events, you
probably have two quiet leaks:

1. **Cache invalidation.** Dynamic payload bytes get templated into your
   system prompt, so the provider's prefix cache never hits. You pay fresh
   prompt prices on every call for rules that never changed.
2. **Unverified completion.** You count a task "done" when the model
   responds — not when the response passes a deterministic check. Retries,
   malformed outputs, and silent failures inflate your true unit cost.

This scaffold fixes both with ~250 lines of stdlib Python you can drop into
any stack in ten minutes.

## The pattern

| Organ | What it does |
|---|---|
| `PrefixPacker` | Locks static rules/schemas as an **immutable prefix**; volatile payloads ride as a **tail**. The prefix digest (the cache key identity) never moves. A `stability()` history records FIRST-RECORD / STABLE / AMENDED — a drifting prefix is a cost defect, never silent. |
| `VerificationGate` | Wraps any model adapter: `call_fn(prompt) -> (response, usage)`, `verify_fn(response) -> bool`. A task counts complete **only on pass**. Bounded retries (default 2). Unverified output never commits. |
| `TelemetryLedger` | Append-only JSONL. Computes **cache hit rate, retry waste, and net cost per verified task** — not raw token spend. |
| `StateStore` | Atomic persistent JSON state. Your feature remembers across restarts; swap models without losing state. |
| `CostModel` | USD-per-1M-token pricing with a cached-prompt discount. Labeled assumptions for simulation/budgeting — plug in your provider's real prices. |

## Quickstart (10 minutes)

```python
from prefixgate import PrefixPacker, VerificationGate, TelemetryLedger, CostModel

RULES = """You are an order-operations assistant.
Respond with JSON: {"order_id": str, "action": str, "quantity": int}.
action ∈ {approve, reject, escalate}. quantity must be positive."""

packer = PrefixPacker(RULES)                     # immutable prefix, locked
ledger = TelemetryLedger("telemetry.jsonl")

def call_fn(prompt):                             # YOUR model adapter here
    resp = my_llm(prompt)                        # any provider, any model
    return resp.text, {"prompt_tokens": resp.usage.prompt_tokens,
                       "completion_tokens": resp.usage.completion_tokens,
                       "cached_tokens": resp.usage.cached_prompt_tokens}

def verify_fn(response):                         # deterministic, no LLM
    r = json.loads(response)
    return r["action"] in ("approve", "reject", "escalate") and r["quantity"] > 0

gate = VerificationGate(call_fn, verify_fn, packer=packer,
                        cost_model=CostModel(1.0, 3.0, 0.1), ledger=ledger)

result = gate.run(json.dumps(live_order), task_id=live_order["order_id"])
if result.passed:
    commit(result.response)                      # verified -> commit
else:
    quarantine(result)                           # unverified -> never commits

print(ledger.summary())                          # cost per VERIFIED task
```

## Before/after benchmark (simulated live orders)

`python examples/live_orders_benchmark.py` runs 200 seeded simulated customer
orders through the **same** provider simulation and verification gate under
two packing strategies. The provider cache is a **simulation** with a frozen,
labeled cost model ($1.00/1M fresh prompt, $0.10/1M cached prompt, $3.00/1M
completion — illustrative assumptions, **not** any specific provider's
billing). The measurement demonstrates the invariant's cost consequence
under the model, reproducibly (seed 20261227):

| Metric (n=200) | Naive (dynamic bytes in the rules) | Stable (immutable prefix + tail) |
|---|---|---|
| Prefix cache hit rate | 8.0% | **99.5%** |
| Verified tasks | 196/200 | 196/200 |
| Retry waste (attempts) | 24 | 24 |
| Total cost | $0.131803 | **$0.032611** |
| **Cost per verified task** | $0.000672 | **$0.000166** (≈4.0× cheaper) |

Same verification behavior (196 verified, 4 honest failures quarantined,
24 retry attempts) — the difference is purely the packing invariant's effect
on cache economics. Reproduce it yourself; the numbers are computed, not
quoted.

## Design principles

- **Stable first, volatile last.** A volatile byte inside the prefix kills
  the cache for everything after it. Never interleave.
- **Verify before commit.** The model proposes; a deterministic check
  disposes. Plausibility is not evidence.
- **Measure cost per success.** Raw token spend hides retry waste and
  unverified failures. The ledger's unit is the verified task.
- **Models are adapters.** The substrate (prefix, gate, ledger, state)
  persists; the model is interchangeable.
- **Honest simulation.** Benchmark numbers carry their model and seed. A
  simulation is never a claim about a real provider's billing.

## What this is NOT

This is the lightweight structural pattern, not an orchestration platform:
no multi-tool routing, no capability registry, no formal verification
toolchain, no background research loops. If you need sub-millisecond
orchestration across thousands of capabilities, kernel-checked soundness
invariants, or autonomous falsification pipelines at scale — that is a
different tier of engineering. This scaffold is the foundation you can
stand on today; the pattern scales further than the scaffold does.

## Install / test

```bash
pip install -e .                 # zero runtime dependencies
python -m unittest discover -s tests
python examples/live_orders_benchmark.py
```

Python ≥ 3.10. MIT licensed.

## License

MIT — see [LICENSE](LICENSE).