"""Business operation types and the unified constraint catalog."""

from __future__ import annotations

from typing import Any, NoReturn, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..auth import Principal
from ..constraint_catalog import list_constraints
from ..http_runtime import current_principal, platform_db
from ..operation_execution import list_operation_bindings, preflight_operation
from ..operation_types import (
    OperationTypeError,
    create_operation,
    delete_operation,
    list_operations,
    update_operation,
)

router = APIRouter()


class OperationWrite(BaseModel):
    code: Optional[str] = None
    name: str
    objectCode: str
    operationType: str
    description: str = ""
    inputAttributes: list[str] = Field(default_factory=list)
    outputAttributes: list[str] = Field(default_factory=list)
    preconditionExpression: str = ""
    requiresReview: bool = False
    reviewRole: str = ""
    enabled: bool = True


class OperationPreflightRequest(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    instanceId: str = ""


def _raise(error: OperationTypeError) -> NoReturn:
    raise HTTPException(status_code=error.status, detail=str(error)) from error


@router.get("/ontologies/{ontology_id}/operation-types")
def get_operations(ontology_id: int) -> dict[str, object]:
    try:
        return list_operations(platform_db(), ontology_id)
    except OperationTypeError as error:
        _raise(error)


@router.post("/ontologies/{ontology_id}/operation-types", status_code=201)
def post_operation(
    ontology_id: int,
    payload: OperationWrite,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    try:
        return create_operation(
            platform_db(),
            ontology_id,
            code=payload.code or "",
            name=payload.name,
            object_code=payload.objectCode,
            operation_type=payload.operationType,
            description=payload.description,
            input_attributes=payload.inputAttributes,
            output_attributes=payload.outputAttributes,
            precondition_expression=payload.preconditionExpression,
            requires_review=payload.requiresReview,
            review_role=payload.reviewRole,
            enabled=payload.enabled,
            actor=principal.actor,
        )
    except OperationTypeError as error:
        _raise(error)


@router.put("/ontologies/{ontology_id}/operation-types/{operation_id}")
def put_operation(
    ontology_id: int,
    operation_id: int,
    payload: OperationWrite,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    try:
        return update_operation(
            platform_db(),
            ontology_id,
            operation_id,
            name=payload.name,
            object_code=payload.objectCode,
            operation_type=payload.operationType,
            description=payload.description,
            input_attributes=payload.inputAttributes,
            output_attributes=payload.outputAttributes,
            precondition_expression=payload.preconditionExpression,
            requires_review=payload.requiresReview,
            review_role=payload.reviewRole,
            enabled=payload.enabled,
            actor=principal.actor,
        )
    except OperationTypeError as error:
        _raise(error)


@router.delete("/ontologies/{ontology_id}/operation-types/{operation_id}")
def remove_operation(
    ontology_id: int,
    operation_id: int,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    try:
        return delete_operation(platform_db(), ontology_id, operation_id, actor=principal.actor)
    except OperationTypeError as error:
        _raise(error)


@router.get("/ontologies/{ontology_id}/constraints")
def get_constraints(ontology_id: int) -> dict[str, object]:
    try:
        return list_constraints(platform_db(), ontology_id)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.get("/ontologies/{ontology_id}/operation-bindings")
def get_operation_bindings(ontology_id: int) -> dict[str, object]:
    """Declared operations beside the source API that would execute each one."""
    try:
        return list_operation_bindings(platform_db(), ontology_id)
    except OperationTypeError as error:
        _raise(error)


@router.post("/ontologies/{ontology_id}/operation-types/{operation_id}/preflight")
def post_operation_preflight(
    ontology_id: int,
    operation_id: int,
    payload: OperationPreflightRequest,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    """Evaluate inputs and the sandboxed precondition without sending the API request."""
    try:
        return preflight_operation(
            platform_db(),
            ontology_id,
            operation_id,
            values=payload.values,
            instance_id=payload.instanceId.strip(),
            actor=principal.actor,
        )
    except OperationTypeError as error:
        _raise(error)
