"""Order Booking Form (OBF) fields on sales orders.

A sales order becomes the client's order booking form: the buyer's PO number
is its number (unique per customer among orders that aren't cancelled), and
it carries a ship-to address, agent and commission, transport and
destination, the price list its rates came from, and whether it is taxed as
interstate (IGST). Lines get free (complement) items, pieces per box and
boxes, a line number, and their share of order-level discounts. Price lists
get a kind: wholesale or retail.

Additive only. Existing orders get intrastate from their IGST and their
total quantity; their lines keep no line number (shown as before).

Revision ID: 094_order_booking_form
Revises: 093_stage_sub_processes
"""
import sqlalchemy as sa
from alembic import op

revision = "094_order_booking_form"
down_revision = "093_stage_sub_processes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    add = op.add_column
    add("sales_orders", sa.Column("ship_to_address_id", sa.UUID(),
                                  sa.ForeignKey("customer_addresses.id", ondelete="SET NULL")))
    add("sales_orders", sa.Column("agent_id", sa.UUID(), sa.ForeignKey("users.id")))
    add("sales_orders", sa.Column("agent_commission_pct", sa.Numeric(5, 2)))
    add("sales_orders", sa.Column("transport_name", sa.String(150)))
    add("sales_orders", sa.Column("destination", sa.String(150)))
    add("sales_orders", sa.Column("price_list_id", sa.UUID(),
                                  sa.ForeignKey("price_lists.id", ondelete="SET NULL")))
    add("sales_orders", sa.Column("intrastate", sa.Boolean(), nullable=False, server_default=sa.true()))
    add("sales_orders", sa.Column("round_off", sa.Numeric(15, 2), nullable=False, server_default="0"))
    add("sales_orders", sa.Column("received_amount", sa.Numeric(15, 2), nullable=False, server_default="0"))
    add("sales_orders", sa.Column("total_qty", sa.Numeric(15, 4), nullable=False, server_default="0"))
    add("sales_orders", sa.Column("total_boxes", sa.Numeric(15, 2), nullable=False, server_default="0"))

    add("sales_order_items", sa.Column("is_free", sa.Boolean(), nullable=False, server_default=sa.false()))
    add("sales_order_items", sa.Column("pieces_per_box", sa.Integer()))
    add("sales_order_items", sa.Column("boxes", sa.Numeric(15, 2)))
    add("sales_order_items", sa.Column("line_no", sa.SmallInteger()))
    add("sales_order_items", sa.Column("order_discount_amount", sa.Numeric(15, 2), nullable=False, server_default="0"))

    add("price_lists", sa.Column("kind", sa.String(20), nullable=False, server_default="wholesale"))

    op.execute("UPDATE sales_orders SET intrastate = false WHERE COALESCE(igst_amount, 0) > 0")
    op.execute("""
        UPDATE sales_orders so SET total_qty = t.qty
        FROM (SELECT sales_order_id, SUM(quantity) AS qty FROM sales_order_items GROUP BY sales_order_id) t
        WHERE t.sales_order_id = so.id
    """)
    # Built only when no customer already has two live orders with one PO
    # number, so an older duplicate can't stop the deploy. Without the index
    # the order form's own "PO already booked" check still applies.
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM sales_orders
                WHERE customer_po_number IS NOT NULL AND status <> 'cancelled'
                GROUP BY company_id, customer_id, lower(customer_po_number)
                HAVING count(*) > 1
            ) THEN
                RAISE NOTICE 'uq_sales_orders_buyer_po not built: some customers have duplicate buyer PO numbers';
            ELSE
                CREATE UNIQUE INDEX uq_sales_orders_buyer_po
                ON sales_orders (company_id, customer_id, lower(customer_po_number))
                WHERE customer_po_number IS NOT NULL AND status <> 'cancelled';
            END IF;
        END $$;
    """)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_sales_orders_buyer_po")
    op.drop_column("price_lists", "kind")
    for col in ("order_discount_amount", "line_no", "boxes", "pieces_per_box", "is_free"):
        op.drop_column("sales_order_items", col)
    for col in ("total_boxes", "total_qty", "received_amount", "round_off", "intrastate", "price_list_id",
                "destination", "transport_name", "agent_commission_pct", "agent_id", "ship_to_address_id"):
        op.drop_column("sales_orders", col)
