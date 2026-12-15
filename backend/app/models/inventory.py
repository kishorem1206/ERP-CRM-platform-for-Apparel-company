import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Numeric, SmallInteger, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class InventoryLot(Base):
    __tablename__ = "inventory_lots"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("companies.id"), nullable=False)
    lot_number: Mapped[str] = mapped_column(String(50), nullable=False)
    material_type: Mapped[str] = mapped_column(String(20), nullable=False)
    product_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("products.id"))
    variant_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("product_variants.id"))
    brand_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("brands.id"))
    # Textile attributes
    yarn_count: Mapped[Optional[str]] = mapped_column(String(20))
    ply: Mapped[Optional[str]] = mapped_column(String(10))
    mill: Mapped[Optional[str]] = mapped_column(String(200))
    fibre_type: Mapped[Optional[str]] = mapped_column(String(50))
    blend_composition: Mapped[Optional[str]] = mapped_column(Text)   # text summary
    spinning_type: Mapped[Optional[str]] = mapped_column(String(30))
    treatment: Mapped[Optional[str]] = mapped_column(String(50))
    construction: Mapped[Optional[str]] = mapped_column(String(100))
    gsm: Mapped[Optional[Decimal]] = mapped_column(Numeric(8, 2))
    diameter_inches: Mapped[Optional[Decimal]] = mapped_column(Numeric(8, 2))
    colour: Mapped[Optional[str]] = mapped_column(String(100))
    finish: Mapped[Optional[str]] = mapped_column(String(100))
    # Supplier / invoice
    supplier_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("vendors.id"))
    invoice_number: Mapped[Optional[str]] = mapped_column(String(100))
    invoice_date: Mapped[Optional[date]] = mapped_column(Date)
    unit_cost: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 4))
    # Yarn-specific quantity fields
    bags: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 2))
    kg_per_bag: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 3))
    # Trim-specific
    trim_type: Mapped[Optional[str]] = mapped_column(String(50))
    trim_unit: Mapped[Optional[str]] = mapped_column(String(30))
    # Split-tracking flags
    split_by_colour: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    split_by_dia: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Notes
    notes: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    # Batch identity: where it came from and its own place in FIFO order.
    source_type: Mapped[Optional[str]] = mapped_column(String(30))   # purchase / production / dyeing / adjustment / manual
    source_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True))
    supplier_batch_no: Mapped[Optional[str]] = mapped_column(String(100))
    received_date: Mapped[Optional[date]] = mapped_column(Date)
    manufactured_date: Mapped[Optional[date]] = mapped_column(Date)
    warehouse_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("warehouses.id"))
    location_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("warehouse_locations.id"))
    quality_status: Mapped[str] = mapped_column(String(20), nullable=False, default="passed")   # pending / passed / hold / failed
    rejected_qty: Mapped[Decimal] = mapped_column(Numeric(15, 3), nullable=False, default=Decimal("0"))

    # Relationships
    compositions: Mapped[list["MaterialCompositionItem"]] = relationship(
        back_populates="lot", cascade="all, delete-orphan", lazy="selectin"
    )
    fabric_variants: Mapped[list["FabricVariant"]] = relationship(
        back_populates="lot", cascade="all, delete-orphan", lazy="selectin"
    )
    trim_variants: Mapped[list["TrimVariant"]] = relationship(
        back_populates="lot", cascade="all, delete-orphan", lazy="selectin"
    )


class MaterialCompositionItem(Base):
    __tablename__ = "material_composition_items"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    inventory_lot_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("inventory_lots.id", ondelete="CASCADE"), nullable=False
    )
    fibre_name: Mapped[str] = mapped_column(String(100), nullable=False)
    percentage: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    lot: Mapped["InventoryLot"] = relationship(back_populates="compositions")


class FabricVariant(Base):
    __tablename__ = "fabric_variants"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    inventory_lot_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("inventory_lots.id", ondelete="CASCADE"), nullable=False
    )
    colour: Mapped[Optional[str]] = mapped_column(String(100))
    dia_inches: Mapped[Optional[Decimal]] = mapped_column(Numeric(8, 2))
    notes: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    lot: Mapped["InventoryLot"] = relationship(back_populates="fabric_variants")


class TrimVariant(Base):
    __tablename__ = "trim_variants"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    inventory_lot_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("inventory_lots.id", ondelete="CASCADE"), nullable=False
    )
    colour: Mapped[Optional[str]] = mapped_column(String(100))
    notes: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    lot: Mapped["InventoryLot"] = relationship(back_populates="trim_variants")


