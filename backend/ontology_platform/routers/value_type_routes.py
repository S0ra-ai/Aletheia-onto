"""Semantic value-type routes."""

from __future__ import annotations

from typing import NoReturn, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..auth import Principal
from ..http_runtime import current_principal, platform_db
from ..value_types import (
    ValueTypeError,
    create_value_type,
    delete_value_type,
    list_value_types,
    update_value_type,
)

router = APIRouter()


class ValueTypeWrite(BaseModel):
    code: Optional[str] = None
    name: str
    baseType: str
    description: str = ""
    exampleValue: str = ""
    enumValues: list[str] = Field(default_factory=list)
    pattern: str = ""
    minValue: Optional[float] = None
    maxValue: Optional[float] = None
    minLength: Optional[int] = None
    maxLength: Optional[int] = None
    status: str = "active"


def _raise(error: ValueTypeError) -> NoReturn:
    raise HTTPException(status_code=error.status, detail=str(error)) from error


@router.get("/ontologies/{ontology_id}/value-types")
def get_value_types(ontology_id: int) -> dict[str, object]:
    try:
        return list_value_types(platform_db(), ontology_id)
    except ValueTypeError as error:
        _raise(error)


@router.post("/ontologies/{ontology_id}/value-types", status_code=201)
def post_value_type(
    ontology_id: int,
    payload: ValueTypeWrite,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    try:
        return create_value_type(
            platform_db(),
            ontology_id,
            code=payload.code or "",
            name=payload.name,
            base_type=payload.baseType,
            description=payload.description,
            example_value=payload.exampleValue,
            enum_values=payload.enumValues,
            pattern=payload.pattern,
            min_value=payload.minValue,
            max_value=payload.maxValue,
            min_length=payload.minLength,
            max_length=payload.maxLength,
            status=payload.status,
            actor=principal.actor,
        )
    except ValueTypeError as error:
        _raise(error)


@router.put("/ontologies/{ontology_id}/value-types/{value_type_id}")
def put_value_type(
    ontology_id: int,
    value_type_id: int,
    payload: ValueTypeWrite,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    try:
        return update_value_type(
            platform_db(),
            ontology_id,
            value_type_id,
            name=payload.name,
            base_type=payload.baseType,
            description=payload.description,
            example_value=payload.exampleValue,
            enum_values=payload.enumValues,
            pattern=payload.pattern,
            min_value=payload.minValue,
            max_value=payload.maxValue,
            min_length=payload.minLength,
            max_length=payload.maxLength,
            status=payload.status,
            actor=principal.actor,
        )
    except ValueTypeError as error:
        _raise(error)


@router.delete("/ontologies/{ontology_id}/value-types/{value_type_id}")
def remove_value_type(
    ontology_id: int,
    value_type_id: int,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    try:
        return delete_value_type(platform_db(), ontology_id, value_type_id, actor=principal.actor)
    except ValueTypeError as error:
        _raise(error)
