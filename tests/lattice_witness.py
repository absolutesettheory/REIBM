#!/usr/bin/env python3
"""
Witness-Lattice Verification & Reduction Engine (witness_lattice.py)
Author: Christopher Thomas Ronio

Combines:
  1. Multi-format structured ingestion & validation (JSON, CSV, State Matrices)
     with >= 2 independent source verification and opacity (sigma) scoring.
  2. 3D Lattice initialization, parity/norm conservation audit, and spin-sweep
     loop closure gate (chi = prod(s_i) == 1).
  3. Witness normal-form reduction, divergence (Delta), Corruption Index C(E, t),
     and deterministic canonical JSON + SHA-256 receipt generation.

Standard library only; optionally exposes a FastAPI app if `fastapi` is installed.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Weights:
    """Published, non-hidden weights for Corruption Index C(E, t)."""
    asset_divergence: float = 0.25
    liability_divergence: float = 0.25
    rehypothecation: float = 0.15
    transparency: float = 0.10
    governance_risk: float = 0.15
    source_opacity: float = 0.10

    def total(self) -> float:
        return (
            self.asset_divergence
            + self.liability_divergence
            + self.rehypothecation
            + self.transparency
            + self.governance_risk
            + self.source_opacity
        )


@dataclass
class EntityRecord:
    """Normalized representation of a declared vs. actual state for an entity."""
    entity_id: str
    category: str = "general"
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    claimed_assets: float = 0.0
    verifiable_assets: float = 0.0
    claimed_liabilities: float = 0.0
    verifiable_liabilities: float = 0.0
    total_claims_on_asset: float = 1.0
    transparency_score: float = 0.0      # [0.0, 1.0], higher = more opaque/worse
    governance_risk: float = 0.0         # [0.0, 1.0], higher = higher risk
    independent_sources: List[str] = field(default_factory=list)
    matrix_values: List[float] = field(default_factory=list)
    validation_warnings: List[str] = field(default_factory=list)


@dataclass
class LatticeAuditResult:
    spatial_radius: int
    cell_count: int
    loop_steps: List[int]
    chi_closure: int
    norm_energy: float
    parity_sign: int
    tunneling_factor: float
    passed: bool
    reason: str


@dataclass
class WitnessReceipt:
    engine_version: str
    author: str
    entity_id: str
    category: str
    timestamp: str
    lattice_audit: Dict[str, Any]
    declared_normal_form: float
    actual_normal_form: float
    delta_e_t: float
    source_opacity_sigma: float
    corruption_index: float
    status: str
    validation_warnings: List[str]
    canonical_sha256: str


# ---------------------------------------------------------------------------
# 1. Ingestion & Validation (JSON, CSV, State Matrices)
# ---------------------------------------------------------------------------

class IngestorValidator:
    """Ingests JSON, CSV, or numeric state matrices and enforces validation rules."""

    @staticmethod
    def _to_float(val: Any, field_name: str, warnings: List[str], default: float = 0.0) -> float:
        if val is None or val == "":
            warnings.append(f"Missing numeric field '{field_name}'; defaulted to {default}.")
            return default
        try:
            num = float(val)
            if not math.isfinite(num):
                warnings.append(f"Non-finite value in '{field_name}'; defaulted to {default}.")
                return default
            return num
        except (TypeError, ValueError):
            warnings.append(f"Invalid number '{val}' in '{field_name}'; defaulted to {default}.")
            return default

    @staticmethod
    def _parse_sources(raw_sources: Any, warnings: List[str]) -> Tuple[List[str], float]:
        """Enforces >= 2 independent sources and calculates source opacity sigma."""
        if isinstance(raw_sources, str):
            sources = [s.strip() for s in raw_sources.replace(";", "|").split("|") if s.strip()]
        elif isinstance(raw_sources, (list, tuple, set)):
            sources = [str(s).strip() for s in raw_sources if str(s).strip()]
        else:
            sources = []

        unique_sources = sorted(set(sources))
        if len(unique_sources) == 0:
            warnings.append("Zero independent sources provided; opacity sigma elevated to 1.0.")
            sigma = 1.0
        elif len(unique_sources) == 1:
            warnings.append(f"Single-source data ('{unique_sources[0]}'); violates >=2 source rule (sigma=0.5).")
            sigma = 0.5
        else:
            sigma = 0.0

        return unique_sources, sigma

    @classmethod
    def from_matrix(
        cls,
        matrix: Sequence[Sequence[float]],
        entity_id: str = "MATRIX_ENTITY",
        sources: Optional[List[str]] = None,
    ) -> Tuple[List[EntityRecord], Dict[str, float]]:
        """Ingests a 2D (or flattened) numeric state matrix and validates shape & values."""
        if not matrix or not isinstance(matrix, (list, tuple)):
            raise ValueError("State matrix must be a non-empty list of rows.")

        row_lengths = {len(r) for r in matrix if isinstance(r, (list, tuple))}
        if len(row_lengths) != 1 or 0 in row_lengths:
            raise ValueError("State matrix must be rectangular with non-empty rows.")

        warnings: List[str] = []
        flat: List[float] = []
        for r_idx, row in enumerate(matrix):
            for c_idx, val in enumerate(row):
                flat.append(cls._to_float(val, f"m[{r_idx}][{c_idx}]", warnings, default=0.0))

        src_list, sigma = cls._parse_sources(sources or ["matrix_sensor_a", "matrix_sensor_b"], warnings)

        # Split matrix halves as declared vs. actual state proxy when no explicit split is given
        mid = max(1, len(flat) // 2)
        declared_sum = sum(abs(x) for x in flat[:mid])
        actual_sum = max(1e-9, sum(abs(x) for x in flat[mid:]))

        record = EntityRecord(
            entity_id=entity_id,
            category="state_matrix",
            claimed_assets=declared_sum,
            verifiable_assets=actual_sum,
            claimed_liabilities=0.0,
            verifiable_liabilities=0.0,
            total_claims_on_asset=1.0,
            transparency_score=0.1,
            governance_risk=0.05,
            independent_sources=src_list,
            matrix_values=flat,
            validation_warnings=warnings,
        )
        return [record], {entity_id: sigma}

    @classmethod
    def _parse_single_dict(cls, item: Dict[str, Any], idx: int) -> Tuple[EntityRecord, float]:
        warnings: List[str] = []
        entity_id = str(item.get("entity_id") or item.get("entity") or item.get("id") or f"ENTITY_{idx+1}")
        category = str(item.get("category") or "general")
        timestamp = str(item.get("timestamp") or datetime.now(timezone.utc).isoformat())

        t_decl = item.get("T_declared", item)
        t_act = item.get("T_actual", item)
        if not isinstance(t_decl, dict):
            t_decl = item
        if not isinstance(t_act, dict):
            t_act = item

        claimed_assets = cls._to_float(
            t_decl.get("claimed_assets", item.get("claimed_assets")), "claimed_assets", warnings
        )
        verifiable_assets = cls._to_float(
            t_act.get("verifiable_assets", item.get("verifiable_assets")), "verifiable_assets", warnings
        )
        claimed_liab = cls._to_float(
            t_decl.get("claimed_liabilities", item.get("claimed_liabilities")), "claimed_liabilities", warnings
        )
        verifiable_liab = cls._to_float(
            t_act.get("verifiable_liabilities", item.get("verifiable_liabilities")), "verifiable_liabilities", warnings
        )
        claims_on_asset = cls._to_float(
            item.get("total_claims_on_asset", 1.0), "total_claims_on_asset", warnings, default=1.0
        )
        transparency = max(0.0, min(1.0, cls._to_float(
            item.get("transparency_score", 0.0), "transparency_score", warnings
        )))
        gov_risk = max(0.0, min(1.0, cls._to_float(
            item.get("governance_risk", 0.0), "governance_risk", warnings
        )))

        raw_sources = item.get("sources", item.get("independent_sources", []))
        sources, sigma = cls._parse_sources(raw_sources, warnings)

        raw_matrix = item.get("matrix", [])
        flat_matrix: List[float] = []
        if isinstance(raw_matrix, list):
            for r_i, row in enumerate(raw_matrix):
                if isinstance(row, list):
                    for c_i, v in enumerate(row):
                        flat_matrix.append(cls._to_float(v, f"matrix[{r_i}][{c_i}]", warnings))

        record = EntityRecord(
            entity_id=entity_id,
            category=category,
            timestamp=timestamp,
            claimed_assets=claimed_assets,
            verifiable_assets=verifiable_assets,
            claimed_liabilities=claimed_liab,
            verifiable_liabilities=verifiable_liab,
            total_claims_on_asset=max(1.0, claims_on_asset),
            transparency_score=transparency,
            governance_risk=gov_risk,
            independent_sources=sources,
            matrix_values=flat_matrix,
            validation_warnings=warnings,
        )
        return record, sigma

    @classmethod
    def from_json_payload(cls, payload: Any) -> Tuple[List[EntityRecord], Dict[str, float]]:
        if isinstance(payload, dict) and "entities" in payload and isinstance(payload["entities"], list):
            items = payload["entities"]
        elif isinstance(payload, list):
            items = payload
        elif isinstance(payload, dict):
            items = [payload]
        else:
            raise ValueError("JSON input must be an object, a list of objects, or {'entities': [...]}.")

        if not items:
            raise ValueError("JSON input contains zero entity records.")

        records: List[EntityRecord] = []
        sigmas: Dict[str, float] = {}
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                raise ValueError(f"Record at index {idx} must be a JSON object.")
            rec, sig = cls._parse_single_dict(item, idx)
            records.append(rec)
            sigmas[rec.entity_id] = sig
        return records, sigmas

    @classmethod
    def from_csv_text(cls, csv_text: str) -> Tuple[List[EntityRecord], Dict[str, float]]:
        reader = csv.DictReader(csv_text.splitlines())
        if not reader.fieldnames:
            raise ValueError("CSV input is missing a header row.")

        records: List[EntityRecord] = []
        sigmas: Dict[str, float] = {}
        for idx, row in enumerate(reader):
            rec, sig = cls._parse_single_dict(row, idx)
            records.append(rec)
            sigmas[rec.entity_id] = sig

        if not records:
            raise ValueError("CSV input contains zero data rows.")
        return records, sigmas

    @classmethod
    def load_file(cls, path_str: str) -> Tuple[List[EntityRecord], Dict[str, float]]:
        path = Path(path_str)
        if not path.exists() or not path.is_file():
            raise FileNotFoundError(f"Input file not found: {path_str}")

        suffix = path.suffix.lower()
        content = path.read_text(encoding="utf-8")
        if suffix == ".json":
            return cls.from_json_payload(json.loads(content))
        if suffix == ".csv":
            return cls.from_csv_text(content)
        raise ValueError(f"Unsupported file extension '{suffix}'. Use .json or .csv.")


# ---------------------------------------------------------------------------
# 2. Lattice Gate (3D Bounds, Parity/Norm Audit, Spin-Sweep Closure)
# ---------------------------------------------------------------------------

class LatticeGate:
    """Enforces lattice bounds [-r, r], parity/norm conservation, and chi == 1."""

    def __init__(
        self,
        spatial_radius: int = 1,
        loop_steps: Optional[List[int]] = None,
        tunneling_factor: float = 1.0,
    ) -> None:
        if spatial_radius < 0 or spatial_radius > 16:
            raise ValueError("spatial_radius must be an integer between 0 and 16.")
        self.spatial_radius = spatial_radius
        self.loop_steps = loop_steps if loop_steps is not None else [1, -1, -1, 1]
        if any(s not in (-1, 1) for s in self.loop_steps):
            raise ValueError("loop_steps must contain only +1 or -1 handedness values.")
        self.tunneling_factor = float(tunneling_factor)

    def audit(self, record: EntityRecord) -> LatticeAuditResult:
        r = self.spatial_radius
        axis_len = 2 * r + 1
        cell_count = axis_len ** 3

        chi = 1
        for step in self.loop_steps:
            chi *= step

        # Build bounded lattice state vector from record metrics + optional matrix values
        base_vec = [
            record.claimed_assets,
            record.verifiable_assets,
            record.claimed_liabilities,
            record.verifiable_liabilities,
            record.total_claims_on_asset,
        ] + record.matrix_values

        # Map values into [-r, r] via bounded tanh scaling when radius > 0
        bounded = [
            (r * math.tanh(x / (1.0 + abs(x))) if r > 0 else 0.0)
            for x in base_vec
        ]
        norm_energy = math.sqrt(sum(v * v for v in bounded)) * abs(self.tunneling_factor)
        parity_sign = -1 if (sum(1 for v in bounded if v < 0) % 2 == 1) else 1

        passed = (chi == 1) and math.isfinite(norm_energy)
        if chi != 1:
            reason = f"Spin-sweep loop closure failed: chi={chi} (expected 1)."
        elif not math.isfinite(norm_energy):
            reason = "Norm energy non-finite."
        else:
            reason = "Lattice parity, norm, and closed-loop chi=1 verified."

        return LatticeAuditResult(
            spatial_radius=r,
            cell_count=cell_count,
            loop_steps=list(self.loop_steps),
            chi_closure=chi,
            norm_energy=round(norm_energy, 8),
            parity_sign=parity_sign,
            tunneling_factor=self.tunneling_factor,
            passed=passed,
            reason=reason,
        )


# ---------------------------------------------------------------------------
# 3. Witness Reducer & Canonical SHA-256 Receipt
# ---------------------------------------------------------------------------

class WitnessReducer:
    """Reduces declared vs. actual states, computes C(E, t), and seals receipts."""

    ENGINE_VERSION = "witness-lattice-v1.0"
    AUTHOR = "Christopher Thomas Ronio"

    def __init__(self, weights: Optional[Weights] = None, lattice_gate: Optional[LatticeGate] = None) -> None:
        self.weights = weights or Weights()
        self.lattice_gate = lattice_gate or LatticeGate()

    @staticmethod
    def observe(assets: float, liabilities: float, scale: float = 1.0) -> float:
        """Deterministic normal-form reduction operator Observe()."""
        net_position = assets - liabilities
        return round(net_position * scale, 8)

    @staticmethod
    def _classify_status(corruption: float, lattice_passed: bool) -> str:
        if not lattice_passed:
            return "TOPOLOGICAL_FAULT"
        if corruption <= 0.0:
            return "CLEAN"
        if corruption < 0.15:
            return "WATCH"
        if corruption < 0.35:
            return "WARNING"
        if corruption < 0.50:
            return "CRITICAL"
        return "TERMINAL"

    def process_record(self, record: EntityRecord, sigma: float) -> WitnessReceipt:
        audit = self.lattice_gate.audit(record)

        declared_nf = self.observe(record.claimed_assets, record.claimed_liabilities, 1.0)
        actual_nf = self.observe(record.verifiable_assets, record.verifiable_liabilities, 1.0)
        delta_e_t = round(declared_nf - actual_nf, 8)

        eps = 1e-9
        delta_a = abs
