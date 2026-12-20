"""Give agents the commission on payments that were received while their booking was still pending approval.

Before the fix, a commission accrued only on payments recorded after the booking was confirmed, so money taken
before approval earned the agent nothing. Safe to run again: a payment that already has its commission is skipped,
and only confirmed / agreement / registered bookings with an agent earn anything.

    cd backend && PYTHONPATH=. .venv/bin/python scripts/backfill_booking_commissions.py
"""

from __future__ import annotations

from sqlalchemy import func, select

from app.core.context import ActorContext
from app.db.session import session_scope
from app.db.tenancy import set_scope
from app.models.booking import Booking
from app.models.payment import Commission, Payment
from app.models.tenant import Tenant
from app.models.user import User
from app.services.payment_service import PaymentService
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
            rbac = RBACService(db)
            granted, revoked = rbac.overrides(admin)
            actor = ActorContext(user_id=admin.id, public_id=admin.public_id, name=admin.name, email=admin.email, role=admin.role,
                                 customer_id=None, agent_id=None, tenant_id=tenant_id, tenant_name=None,
                                 extra_permissions=granted, revoked_permissions=revoked, ip_address="127.0.0.1",
                                 user_agent="backfill", request_id="backfill")
            service = PaymentService(db, actor)
            count = lambda: db.execute(select(func.count(Commission.id)).where(  # noqa: E731
                Commission.payment_id.is_not(None), Commission.is_deleted == 0)).scalar_one()
            before = count()
            bookings = db.execute(select(Booking).where(
                Booking.is_deleted == 0, Booking.agent_id.is_not(None),
                Booking.status.in_(("CONFIRMED", "AGREEMENT", "REGISTERED")))).scalars().all()
            for booking in bookings:
                for payment in db.execute(select(Payment).where(
                        Payment.booking_id == booking.id, Payment.is_deleted == 0,
                        Payment.status != "CANCELLED")).scalars().all():
                    service._maybe_create_commission(booking, payment)
            db.flush()
            print(f"tenant {tenant_id}: {count() - before} commission row(s) created")


if __name__ == "__main__":
    main()
