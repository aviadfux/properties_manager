"""First-run registration: the first organization and its first user, created from the browser.

The API's role (pm_app) cannot create organizations. These two functions are the one exception, and
they only work while the system is empty: as soon as there is a user or an organization, creating
refuses. They run with the owner's rights (SECURITY DEFINER), so the API gets exactly this ability
and nothing more.

Revision: 0002
Previous: 0001
"""

from alembic import op

from app.db import rls

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

CREATE_ARGS = "text, text, text, text, text"


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION is_first_run() RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
        AS $$ SELECT NOT EXISTS (SELECT 1 FROM users) AND NOT EXISTS (SELECT 1 FROM organizations) $$
        """
    )
    op.execute(
        """
        CREATE FUNCTION create_first_organization(
            p_organization_name text, p_language text, p_user_name text, p_email text, p_password_hash text
        ) RETURNS TABLE (new_organization_id uuid, new_user_id uuid)
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp
        AS $$
        DECLARE
            v_org uuid := gen_random_uuid();
            v_user uuid := gen_random_uuid();
        BEGIN
            -- One at a time: two people submitting at once cannot both become the first user.
            LOCK TABLE users, organizations IN SHARE ROW EXCLUSIVE MODE;
            IF EXISTS (SELECT 1 FROM users) OR EXISTS (SELECT 1 FROM organizations) THEN
                RAISE EXCEPTION 'already_set_up' USING ERRCODE = 'P0001';
            END IF;
            INSERT INTO organizations (id, name, default_language, currency, timezone)
                VALUES (v_org, p_organization_name, p_language, 'ILS', 'Asia/Jerusalem');
            INSERT INTO users (id, email, name, password_hash, totp_enabled, active)
                VALUES (v_user, lower(p_email), p_user_name, p_password_hash, false, true);
            INSERT INTO memberships (id, organization_id, user_id, role, active)
                VALUES (gen_random_uuid(), v_org, v_user, 'managing_director', true);
            RETURN QUERY SELECT v_org, v_user;
        END
        $$
        """
    )
    for signature in ("is_first_run()", f"create_first_organization({CREATE_ARGS})"):
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO {rls.APP_ROLE}")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION create_first_organization({CREATE_ARGS})")
    op.execute("DROP FUNCTION is_first_run()")
