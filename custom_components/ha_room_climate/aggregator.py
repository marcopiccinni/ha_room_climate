"""Robust averaging with live outlier exclusion.

Pure module: no Home Assistant imports.

The algorithm, per measurement type:

* Sources that are unavailable, non numeric or stale are ignored.
* With fewer than ``min_sensors`` valid sources nobody is excluded. With
  exactly two sources a *disagreement* is flagged when they differ by more
  than twice the absolute threshold (you cannot tell which one is wrong).
* With ``min_sensors`` or more, the median and the MAD (median absolute
  deviation) are computed. A source is a candidate outlier when its distance
  from the median is larger than both ``k * 1.4826 * MAD`` and the absolute
  threshold of the measurement.
* A candidate is excluded only after it stayed out for ``persistence``
  seconds; it comes back once its deviation falls below
  ``threshold * hysteresis``. This avoids flapping on transients (heating
  starting, a shower, sensors with different response times).
* If more than half of the sources would be outliers the situation is
  ambiguous: nothing is excluded and a disagreement is flagged instead.
* The result is the weighted mean of the sources that are kept.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from statistics import median

MAD_SCALE = 1.4826

KIND_DETECTED = "detected"
KIND_CLEARED = "cleared"
KIND_DISAGREEMENT = "disagreement"
KIND_AGREEMENT = "agreement"

STATUS_USED = "used"
STATUS_CANDIDATE = "candidate"
STATUS_OUTLIER = "outlier"


@dataclass(slots=True)
class Reading:
    """A single valid source value, already in the canonical unit."""

    entity_id: str
    value: float
    weight: float = 1.0
    virtual: bool = False


@dataclass(frozen=True, slots=True)
class OutlierParams:
    """Tuning of the outlier detection."""

    abs_threshold: float
    k: float = 3.5
    min_sensors: int = 3
    persistence: float = 600.0
    hysteresis: float = 0.7
    enabled: bool = True


@dataclass(slots=True)
class Transition:
    """A change in the outlier state of a source (or of the whole room)."""

    kind: str
    entity_id: str | None
    value: float | None
    median: float | None
    deviation: float | None


@dataclass(slots=True)
class SourceInfo:
    """Per-source diagnostics."""

    entity_id: str
    value: float
    deviation: float
    status: str
    weight: float
    virtual: bool
    since: float | None = None


@dataclass(slots=True)
class AggregateResult:
    """Outcome of one evaluation."""

    value: float | None = None
    median: float | None = None
    minimum: float | None = None
    maximum: float | None = None
    threshold: float | None = None
    disagreement: bool = False
    sources: list[SourceInfo] = field(default_factory=list)
    transitions: list[Transition] = field(default_factory=list)

    @property
    def used(self) -> list[SourceInfo]:
        return [s for s in self.sources if s.status != STATUS_OUTLIER]

    @property
    def excluded(self) -> list[SourceInfo]:
        return [s for s in self.sources if s.status == STATUS_OUTLIER]

    @property
    def spread(self) -> float | None:
        if self.minimum is None or self.maximum is None:
            return None
        return self.maximum - self.minimum


def weighted_mean(readings: list[Reading]) -> float | None:
    """Weighted mean; falls back to the plain mean if weights sum to zero."""
    if not readings:
        return None
    total = sum(r.weight for r in readings)
    if total <= 0:
        return sum(r.value for r in readings) / len(readings)
    return sum(r.value * r.weight for r in readings) / total


class OutlierTracker:
    """Keeps the outlier state of one measurement across evaluations."""

    def __init__(self, params: OutlierParams) -> None:
        self.params = params
        self._candidate_since: dict[str, float] = {}
        self._excluded_since: dict[str, float] = {}
        self._disagreement_since: float | None = None
        self._disagreement_active = False

    @property
    def excluded_since(self) -> dict[str, float]:
        """Excluded entity ids and when they were excluded."""
        return dict(self._excluded_since)

    @property
    def disagreement_since(self) -> float | None:
        return self._disagreement_since if self._disagreement_active else None

    def reset(self) -> list[Transition]:
        """Forget all state, reporting excluded sources as cleared."""
        transitions = [
            Transition(KIND_CLEARED, eid, None, None, None) for eid in self._excluded_since
        ]
        if self._disagreement_active:
            transitions.append(Transition(KIND_AGREEMENT, None, None, None, None))
        self._candidate_since.clear()
        self._excluded_since.clear()
        self._disagreement_since = None
        self._disagreement_active = False
        return transitions

    def evaluate(self, readings: list[Reading], now: float) -> AggregateResult:
        """Evaluate a new set of valid readings at time ``now`` (seconds)."""
        params = self.params
        result = AggregateResult()
        if not readings:
            result.transitions = self.reset()
            return result

        values = [r.value for r in readings]
        med = median(values)
        result.median = med
        result.minimum = min(values)
        result.maximum = max(values)

        present = {r.entity_id for r in readings}
        # Sources that disappeared (unavailable/stale/removed) leave the
        # outlier state: they are no longer part of the computation anyway.
        for eid in list(self._excluded_since):
            if eid not in present:
                del self._excluded_since[eid]
                result.transitions.append(Transition(KIND_CLEARED, eid, None, med, None))
        for eid in list(self._candidate_since):
            if eid not in present:
                del self._candidate_since[eid]

        deviations = {r.entity_id: abs(r.value - med) for r in readings}
        disagreement = False

        if not params.enabled or len(readings) < 2:
            self._clear_all(result, med, deviations, readings)
            threshold = None
        elif len(readings) < params.min_sensors:
            # Two sources: cannot tell which one is wrong.
            self._clear_all(result, med, deviations, readings)
            threshold = params.abs_threshold
            disagreement = (result.maximum - result.minimum) > 2 * params.abs_threshold
        else:
            mad = median(deviations.values())
            threshold = max(params.k * MAD_SCALE * mad, params.abs_threshold)
            flagged: set[str] = set()
            for r in readings:
                dev = deviations[r.entity_id]
                if r.entity_id in self._excluded_since:
                    # Hysteresis: stay excluded until clearly back in range.
                    if dev > threshold * params.hysteresis:
                        flagged.add(r.entity_id)
                elif dev > threshold:
                    flagged.add(r.entity_id)

            if len(flagged) * 2 > len(readings):
                # Ambiguous: most sources disagree with each other.
                disagreement = True
                self._clear_all(result, med, deviations, readings)
            else:
                for r in readings:
                    eid = r.entity_id
                    if eid in flagged:
                        if eid in self._excluded_since:
                            continue
                        since = self._candidate_since.setdefault(eid, now)
                        if now - since >= params.persistence:
                            del self._candidate_since[eid]
                            self._excluded_since[eid] = now
                            result.transitions.append(
                                Transition(KIND_DETECTED, eid, r.value, med, r.value - med)
                            )
                    else:
                        self._candidate_since.pop(eid, None)
                        if eid in self._excluded_since:
                            del self._excluded_since[eid]
                            result.transitions.append(
                                Transition(KIND_CLEARED, eid, r.value, med, r.value - med)
                            )

        result.threshold = threshold
        self._update_disagreement(result, disagreement, now, med)

        kept: list[Reading] = []
        for r in readings:
            eid = r.entity_id
            if eid in self._excluded_since:
                status, since = STATUS_OUTLIER, self._excluded_since[eid]
            elif eid in self._candidate_since:
                status, since = STATUS_CANDIDATE, self._candidate_since[eid]
                kept.append(r)
            else:
                status, since = STATUS_USED, None
                kept.append(r)
            result.sources.append(
                SourceInfo(
                    entity_id=eid,
                    value=r.value,
                    deviation=r.value - med,
                    status=status,
                    weight=r.weight,
                    virtual=r.virtual,
                    since=since,
                )
            )
        result.value = weighted_mean(kept)
        return result

    def _clear_all(
        self,
        result: AggregateResult,
        med: float,
        deviations: dict[str, float],
        readings: list[Reading],
    ) -> None:
        values = {r.entity_id: r.value for r in readings}
        for eid in list(self._excluded_since):
            del self._excluded_since[eid]
            result.transitions.append(
                Transition(KIND_CLEARED, eid, values.get(eid), med, deviations.get(eid))
            )
        self._candidate_since.clear()

    def _update_disagreement(
        self, result: AggregateResult, disagreement: bool, now: float, med: float
    ) -> None:
        if disagreement:
            if self._disagreement_since is None:
                self._disagreement_since = now
            if (
                not self._disagreement_active
                and now - self._disagreement_since >= self.params.persistence
            ):
                self._disagreement_active = True
                result.transitions.append(
                    Transition(KIND_DISAGREEMENT, None, None, med, result.spread)
                )
        else:
            self._disagreement_since = None
            if self._disagreement_active:
                self._disagreement_active = False
                result.transitions.append(
                    Transition(KIND_AGREEMENT, None, None, med, result.spread)
                )
        result.disagreement = self._disagreement_active
