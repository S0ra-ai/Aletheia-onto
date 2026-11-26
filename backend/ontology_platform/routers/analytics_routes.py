"""Grounded analytics queries and saved chart bookmarks."""

from __future__ import annotations

from typing import NoReturn, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..analytics import (
    AnalyticsError,
    create_bookmark,
    delete_bookmark,
    execute_query,
    list_bookmarks,
    plan_query,
    run_bookmark,
)
from ..auth import CAP_ADMIN, Principal
from ..http_runtime import current_principal, platform_db

router = APIRouter()


class QueryInput(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    metricCode: str = Field(default="", max_length=64)
    objectCode: str = Field(default="", max_length=64)
    aggregation: str = Field(default="", max_length=64)
    measureAttributeCode: str = Field(default="", max_length=64)
    dimensions: list[str] = Field(default_factory=list, max_length=12)
    limit: int = Field(default=200, ge=1, le=1000)
    chartType: Optional[str] = None


class BookmarkCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    question: str = Field(default="", max_length=2000)
    metricCode: str = Field(default="", max_length=64)
    chartType: str = ""
    limit: int = Field(default=200, ge=1, le=1000)


def _raise(error: AnalyticsError) -> NoReturn:
    raise HTTPException(status_code=error.status, detail=str(error)) from error


@router.post("/ontologies/{ontology_id}/analytics/plan")
def post_query_plan(
    ontology_id: int,
    payload: QueryInput,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    try:
        return plan_query(
            platform_db(),
            ontology_id,
            payload.question,
            role_code=principal.role_code,
            metric_code=payload.metricCode,
            object_code=payload.objectCode,
            aggregation=payload.aggregation,
            measure_attribute_code=payload.measureAttributeCode,
            dimensions=payload.dimensions,
            limit=payload.limit,
        )
    except AnalyticsError as error:
        _raise(error)


@router.post("/ontologies/{ontology_id}/analytics/query")
def post_query(
    ontology_id: int,
    payload: QueryInput,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    try:
        return execute_query(
            platform_db(),
            ontology_id,
            payload.question,
            role_code=principal.role_code,
            metric_code=payload.metricCode,
            object_code=payload.objectCode,
            aggregation=payload.aggregation,
            measure_attribute_code=payload.measureAttributeCode,
            dimensions=payload.dimensions,
            limit=payload.limit,
            chart_type=payload.chartType or "",
        )
    except AnalyticsError as error:
        _raise(error)


@router.get("/ontologies/{ontology_id}/analytics/bookmarks")
def get_bookmarks(ontology_id: int) -> dict[str, object]:
    try:
        return {"items": list_bookmarks(platform_db(), ontology_id)}
    except AnalyticsError as error:
        _raise(error)


@router.post("/ontologies/{ontology_id}/analytics/bookmarks", status_code=201)
def post_bookmark(
    ontology_id: int,
    payload: BookmarkCreate,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    try:
        return create_bookmark(
            platform_db(),
            ontology_id,
            name=payload.name,
            question=payload.question,
            role_code=principal.role_code,
            metric_code=payload.metricCode,
            chart_type=payload.chartType,
            limit=payload.limit,
            actor=principal.actor,
        )
    except AnalyticsError as error:
        _raise(error)


@router.post("/ontologies/{ontology_id}/analytics/bookmarks/{bookmark_id}/run")
def post_run_bookmark(
    ontology_id: int,
    bookmark_id: int,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    try:
        return run_bookmark(
            platform_db(),
            ontology_id,
            bookmark_id,
            role_code=principal.role_code,
        )
    except AnalyticsError as error:
        _raise(error)


@router.delete("/ontologies/{ontology_id}/analytics/bookmarks/{bookmark_id}")
def remove_bookmark(
    ontology_id: int,
    bookmark_id: int,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    try:
        return delete_bookmark(
            platform_db(),
            ontology_id,
            bookmark_id,
            actor=principal.actor,
            is_admin=principal.can(CAP_ADMIN),
        )
    except AnalyticsError as error:
        _raise(error)