class FabricRun(Base):
    __tablename__ = "fabric_runs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("companies.id"), nullable=False)
    run_number: Mapped[str] = mapped_column(String(50), nullable=False)
    construction: Mapped[Optional[str]] = mapped_column(String(200))
    input_lot_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("inventory_lots.id"))
    input_qty: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 4))
    output_qty: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 4))
    wastage_qty: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 4))
    wastage_pct: Mapped[Optional[Decimal]] = mapped_column(Numeric(5, 2))
    output_lot_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("inventory_lots.id"))
    machine: Mapped[Optional[str]] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="open", nullable=False)
    started_at: Mapped[Optional[date]] = mapped_column(Date)
    closed_at: Mapped[Optional[date]] = mapped_column(Date)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))


class FabricDyeing(Base):
    """Grey fabric sent for dyeing and received back in colours. Receiving
    moves the stock: kg leave the grey SKU (e.g. 30s-VL-S/J-34dia) and arrive
    in each dyed SKU (30s-VL-S/J-34dia-Grey), valued at the grey fabric's
    cost plus the dyeing charge, spread over the kg received."""
    __tablename__ = "fabric_dyeings"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("companies.id"), nullable=False)
    dyeing_number: Mapped[str] = mapped_column(String(30), nullable=False)
    dyeing_date: Mapped[date] = mapped_column(Date, nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("products.id"), nullable=False)
    from_variant_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("product_variants.id"))
    warehouse_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("warehouses.id"), nullable=False)
    vendor_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("vendors.id"))
    input_qty: Mapped[Decimal] = mapped_column(Numeric(15, 3), nullable=False)
    output_qty: Mapped[Decimal] = mapped_column(Numeric(15, 3), nullable=False)
    grey_cost: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False, default=0)
    rate_per_kg: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 2))
    dyeing_charge: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False, default=0)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    # done / cancelled. A cancelled dyeing's stock movements are taken back.
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="done", server_default="done")
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    cancelled_by: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    cancel_reason: Mapped[Optional[str]] = mapped_column(Text)
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    lines: Mapped[list["FabricDyeingLine"]] = relationship(back_populates="dyeing", cascade="all, delete-orphan", lazy="selectin")


class FabricDyeingLine(Base):
    __tablename__ = "fabric_dyeing_lines"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    dyeing_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("fabric_dyeings.id", ondelete="CASCADE"), nullable=False)
    colour_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("colours.id"), nullable=False)
    variant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("product_variants.id"), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(15, 3), nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(15, 4), nullable=False, default=0)

    dyeing: Mapped["FabricDyeing"] = relationship(back_populates="lines")


