"""Deterministic checks on an approved geometry and a specific cell pose."""

from typing import Literal

from backend.app.domain.geometry import Contract, Identifier


class CapabilityCheck(Contract):
    constraint: Literal["gripper_aperture", "planar_grasp", "pickup_footprint", "receiving_footprint"]
    point_id: Literal["grasp", "tray_approach", "seat"]
    scenario_id: Identifier
    passed: bool
    measured_mm: float | None = None
    minimum_mm: float | None = None
    maximum_mm: float | None = None
