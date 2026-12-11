"""Database row-level security as a backstop for tenant isolation.

Adds a role `erp_app` (no login, not a superuser, cannot bypass row security)
and, on every table that carries company_id (except the platform audit log),
a policy `tenant_isolation` that lets erp_app see and write only rows of the
company named in the `app.company_id` setting.

Nothing changes for the connecting user: it owns the tables, and owners are
not subject to these policies. Company requests switch to erp_app only when
the DB_TENANT_RLS setting is on (see app/db/tenant_context.py).

Additive: no data is touched. Downgrade removes the policies and the role.

If the database user may not create roles (some hosted databases), the
migration leaves a notice and adds no policies; the app then keeps working
exactly as before as long as DB_TENANT_RLS stays off.

Revision ID: 084_tenant_rls
Revises: 083_platform_admin
"""
from alembic import op

revision = "084_tenant_rls"
down_revision = "083_platform_admin"
branch_labels = None
depends_on = None

ROLE = "erp_app"
POLICY = "tenant_isolation"
EXCLUDED = ("platform_audit_log",)  # platform-wide, company_id may be blank

# Tables that carry company_id, found at run time so the list never drifts.
_COMPANY_TABLES = f"""
    SELECT c.table_name FROM information_schema.columns c
    JOIN information_schema.tables t
      ON t.table_schema = c.table_schema AND t.table_name = c.table_name
    WHERE c.table_schema = current_schema() AND c.column_name = 'company_id'
      AND t.table_type = 'BASE TABLE'
      AND c.table_name NOT IN ({", ".join(f"'{t}'" for t in EXCLUDED)})
"""


def upgrade():
    op.execute(f"""
    DO $$
    BEGIN
      IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROLE}') THEN
        CREATE ROLE {ROLE} NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT;
      END IF;
      EXECUTE format('GRANT {ROLE} TO %I', current_user);
    EXCEPTION WHEN insufficient_privilege THEN
      RAISE NOTICE 'Row security not set up: this database user may not create or grant roles';
    END $$;
    """)
    op.execute(f"""
    DO $$
    DECLARE t text;
    BEGIN
      IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROLE}') THEN
        RETURN;
      END IF;
      EXECUTE format('GRANT USAGE ON SCHEMA %I TO {ROLE}', current_schema());
      EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA %I TO {ROLE}', current_schema());
      EXECUTE format('GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA %I TO {ROLE}', current_schema());
      EXECUTE format('ALTER DEFAULT PRIVILEGES IN SCHEMA %I GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {ROLE}', current_schema());
      EXECUTE format('ALTER DEFAULT PRIVILEGES IN SCHEMA %I GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO {ROLE}', current_schema());
      FOR t IN {_COMPANY_TABLES} LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS {POLICY} ON %I', t);
        EXECUTE format(
          'CREATE POLICY {POLICY} ON %I TO {ROLE} '
          'USING (company_id = NULLIF(current_setting(''app.company_id'', true), '''')::uuid) '
          'WITH CHECK (company_id = NULLIF(current_setting(''app.company_id'', true), '''')::uuid)', t);
      END LOOP;
    END $$;
    """)


def downgrade():
    op.execute(f"""
    DO $$
    DECLARE t text;
    BEGIN
      FOR t IN {_COMPANY_TABLES} LOOP
        EXECUTE format('DROP POLICY IF EXISTS {POLICY} ON %I', t);
        EXECUTE format('ALTER TABLE %I DISABLE ROW LEVEL SECURITY', t);
      END LOOP;
      IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROLE}') THEN
        EXECUTE format('ALTER DEFAULT PRIVILEGES IN SCHEMA %I REVOKE ALL ON TABLES FROM {ROLE}', current_schema());
        EXECUTE format('ALTER DEFAULT PRIVILEGES IN SCHEMA %I REVOKE ALL ON SEQUENCES FROM {ROLE}', current_schema());
        EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA %I FROM {ROLE}', current_schema());
        EXECUTE format('REVOKE ALL ON ALL SEQUENCES IN SCHEMA %I FROM {ROLE}', current_schema());
        EXECUTE format('REVOKE ALL ON SCHEMA %I FROM {ROLE}', current_schema());
        DROP ROLE {ROLE};
      END IF;
    END $$;
    """)
