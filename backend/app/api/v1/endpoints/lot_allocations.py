"""Fabric batches reserved for and issued to a garment production lot."""
from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.api.v1.deps import AuthUser, DBSession
from app.domain.business_rules import BusinessRulesError
from app.schemas.base import ApiResponse
from app.services.lot_allocation import LotAllocationService

router = APIRouter(prefix="/production", tags=["production"])


class ReserveIn(BaseModel):
    product_id: UUID
    inventory_lot_id: UUID
    warehouse_id: UUID
    quantity: Decimal = Field(..., gt=0)
    lot_material_id: UUID | None = None


class IssueIn(BaseModel):
    quantity: Decimal | None = Field(None, gt=0)
    issue_date: date | None = None
    stage_id: UUID | None = None


def _fail(e: BusinessRulesError):
    raise HTTPException(404 if e.code == "NOT_FOUND" else 400, e.message)


@router.get("/lots/{lot_id}/allocations")
async def list_allocations(lot_id: UUID, db: DBSession, user: AuthUser):
    user.require("production.view")
    return ApiResponse(success=True, data=await LotAllocationService(db).list_for_lot(lot_id, user.company_id))


@router.get("/lots/{lot_id}/allocation-options")
async def allocation_options(lot_id: UUID, product_id: UUID, db: DBSession, user: AuthUser, variant_id: UUID | None = None):
    user.require("production.view")
    try:
        data = await LotAllocationService(db).options(lot_id, product_id, user.company_id, variant_id)
    except BusinessRulesError as e:
        _fail(e)
    return ApiResponse(success=True, data=data)


@router.post("/lots/{lot_id}/allocations", status_code=201)
async def reserve(lot_id: UUID, body: ReserveIn, db: DBSession, user: AuthUser):
    user.require("production.edit")
    svc = LotAllocationService(db)
    try:
        await svc.reserve(lot_id, body, user.company_id, user.user_id)
    except BusinessRulesError as e:
        _fail(e)
    return ApiResponse(success=True, data=await svc.list_for_lot(lot_id, user.company_id), message="Batch reserved for this lot")


@router.post("/allocations/{allocation_id}/release")
async def release(allocation_id: UUID, db: DBSession, user: AuthUser):
    user.require("production.edit")
    try:
        alloc = await LotAllocationService(db).release(allocation_id, user.company_id)
    except BusinessRulesError as e:
        _fail(e)
    return ApiResponse(success=True, data={"id": alloc.id, "status": alloc.status}, message="Reservation released")


@router.post("/allocations/{allocation_id}/issue")
async def issue(allocation_id: UUID, body: IssueIn, db: DBSession, user: AuthUser):
    user.require("production.create")
    try:
        mis = await LotAllocationService(db).issue(
            allocation_id, body.quantity, user.company_id, user.user_id, body.issue_date, body.stage_id)
    except BusinessRulesError as e:
        _fail(e)
    return ApiResponse(success=True, data={"id": mis.id, "issue_number": mis.issue_number},
                       message=f"Issued on {mis.issue_number}")


class MakeFabricIn(BaseModel):
    lot_material_id: UUID
    quantity: Decimal | None = Field(None, gt=0)


@router.post("/lots/{lot_id}/make-fabric", status_code=201)
async def make_fabric(lot_id: UUID, body: MakeFabricIn, db: DBSession, user: AuthUser):
    """Start a Yarn to Fabric production for fabric this lot is short of,
    with the style's yarn blend as the planned yarn."""
    user.require("production.create")
    from app.services.fabric_production import FabricProductionService
    try:
        prod = await FabricProductionService(db).create_for_lot(lot_id, body.lot_material_id, body.quantity, user.company_id, user.user_id)
    except BusinessRulesError as e:
        _fail(e)
    return ApiResponse(success=True, data={"id": prod.id, "production_number": prod.production_number},
                       message=f"{prod.production_number} started for this lot")