class FabricProduction(Base):
    """Yarn to fabric: yarn is issued (FIFO), goes through the processes this
    fabric needs (knitting, dyeing, compacting...), and the usable output
    becomes a fabric batch costed at everything that went in."""
    __tablename__ = "fabric_productions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("companies.id"), nullable=False)
    production_number: Mapped[str] = mapped_column(String(30), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("products.id"), nullable=False)
    variant_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("product_variants.id"))
    output_warehouse_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("warehouses.id"))
    planned_output_qty: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 3))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")   # draft / in_process / completed / cancelled
    start_date: Mapped[Optional[date]] = mapped_column(Date)
    completed_date: Mapped[Optional[date]] = mapped_column(Date)
    output_qty: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 3))
    rejected_qty: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 3))
    yarn_cost: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False, default=Decimal("0"))
    process_cost: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False, default=Decimal("0"))
    other_cost: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False, default=Decimal("0"))
    total_cost: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 2))
    cost_per_unit: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 4))
    output_lot_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("inventory_lots.id"))
    production_lot_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("production_lots.id", ondelete="SET NULL"))
    gsm: Mapped[Optional[Decimal]] = mapped_column(Numeric(8, 2))
    dia: Mapped[Optional[Decimal]] = mapped_column(Numeric(8, 2))
    colour: Mapped[Optional[str]] = mapped_column(String(100))
    knit_type: Mapped[Optional[str]] = mapped_column(String(100))
    quality_status: Mapped[Optional[str]] = mapped_column(String(20))
    style_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("styles.id", ondelete="SET NULL"))
    # simple: one fabric, generic process steps, closed with a QC + receive (older productions).
    # staged: picked by Style code; knitting / dyeing per colour & dia / compacting / fabric GRN.
    workflow: Mapped[str] = mapped_column(String(20), nullable=False, default="simple")
    notes: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))

    inputs: Mapped[list["FabricProductionInput"]] = relationship(back_populates="production", cascade="all, delete-orphan", lazy="selectin")
    processes: Mapped[list["FabricProductionProcess"]] = relationship(
        back_populates="production", cascade="all, delete-orphan", lazy="selectin", order_by="FabricProductionProcess.seq")
    yarn_plans: Mapped[list["FabricProductionYarnPlan"]] = relationship(cascade="all, delete-orphan", lazy="selectin")
    fabrics: Mapped[list["FabricProductionFabric"]] = relationship(
        cascade="all, delete-orphan", lazy="selectin", order_by="FabricProductionFabric.seq")
    po_yarns: Mapped[list["FabricProductionPoYarn"]] = relationship(cascade="all, delete-orphan", lazy="selectin")
    knitting: Mapped[list["FabricProductionKnitting"]] = relationship(
        cascade="all, delete-orphan", lazy="selectin", order_by="FabricProductionKnitting.created_at")
    dyeing_lines: Mapped[list["FabricProductionDyeingLine"]] = relationship(
        cascade="all, delete-orphan", lazy="selectin", order_by="FabricProductionDyeingLine.created_at")
    extra_rolls: Mapped[list["FabricProductionExtraRoll"]] = relationship(cascade="all, delete-orphan", lazy="selectin")
    compacting: Mapped[list["FabricProductionCompacting"]] = relationship(
        cascade="all, delete-orphan", lazy="selectin", order_by="FabricProductionCompacting.created_at")
    receipts: Mapped[list["FabricProductionReceipt"]] = relationship(
        cascade="all, delete-orphan", lazy="selectin", order_by="FabricProductionReceipt.created_at")


class FabricProductionYarnPlan(Base):
    """The yarn a fabric production is expected to need: the style's yarn
    blend scaled to the fabric wanted (e.g. 65% cotton of 200 kg = 130 kg)."""
    __tablename__ = "fabric_production_yarn_plans"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    production_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("fabric_productions.id", ondelete="CASCADE"), nullable=False)
    product_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("products.id"))
    yarn_name: Mapped[str] = mapped_column(String(200), nullable=False)
    consumption_pct: Mapped[Optional[Decimal]] = mapped_column(Numeric(5, 2))
    planned_qty: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 3))


class FabricProductionInput(Base):
    """One FIFO layer of yarn issued to a fabric production: the yarn batch,
    how much was taken from it and at that batch's own cost."""
    __tablename__ = "fabric_production_inputs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    production_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("fabric_productions.id", ondelete="CASCADE"), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("products.id"), nullable=False)
    variant_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("product_variants.id"))
    inventory_lot_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("inventory_lots.id"))
    warehouse_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("warehouses.id"), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(15, 3), nullable=False)
    returned_qty: Mapped[Decimal] = mapped_column(Numeric(15, 3), nullable=False, default=Decimal("0"))
    unit_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("units.id"), nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(15, 4), nullable=False)
    total_cost: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    inv_transaction_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("inventory_transactions.id"))
    issue_date: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    production: Mapped["FabricProduction"] = relationship(back_populates="inputs")


class FabricProductionProcess(Base):
    __tablename__ = "fabric_production_processes"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    production_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("fabric_productions.id", ondelete="CASCADE"), nullable=False)
    seq: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    process_name: Mapped[str] = mapped_column(String(100), nullable=False)
    process_master_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("process_masters.id", ondelete="SET NULL"))
    mode: Mapped[str] = mapped_column(String(20), nullable=False, default="internal")   # internal / external
    vendor_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("vendors.id"))
    input_qty: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 3))
    input_unit: Mapped[Optional[str]] = mapped_column(String(20))
    output_qty: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 3))
    output_unit: Mapped[Optional[str]] = mapped_column(String(20))
    wastage_qty: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 3))
    rejected_qty: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 3))
    tolerance_pct: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 2))
    rate: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 4))
    cost: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 2))
    start_date: Mapped[Optional[date]] = mapped_column(Date)
    completed_date: Mapped[Optional[date]] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")   # pending / in_process / completed / skipped
    remarks: Mapped[Optional[str]] = mapped_column(Text)

    production: Mapped["FabricProduction"] = relationship(back_populates="processes")


