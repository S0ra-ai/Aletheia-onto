"""Metric-definition routes."""

from __future__ import annotations

from typing import NoReturn, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..auth import Principal
from ..http_runtime import current_principal, platform_db
from ..metric_definitions import (
    MetricError,
    certify_metric,
    create_metric,
    delete_metric,
    deprecate_metric,
    list_metrics,
    restore_metric,
    update_metric,
)

router = APIRouter()


class MetricWrite(BaseModel):
    code: Optional[str] = None
    name: str
    objectCode: str
    aggregation: str
    measureAttributeCode: str = ""
    dimensions: list[str] = Field(default_factory=list)
    filterExpression: str = ""
    description: str = ""


class MetricLifecycle(BaseModel):
    note: str = ""


def _raise(error: MetricError) -> NoReturn:
    raise HTTPException(status_code=error.status, detail=str(error)) from error


@router.get("/ontologies/{ontology_id}/metrics")
def get_metrics(
    ontology_id: int,
    objectCode: str = "",
    status: str = "",
) -> dict[str, object]:
    try:
        return list_metrics(platform_db(), ontology_id, object_code=objectCode, status=status)
    except MetricError as error:
        _raise(error)


@router.post("/ontologies/{ontology_id}/metrics", status_code=201)
def post_metric(
    ontology_id: int,
    payload: MetricWrite,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    try:
        return create_metric(
            platform_db(),
            ontology_id,
            code=payload.code or "",
            name=payload.name,
            object_code=payload.objectCode,
            aggregation=payload.aggregation,
            measure_attribute_code=payload.measureAttributeCode,
            dimensions=payload.dimensions,
            filter_expression=payload.filterExpression,
            description=payload.description,
            actor=principal.actor,
        )
    except MetricError as error:
        _raise(error)


@router.put("/ontologies/{ontology_id}/metrics/{metric_id}")
def put_metric(
    ontology_id: int,
    metric_id: int,
    payload: MetricWrite,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    try:
        return update_metric(
            platform_db(),
            ontology_id,
            metric_id,
            name=payload.name,
            object_code=payload.objectCode,
            aggregation=payload.aggregation,
            measure_attribute_code=payload.measureAttributeCode,
            dimensions=payload.dimensions,
            filter_expression=payload.filterExpression,
            description=payload.description,
            actor=principal.actor,
        )
    except MetricError as error:
        _raise(error)


@router.delete("/ontologies/{ontology_id}/metrics/{metric_id}")
def remove_metric(
    ontology_id: int,
    metric_id: int,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    try:
        return delete_metric(platform_db(), ontology_id, metric_id, actor=principal.actor)
    except MetricError as error:
        _raise(error)


@router.post("/ontologies/{ontology_id}/metrics/{metric_id}/certify")
def certify(
    ontology_id: int,
    metric_id: int,
    payload: MetricLifecycle,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    try:
        return certify_metric(
            platform_db(),
            ontology_id,
            metric_id,
            note=payload.note,
            actor=principal.actor,
        )
    except MetricError as error:
        _raise(error)


@router.post("/ontologies/{ontology_id}/metrics/{metric_id}/deprecate")
def deprecate(
    ontology_id: int,
    metric_id: int,
    payload: MetricLifecycle,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    try:
        return deprecate_metric(
            platform_db(),
            ontology_id,
            metric_id,
            note=payload.note,
            actor=principal.actor,
        )
    except MetricError as error:
        _raise(error)


@router.post("/ontologies/{ontology_id}/metrics/{metric_id}/restore")
def restore(
    ontology_id: int,
    metric_id: int,
    payload: MetricLifecycle,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    try:
        return restore_metric(
            platform_db(),
            ontology_id,
            metric_id,
            note=payload.note,
            actor=principal.actor,
        )
    except MetricError as error:
        _raise(error)
