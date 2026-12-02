"""Grasp candidates in the local coordinates of the part."""

from typing import Literal

from pydantic import PositiveFloat

from backend.app.domain.geometry import Contract, Identifier, Vector


class GraspPair(Contract):
    faces: tuple[Identifier, Identifier]
    contact_points_mm: tuple[Vector, Vector]
    width_mm: PositiveFloat


class SupportProposal(Contract):
    axis: Literal[0, 1, 2]
    end: Literal[0, 1]
    support_faces: tuple[Identifier, ...]
    pairs: tuple[GraspPair, ...]