# ── Yarn to Fabric by stages (workflow = 'staged') ──────────────────────────
# Knitting turns the yarn into greige (undyed) fabric at the knitter; dyeing
# splits it into colour x dia lines; each line is compacted and then received
# into our store through a fabric GRN that costs and stocks it.

class FabricProductionFabric(Base):
    """A fabric of the chosen style that this production makes."""
    __tablename__ = "fabric_production_fabrics"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    production_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("fabric_productions.id", ondelete="CASCADE"), nullable=False)
    style_fabric_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("style_fabrics.id", ondelete="SET NULL"))
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("products.id"), nullable=False)
    seq: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)
    planned_qty: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 3))
    gsm: Mapped[Optional[Decimal]] = mapped_column(Numeric(8, 2))
    knit_dia: Mapped[Optional[Decimal]] = mapped_column(Numeric(8, 2))
    finish_dia: Mapped[Optional[Decimal]] = mapped_column(Numeric(8, 2))
    notes: Mapped[Optional[str]] = mapped_column(Text)


class FabricProductionPoYarn(Base):
    """Yarn bought on a PO and delivered straight to the knitter: it never
    enters our stock, and is costed at the PO rate."""
    __tablename__ = "fabric_production_po_yarns"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    production_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("fabric_productions.id", ondelete="CASCADE"), nullable=False)
    purchase_order_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("purchase_orders.id"), nullable=False)
    po_item_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("purchase_order_items.id", ondelete="SET NULL"))
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("products.id"), nullable=False)
    delivered_to_vendor_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("vendors.id"))
    quantity: Mapped[Decimal] = mapped_column(Numeric(15, 3), nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(15, 4), nullable=False)
    total_cost: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    delivery_date: Mapped[Optional[date]] = mapped_column(Date)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class FabricProductionKnitting(Base):
    """One knitting receipt (knitting can be done over several days)."""
    __tablename__ = "fabric_production_knitting"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    production_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("fabric_productions.id", ondelete="CASCADE"), nullable=False)
    production_fabric_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("fabric_production_fabrics.id", ondelete="CASCADE"), nullable=False)
    vendor_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("vendors.id"))
    entry_date: Mapped[date] = mapped_column(Date, nullable=False)
    texture: Mapped[Optional[str]] = mapped_column(String(100))
    loop_length: Mapped[Optional[str]] = mapped_column(String(50))
    gsm: Mapped[Optional[Decimal]] = mapped_column(Numeric(8, 2))
    dia: Mapped[Optional[Decimal]] = mapped_column(Numeric(8, 2))
    yarn_kg: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 3))
    greige_kg: Mapped[Decimal] = mapped_column(Numeric(15, 3), nullable=False)
    rate: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 4))
    cost: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 2))
    notes: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class FabricProductionDyeingLine(Base):
    """Greige sent for dyeing in one colour and dia. The same colour in two
    dias is two lines."""
    __tablename__ = "fabric_production_dyeing_lines"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    production_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("fabric_productions.id", ondelete="CASCADE"), nullable=False)
    production_fabric_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("fabric_production_fabrics.id", ondelete="CASCADE"), nullable=False)
    colour_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("colours.id", ondelete="SET NULL"))
    colour: Mapped[str] = mapped_column(String(100), nullable=False)
    dia: Mapped[Optional[Decimal]] = mapped_column(Numeric(8, 2))
    vendor_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("vendors.id"))
    sent_date: Mapped[Optional[date]] = mapped_column(Date)
    received_date: Mapped[Optional[date]] = mapped_column(Date)
    input_kg: Mapped[Decimal] = mapped_column(Numeric(15, 3), nullable=False)
    output_kg: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 3))
    rate: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 4))
    cost: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 2))
    notes: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class FabricProductionExtraRoll(Base):
    """Fabric rolls issued from our warehouse to the dyer on request, for one
    dyeing line. Taken out of stock at their batch cost."""
    __tablename__ = "fabric_production_extra_rolls"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    production_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("fabric_productions.id", ondelete="CASCADE"), nullable=False)
    dyeing_line_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("fabric_production_dyeing_lines.id", ondelete="CASCADE"), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("products.id"), nullable=False)
    variant_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("product_variants.id"))
    inventory_lot_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("inventory_lots.id"))
    warehouse_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("warehouses.id"), nullable=False)
    unit_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("units.id"), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(15, 3), nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(15, 4), nullable=False)
    total_cost: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    inv_transaction_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("inventory_transactions.id"))
    issue_date: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class FabricProductionCompacting(Base):
    """Dyed fabric of one colour/dia line sent for compacting; the weight
    lost (sent - received) is compacting wastage."""
    __tablename__ = "fabric_production_compacting"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    production_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("fabric_productions.id", ondelete="CASCADE"), nullable=False)
    dyeing_line_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("fabric_production_dyeing_lines.id", ondelete="CASCADE"), nullable=False)
    vendor_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("vendors.id"))
    sent_date: Mapped[Optional[date]] = mapped_column(Date)
    received_date: Mapped[Optional[date]] = mapped_column(Date)
    sent_kg: Mapped[Decimal] = mapped_column(Numeric(15, 3), nullable=False)
    received_kg: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 3))
    rate: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 4))
    cost: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 2))
    notes: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class FabricProductionReceipt(Base):
    """Fabric GRN: finished fabric physically received into our warehouse."""
    __tablename__ = "fabric_production_receipts"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("companies.id"), nullable=False)
    production_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("fabric_productions.id", ondelete="CASCADE"), nullable=False)
    grn_number: Mapped[str] = mapped_column(String(30), nullable=False)
    receipt_date: Mapped[date] = mapped_column(Date, nullable=False)
    warehouse_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("warehouses.id"), nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))

    lines: Mapped[list["FabricProductionReceiptLine"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class FabricProductionReceiptLine(Base):
    """One colour/dia line received, with its cost build-up. Each dyeing line
    is received once."""
    __tablename__ = "fabric_production_receipt_lines"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    receipt_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("fabric_production_receipts.id", ondelete="CASCADE"), nullable=False)
    dyeing_line_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("fabric_production_dyeing_lines.id"), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("products.id"), nullable=False)
    variant_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("product_variants.id"))
    received_kg: Mapped[Decimal] = mapped_column(Numeric(15, 3), nullable=False)
    yarn_cost: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    knitting_cost: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    dyeing_cost: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    extra_roll_cost: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    compacting_cost: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    total_cost: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(15, 4), nullable=False)
    inventory_lot_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("inventory_lots.id"))
    inv_transaction_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("inventory_transactions.id"))


