"""Registering further organizations from the browser, with the server's setup code (like the first one).

The API's role (pm_app) still cannot create organizations itself: this function is the one way, with the
owner's rights (SECURITY DEFINER). It creates a new organization and its managing director only; it
never adds anyone to an existing organization, and refuses an email that already has an account.

Revision: 0008
Previous: 0007
"""

from alembic import op

from app.db import rls

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

SIGNATURE = "create_organization(text, text, text, text, text)"


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION create_organization(
            p_organization_name text, p_language text, p_user_name text, p_email text, p_password_hash text
        ) RETURNS TABLE (new_organization_id uuid, new_user_id uuid)
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp
        AS $$
        DECLARE
            v_org uuid := gen_random_uuid();
            v_user uuid := gen_random_uuid();
        BEGIN
            -- One at a time, so two registrations with the same email cannot both pass the check.
            LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE;
            IF EXISTS (SELECT 1 FROM users WHERE email = lower(p_email)) THEN
                RAISE EXCEPTION 'email_taken' USING ERRCODE = 'P0001';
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
    op.execute(f"REVOKE ALL ON FUNCTION {SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {SIGNATURE} TO {rls.APP_ROLE}")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {SIGNATURE}")
