"""Price list and quotation references kept by the database (audit D-332, G1, G2).

- sales_orders.price_list_id: was ON DELETE SET NULL, so deleting a price
  list silently erased which list had priced an order form. Now NO ACTION:
  the app refuses such a delete with a 409 and the database backs it up.
- customers.price_list_id: the model declared a foreign key, but the
  database never had one. Added NOT VALID, so new writes are checked
  without re-reading (or touching) existing rows.
- quotations.converted_order_id: likewise added NOT VALID.

No data is changed.

Revision ID: 103_price_list_refs
Revises: 102_opening_allocations
"""
from alembic import op

revision = "103_price_list_refs"
down_revision = "102_opening_allocations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE sales_orders DROP CONSTRAINT IF EXISTS sales_orders_price_list_id_fkey")
    op.execute("""ALTER TABLE sales_orders ADD CONSTRAINT sales_orders_price_list_id_fkey
                  FOREIGN KEY (price_list_id) REFERENCES price_lists(id)""")
    op.execute("""
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'customers_price_list_id_fkey') THEN
                ALTER TABLE customers ADD CONSTRAINT customers_price_list_id_fkey
                    FOREIGN KEY (price_list_id) REFERENCES price_lists(id) NOT VALID;
            END IF;
            IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'quotations_converted_order_id_fkey') THEN
                ALTER TABLE quotations ADD CONSTRAINT quotations_converted_order_id_fkey
                    FOREIGN KEY (converted_order_id) REFERENCES sales_orders(id) NOT VALID;
            END IF;
        END $$;
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE quotations DROP CONSTRAINT IF EXISTS quotations_converted_order_id_fkey")
    op.execute("ALTER TABLE customers DROP CONSTRAINT IF EXISTS customers_price_list_id_fkey")
    op.execute("ALTER TABLE sales_orders DROP CONSTRAINT IF EXISTS sales_orders_price_list_id_fkey")
    op.execute("""ALTER TABLE sales_orders ADD CONSTRAINT sales_orders_price_list_id_fkey
                  FOREIGN KEY (price_list_id) REFERENCES price_lists(id) ON DELETE SET NULL""")