class LotMaterialAllocation(Base):
    """A fabric batch reserved for a garment lot. Reserved stock is kept out of
    everyone else's FIFO picks until it's issued to the lot or released."""
    __tablename__ = "lot_material_allocations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("companies.id"), nullable=False)
    production_lot_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("production_lots.id", ondelete="CASCADE"), nullable=False)
    lot_material_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("lot_materials.id", ondelete="SET NULL"))
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("products.id"), nullable=False)
    variant_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("product_variants.id"))
    inventory_lot_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("inventory_lots.id"), nullable=False)
    warehouse_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("warehouses.id"), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(15, 3), nullable=False)
    issued_qty: Mapped[Decimal] = mapped_column(Numeric(15, 3), nullable=False, default=Decimal("0"))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="reserved")   # reserved / issued / released
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))


class InventoryTransaction(Base):
    __tablename__ = "inventory_transactions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("companies.id"), nullable=False)
    transaction_type: Mapped[str] = mapped_column(String(30), nullable=False)
    reference_type: Mapped[str | None] = mapped_column(String(50))
    reference_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    material_type: Mapped[str] = mapped_column(String(20), nullable=False)
    product_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("products.id"), nullable=False)
    variant_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("product_variants.id"))
    warehouse_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("warehouses.id"), nullable=False)
    location_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("warehouse_locations.id"))
    lot_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("inventory_lots.id"))
    quantity: Mapped[Decimal] = mapped_column(Numeric(15, 4), nullable=False)
    unit_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("units.id"), nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(15, 4), nullable=False, default=Decimal("0"))
    total_cost: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False, default=Decimal("0"))
    direction: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    transaction_date: Mapped[date] = mapped_column(Date, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    previous_balance: Mapped[Decimal | None] = mapped_column(Numeric(15, 4))
    new_balance: Mapped[Decimal | None] = mapped_column(Numeric(15, 4))
    adjustment_type: Mapped[str | None] = mapped_column(String(10))
    transfer_group_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    # Manual inventory-ageing date correction (Phase 10 §32/Inventory ageing)
    # — transaction_date itself is never overwritten; a correction is an
    # explicit, audited override used only by ageing calculations.
    corrected_date: Mapped[date | None] = mapped_column(Date)
    date_corrected_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    date_corrected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
