"""verified-prefix-gate — a persistent substrate for AI features.

Three small organs, zero dependencies (Python stdlib only):

  PrefixPacker      locks your static rules/schemas as an IMMUTABLE prompt
                    prefix and appends volatile payloads (live orders,
                    tickets, events) as a tail — so provider prefix caches
                    stay intact instead of being invalidated on every call.
  VerificationGate  wraps any model adapter with a deterministic pass/fail
                    check: a task counts as complete ONLY when verification
                    passes. Bounded retries; unverified output never commits.
  TelemetryLedger   append-only JSONL ledger measuring what actually matters:
                    prefix cache hit rate, retry waste, and net cost per
                    VERIFIED task (not raw token spend).
  StateStore        tiny atomic JSON state — your feature remembers state
                    across restarts while models stay swappable.

The pattern: stable prefix first, volatile tail last, verify before commit,
measure cost per success. Models are interchangeable adapters; the substrate
is what persists.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Protocol, Tuple

__all__ = ["PrefixPacker", "PackerProtocol", "VerificationGate", "TelemetryLedger",
           "StateStore", "CostModel", "Result"]


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class PrefixPacker:
    """Immutable prefix + volatile tail. The prefix is fixed at construction;
    pack() appends the tail AFTER it, never inside it. A volatile byte inside
    the prefix invalidates the provider cache for everything after it."""

    def __init__(self, *blocks: str) -> None:
        if not blocks or any(not isinstance(b, str) for b in blocks):
            raise ValueError("PrefixPacker needs >= 1 string block")
        self._prefix = "\n\n".join(blocks)
        self._digest = _sha(self._prefix)

    @property
    def prefix(self) -> str:
        return self._prefix

    @property
    def digest(self) -> str:
        """The prefix content hash — the provider-cache key identity."""
        return self._digest

    def pack(self, tail: str) -> str:
        return self._prefix + "\n\n" + tail

    def stability(self, history_path: Optional[Path] = None) -> str:
        """STABLE / AMENDED / FIRST-RECORD against an optional history file.
        A prefix change is a cache-invalidation event: record it, never let
        it pass silently (a drifting prefix is a cost defect)."""
        last: Optional[str] = None
        if history_path is not None and Path(history_path).exists():
            lines = Path(history_path).read_text(encoding="utf-8").splitlines()
            if lines:
                last = json.loads(lines[-1]).get("digest")
        verdict = ("FIRST-RECORD" if last is None
                   else "STABLE" if last == self._digest else "AMENDED")
        if history_path is not None and verdict != "STABLE":
            p = Path(history_path)
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"ts": time.time(), "verdict": verdict,
                                     "digest": self._digest}) + "\n")
        return verdict


@dataclass(frozen=True)
class CostModel:
    """USD per 1M tokens. The cached-prompt price is a LABELED ASSUMPTION for
    simulation/budgeting — replace with your provider's actual prices."""
    prompt_per_1m: float = 1.0
    completion_per_1m: float = 3.0
    cached_prompt_per_1m: float = 0.1

    def cost(self, prompt_tokens: int, completion_tokens: int,
             cached_tokens: int = 0) -> float:
        fresh = max(0, prompt_tokens - cached_tokens)
        return (fresh * self.prompt_per_1m
                + cached_tokens * self.cached_prompt_per_1m
                + completion_tokens * self.completion_per_1m) / 1_000_000.0


@dataclass(frozen=True)
class Result:
    passed: bool
    response: Any
    attempts: int
    prompt_tokens: int
    completion_tokens: int
    cached_tokens: int
    cost_usd: float
    reason: str = ""


class PackerProtocol(Protocol):
    """The structural packer contract: any object exposing an immutable
    prefix, its content digest, and pack(tail) satisfies it. PrefixPacker and
    the benchmark's NaivePacker both do — the gate accepts either without
    requiring inheritance (the type-correct duck typing pyright verifies)."""

    @property
    def prefix(self) -> str: ...

    @property
    def digest(self) -> str: ...

    def pack(self, tail: str) -> str: ...


class VerificationGate:
    """Propose forward, verify backward. call_fn(prompt) -> (response, usage)
    where usage carries prompt_tokens / completion_tokens / cached_tokens
    (your adapter reads these from the provider response). verify_fn(response)
    is a DETERMINISTIC pass/fail check. A task is complete only on pass;
    retries are bounded; every attempt is ledgered."""

    def __init__(self, call_fn: Callable[[str], Tuple[Any, Dict[str, int]]],
                 verify_fn: Callable[[Any], bool],
                 packer: Optional[PackerProtocol] = None,
                 cost_model: Optional[CostModel] = None,
                 ledger: Optional["TelemetryLedger"] = None,
                 max_retries: int = 2) -> None:
        self.call_fn = call_fn
        self.verify_fn = verify_fn
        self.packer = packer
        self.cost_model = cost_model or CostModel()
        self.ledger = ledger
        self.max_retries = max(0, int(max_retries))

    def run(self, tail: str, task_id: str = "") -> Result:
        prompt = self.packer.pack(tail) if self.packer else tail
        attempts = 0
        pt = ct = cached = 0
        cost = 0.0
        response: Any = None
        passed = False
        reason = "verification failed after bounded retries"
        while attempts <= self.max_retries:
            attempts += 1
            response, usage = self.call_fn(prompt)
            pt = int(usage.get("prompt_tokens", 0))
            ct = int(usage.get("completion_tokens", 0))
            cached = int(usage.get("cached_tokens", 0))
            cost += self.cost_model.cost(pt, ct, cached)
            if self.verify_fn(response):
                passed = True
                reason = "verified"
                break
        if self.ledger is not None:
            self.ledger.record(task_id=task_id, passed=passed, attempts=attempts,
                               prefix_digest=self.packer.digest if self.packer else "",
                               prompt_tokens=pt, completion_tokens=ct,
                               cached_tokens=cached, cost_usd=round(cost, 8))
        return Result(passed, response, attempts, pt, ct, cached,
                      round(cost, 8), reason)


class TelemetryLedger:
    """Append-only JSONL telemetry. Summary math is computed at read time
    from exact rows — cost per VERIFIED task, hit rate, retry waste."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def record(self, **row: Any) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": time.time(), **row}, sort_keys=True) + "\n")

    def rows(self) -> List[Dict[str, Any]]:
        if not self.path.exists():
            return []
        out = []
        for ln in self.path.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                try:
                    out.append(json.loads(ln))
                except json.JSONDecodeError:
                    continue
        return out

    def summary(self) -> Dict[str, Any]:
        rows = self.rows()
        n = len(rows)
        passed = sum(1 for r in rows if r.get("passed"))
        hits = sum(1 for r in rows if int(r.get("cached_tokens", 0)) > 0)
        total_cost = sum(float(r.get("cost_usd", 0.0)) for r in rows)
        wasted = sum(int(r.get("attempts", 1)) - (1 if r.get("passed") else 0)
                     for r in rows)
        return {"tasks": n, "verified": passed,
                "cache_hit_rate": round(hits / n, 4) if n else None,
                "retry_waste_attempts": wasted,
                "total_cost_usd": round(total_cost, 6),
                "cost_per_verified_task_usd":
                    round(total_cost / passed, 6) if passed else None}


class StateStore:
    """Tiny persistent JSON state (atomic writes). The feature remembers;
    the model stays swappable."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._data: Dict[str, Any] = {}
        if self.path.exists():
            try:
                self._data = json.loads(self.path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                self._data = {}

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._data[key] = value
        self.save()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(self._data, sort_keys=True, indent=1),
                       encoding="utf-8")
        os.replace(tmp, self.path)