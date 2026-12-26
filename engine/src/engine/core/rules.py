"""Reglas configurables. La web envía las vigentes; estos son los valores iniciales por confirmar."""

from pydantic import BaseModel, Field


class Rules(BaseModel):
    min_base: int = Field(30, ge=1)
    warn_base: int = Field(50, ge=1)
    weight_min: float = Field(0.30, gt=0)
    weight_max: float = Field(3.0, gt=0)
    max_iterations: int = Field(200, ge=1, le=5000)
    tolerance: float = Field(1e-6, gt=0)
