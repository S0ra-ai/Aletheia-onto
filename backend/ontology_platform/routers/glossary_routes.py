"""Business glossary routes.

Terms describe how people name a modelled object. They are operational vocabulary:
editing them does not change a verdict or a published version, so the write capability
is the gate rather than the draft lifecycle.
"""

from __future__ import annotations

from typing import NoReturn, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..auth import Principal
from ..glossary import (
    GlossaryError,
    create_term,
    delete_term,
    list_terms,
    preview,
    update_term,
)
from ..http_runtime import current_principal, platform_db

router = APIRouter()


class GlossaryTermCreate(BaseModel):
    objectCode: str
    term: str
    kind: str = "synonym"
    weight: int = 100
    status: str = "active"
    note: str = ""


class GlossaryTermUpdate(BaseModel):
    term: Optional[str] = None
    kind: Optional[str] = None
    weight: Optional[int] = None
    status: Optional[str] = None
    note: Optional[str] = None


def _raise(error: GlossaryError) -> NoReturn:
    raise HTTPException(status_code=error.status, detail=str(error)) from error


@router.get("/ontologies/{ontology_id}/glossary")
def get_glossary(
    ontology_id: int,
    objectCode: str = "",
    status: str = "",
) -> dict[str, object]:
    try:
        return list_terms(platform_db(), ontology_id, object_code=objectCode, status=status)
    except GlossaryError as error:
        _raise(error)


@router.post("/ontologies/{ontology_id}/glossary", status_code=201)
def post_glossary_term(
    ontology_id: int,
    payload: GlossaryTermCreate,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    try:
        return create_term(
            platform_db(),
            ontology_id,
            object_code=payload.objectCode,
            term=payload.term,
            kind=payload.kind,
            weight=payload.weight,
            status=payload.status,
            note=payload.note,
            actor=principal.actor,
        )
    except GlossaryError as error:
        _raise(error)


@router.put("/ontologies/{ontology_id}/glossary/{term_id}")
def put_glossary_term(
    ontology_id: int,
    term_id: int,
    payload: GlossaryTermUpdate,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    try:
        return update_term(
            platform_db(),
            ontology_id,
            term_id,
            term=payload.term,
            kind=payload.kind,
            weight=payload.weight,
            status=payload.status,
            note=payload.note,
            actor=principal.actor,
        )
    except GlossaryError as error:
        _raise(error)


@router.delete("/ontologies/{ontology_id}/glossary/{term_id}")
def remove_glossary_term(
    ontology_id: int,
    term_id: int,
    principal: Principal = Depends(current_principal),
) -> dict[str, object]:
    try:
        return delete_term(platform_db(), ontology_id, term_id, actor=principal.actor)
    except GlossaryError as error:
        _raise(error)


@router.get("/ontologies/{ontology_id}/glossary/preview")
def get_glossary_preview(ontology_id: int, q: str) -> dict[str, object]:
    try:
        return preview(platform_db(), ontology_id, q)
    except GlossaryError as error:
        _raise(error)
