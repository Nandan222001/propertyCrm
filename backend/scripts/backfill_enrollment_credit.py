"""Count the fees (application + enrollment) of every already-allotted application towards its booking's paid amount.

Safe to run again: only the difference is moved, so a second run changes nothing. Open / cancelled applications credit nothing.

    cd backend && PYTHONPATH=. .venv/bin/python scripts/backfill_enrollment_credit.py
"""

from __future__ import annotations

from sqlalchemy import select

from app.core.context import ActorContext
from app.db.session import session_scope
from app.db.tenancy import set_scope
from app.models.application import Application
from app.models.tenant import Tenant
from app.models.user import User
from app.services.application_service import ApplicationService
from app.services.rbac_service import RBACService


def main() -> None:
    with session_scope() as db:
        tenant_ids = [t.id for t in db.execute(select(Tenant)).scalars()]
    for tenant_id in tenant_ids:
        with session_scope() as db:
            set_scope(db, tenant_id)
            admin = db.execute(select(User).where(User.tenant_id == tenant_id, User.role == "ADMIN", User.is_deleted == 0)).scalars().first()
            if admin is None:
                continue
            granted, revoked = RBACService(db).overrides(admin)
            actor = ActorContext(user_id=admin.id, public_id=admin.public_id, name=admin.name, email=admin.email, role=admin.role,
                                 customer_id=None, agent_id=None, tenant_id=tenant_id, tenant_name=None,
                                 extra_permissions=granted, revoked_permissions=revoked, ip_address="127.0.0.1",
                                 user_agent="backfill", request_id="backfill")
            service = ApplicationService(db, actor)
            moved = 0
            for application in db.execute(select(Application).where(Application.is_deleted == 0)).scalars().all():
                before = application.credited_amount
                service.sync_credit(application)
                if application.status == "ALLOTTED" and application.booking is not None and application.credited_amount > 0:
                    service._refresh_balances(application.booking)      # the balances printed on its payments and receipts
                if application.credited_amount != before:
                    moved += 1
            print(f"tenant {tenant_id}: {moved} application(s) credited")


if __name__ == "__main__":
    main()
