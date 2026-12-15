"""Request timelines, lockers and pickup PINs.

request_status_history   one row per status a request reaches, written by a
                         trigger so every code path is covered
lockers                  pickup sites shown to requesters
pickup_pins              the locker PIN, encrypted, for the person it belongs
                         to; requests.metadata keeps only its bcrypt hash

Revision ID: 052_request_history_and_pickups
Revises: 051_requester_accounts
"""

from collections.abc import Sequence

from alembic import op

revision: str = "052_request_history_and_pickups"
down_revision: str | None = "051_requester_accounts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SYSTEM = (
    "COALESCE(NULLIF(current_setting('app.rls_mode', true), ''), 'system') = 'system'"
)


def _owner(tbl: str) -> str:
    return (
        "current_setting('app.rls_mode', true) = 'requester' "
        f"AND EXISTS (SELECT 1 FROM requests r WHERE r.id = {tbl}.request_id "
        "AND r.token_hash = current_setting('app.token_hash', true))"
    )


def upgrade() -> None:
    op.execute("""
        CREATE TABLE request_status_history (
            id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            request_id UUID NOT NULL REFERENCES requests(id) ON DELETE CASCADE,
            status TEXT NOT NULL,
            changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute(
        "CREATE INDEX idx_request_status_history_request "
        "ON request_status_history(request_id, id)"
    )
    op.execute(
        "CREATE INDEX idx_request_status_history_status "
        "ON request_status_history(status, changed_at)"
    )
    # Older requests: only the status they are in now is known.
    op.execute("""
        INSERT INTO request_status_history (request_id, status, changed_at)
        SELECT id, status, updated_at FROM requests
    """)
    op.execute("""
        CREATE FUNCTION record_request_status() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'INSERT' OR NEW.status IS DISTINCT FROM OLD.status THEN
                INSERT INTO request_status_history (request_id, status)
                VALUES (NEW.id, NEW.status);
            END IF;
            RETURN NULL;
        END
        $$
    """)
    op.execute("""
        CREATE TRIGGER trg_record_request_status
        AFTER INSERT OR UPDATE OF status ON requests
        FOR EACH ROW EXECUTE FUNCTION record_request_status()
    """)

    op.execute("""
        CREATE TABLE pickup_pins (
            request_id UUID PRIMARY KEY REFERENCES requests(id) ON DELETE CASCADE,
            pin_encrypted TEXT NOT NULL,
            expires_at TIMESTAMPTZ NOT NULL
        )
    """)
    op.execute("CREATE INDEX idx_pickup_pins_expires ON pickup_pins(expires_at)")

    for tbl in ("request_status_history", "pickup_pins"):
        op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {tbl}_system_bypass ON {tbl} FOR ALL "
            f"USING ({_SYSTEM}) WITH CHECK ({_SYSTEM})"
        )
        op.execute(
            f"CREATE POLICY {tbl}_requester_read ON {tbl} FOR SELECT "
            f"USING ({_owner(tbl)})"
        )
        op.execute(
            f"CREATE POLICY {tbl}_requester_add ON {tbl} FOR INSERT "
            f"WITH CHECK ({_owner(tbl)})"
        )
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mtc_rls_scoped') THEN
                GRANT SELECT, INSERT ON request_status_history, pickup_pins
                    TO mtc_rls_scoped;
            END IF;
        END
        $$;
    """)

    op.execute("""
        CREATE TABLE lockers (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            area TEXT NOT NULL,
            address TEXT NOT NULL,
            hours TEXT NOT NULL,
            active BOOLEAN NOT NULL DEFAULT TRUE
        )
    """)
    # The three sites the web, SMS and USSD flows already offer.
    op.execute("""
        INSERT INTO lockers (id, name, area, address, hours) VALUES
            ('kibera-hub', 'Kibera Hub', 'Kibera', 'Kibera', 'Open 24 hours'),
            ('mathare-central', 'Mathare Central', 'Mathare', 'Mathare', 'Open 6am to 10pm'),
            ('kawangware-station', 'Kawangware Station', 'Kawangware', 'Kawangware', 'Open 24 hours')
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS lockers")
    op.execute("DROP TABLE IF EXISTS pickup_pins")
    op.execute("DROP TRIGGER IF EXISTS trg_record_request_status ON requests")
    op.execute("DROP FUNCTION IF EXISTS record_request_status()")
    op.execute("DROP TABLE IF EXISTS request_status_history")
