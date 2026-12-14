"""Size-wise accepted / rejected on a stage saves and shows what's pending
(it used to fail on save and roll back, leaving Pending unchanged).

Run: python -m pytest tests/test_stage_sizes.py -q
"""
import asyncio
from types import SimpleNamespace
from uuid import uuid4

from sqlalchemy import select

from app.api.v1.endpoints import production as ep
from app.db.session import AsyncSessionLocal
from app.models.master import Size
from app.models.user import User
from app.schemas.production import ProductionLotCreate, StageSizeUpdate, StyleCreate, StyleProcessIn, StyleSizeIn
from app.services.production import ProductionService


async def _scenario():
    async with AsyncSessionLocal() as db:
        try:
            user_id, company_id = (await db.execute(select(User.id, User.company_id).order_by(User.created_at).limit(1))).one()
            sizes = (await db.execute(select(Size.id).where(Size.company_id == company_id).limit(2))).scalars().all()
            svc = ProductionService(db)
            style = await svc.create_style(StyleCreate(
                name=f"Size Save {uuid4().hex[:6]}", final_output_unit="Pieces",
                sizes=[StyleSizeIn(size_id=s, sort_order=i, quantity=50) for i, s in enumerate(sizes)],
                processes=[StyleProcessIn(seq=1, process_name="Cutting"), StyleProcessIn(seq=2, process_name="Stitching")],
            ), company_id, user_id)
            lot = await svc.create_lot(ProductionLotCreate(style_id=style.id, planned_qty=100), company_id, user_id)
            lot = await svc.get_lot(lot.id, company_id)
            stage = sorted(lot.stages, key=lambda s: s.created_at)[0]
            row = next(r for r in stage.sizes if r.input_qty)
            stage_id, size_id, incoming = stage.id, row.size_id, row.input_qty

            user = SimpleNamespace(user_id=user_id, company_id=company_id, require=lambda *_: None)
            res = await ep.update_stage_size(stage_id, size_id, StageSizeUpdate(accepted_qty=5, rejected_qty=1, rework_qty=0), db, user)
            return incoming, res.data.accepted_qty, res.data.rejected_qty, res.data.pending_qty
        finally:
            await db.rollback()


def test_size_wise_save_returns_pending():
    incoming, accepted, rejected, pending = asyncio.run(_scenario())
    assert (accepted, rejected) == (5, 1)
    assert pending == incoming - 6
