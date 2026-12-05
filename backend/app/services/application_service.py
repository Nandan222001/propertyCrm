"""Applications — step 1 of a booking: the application fee and enrollment fee are taken before any plot is allotted."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.constants import AuditAction, Permission
from app.core.context import ActorContext, PaginationContext
from app.core.exceptions import BusinessRuleError, PermissionDeniedError
from app.core.responses import Paginated
from app.models.application import Application
from app.repositories.application_repository import ApplicationRepository
from app.repositories.customer_repository import CustomerRepository
from app.repositories.property_repository import ProjectRepository
from app.schemas.application import ApplicationCreate, ApplicationResponse
from app.services.base_service import BaseService


class ApplicationService(BaseService[Application]):
    resource = "application"
    repository_class = ApplicationRepository
    permissions = {
        "view": (Permission.BOOKING_VIEW_ALL, Permission.BOOKING_VIEW_OWN),
        "create": Permission.BOOKING_CREATE,
        "update": Permission.BOOKING_UPDATE,
        "delete": Permission.BOOKING_DELETE,
    }

    def __init__(self, db: Session, actor: ActorContext) -> None:
        super().__init__(db, actor)
        self.applications: ApplicationRepository = self.repository  # type: ignore[assignment]
        self.customers = CustomerRepository(db)
        self.projects = ProjectRepository(db)

    def _commissions(self):
        from app.services.commission_service import CommissionService

        return CommissionService(self.db, self.actor)

    def scope_clause(self):
        # Everyone who sees all bookings sees every application; an agent only the ones for their own customers.
        if self.actor.can(Permission.BOOKING_VIEW_ALL):
            return None
        if self.actor.is_customer_portal:          # a customer sees the receipts of their own applications
            return Application.customer_id == (self.actor.customer_id or -1)
        return Application.agent_id == (self.actor.agent_id or -1)

    def serialise(self, application: Application) -> ApplicationResponse:
        return ApplicationResponse(
            id=application.id, public_id=application.public_id, receipt_number=application.receipt_number,
            customer_id=application.customer_id,
            customer_name=application.customer.name if application.customer else None,
            project_id=application.project_id, project_name=application.project.name if application.project else None,
            agent_id=application.agent_id,
            application_fee=application.application_fee, enrollment_fee=application.enrollment_fee,
            credited_amount=application.credited_amount, total=application.total,
            payment_type=application.payment_type, payment_mode=application.payment_mode, reference=application.reference, paid_to=application.paid_to,
            received_on=application.received_on, status=application.status, booking_id=application.booking_id,
            booking_number=application.booking.booking_number if application.booking else None,
            created_at=application.created_at, updated_at=application.updated_at,
        )

    def paginate(self, page: PaginationContext) -> Paginated[Application]:
        return self.list(page, scope_clause=self.scope_clause())

    def record(self, payload: ApplicationCreate) -> Application:
        """Take the application fee and enrollment fee from a customer, and issue the receipt."""
        self._authorise("create")
        customer = self.customers.get_or_404(payload.customer_id)
        project = self.projects.get_or_404(payload.project_id)
        if customer.is_deleted:
            raise BusinessRuleError("This customer record is not available")
        if customer.is_pending_approval:
            raise BusinessRuleError("Customer approval is pending — an admin must approve first")
        if not self.actor.can(Permission.CUSTOMER_VIEW_ALL) and customer.agent_id != self.actor.agent_id:
            raise PermissionDeniedError("This customer belongs to another agent")
        received_on = payload.received_on or date.today()
        application = Application(
            receipt_number=self.applications.next_number(year=received_on.year),
            customer_id=customer.id, project_id=project.id, agent_id=customer.agent_id or self.actor.agent_id,
            application_fee=payload.application_fee, enrollment_fee=payload.enrollment_fee,
            payment_type=payload.payment_type, payment_mode=payload.payment_mode, reference=(payload.reference or None),
            paid_to=(payload.paid_to or "").strip() or None, received_on=received_on, status="OPEN",
            recorded_by_id=self.actor.user_id,
        )
        self.applications.create(application)
        self._commissions().accrue_for_application(application)     # the agent earns on the enrollment fee too
        self._audit(AuditAction.CREATE, application, after={"receipt": application.receipt_number, "total": str(application.total)},
                    summary=f"Application {application.receipt_number}: ₹{application.total} received for {project.name}")
        return application

    def update_application(self, application_id: int, payload) -> Application:
        """Correct the fees, mode, date or reference of an application receipt entered with a mistake."""
        if not self.actor.can(Permission.PAYMENT_APPROVE):
            raise PermissionDeniedError("Only an approver can edit an application receipt")
        application = self.applications.get_or_404(application_id)
        values = payload.model_dump(exclude_unset=True)
        before = {"application_fee": str(application.application_fee), "enrollment_fee": str(application.enrollment_fee),
                  "mode": application.payment_mode, "received_on": str(application.received_on)}
        fee_changes = any(values.get(k) is not None and Decimal(values[k]) != Decimal(getattr(application, k))
                          for k in ("application_fee", "enrollment_fee"))
        if fee_changes:
            # Refuse before anything changes if the commission on the old fee has already been paid out.
            self._commissions().withdraw_for_application(application, delete=True)
        for key in ("application_fee", "enrollment_fee", "payment_type", "payment_mode", "received_on"):
            if values.get(key) is not None:
                setattr(application, key, values[key])
        for key in ("reference", "paid_to"):
            if key in values:
                setattr(application, key, (values[key] or "").strip() or None)
        if application.received_on and application.received_on > date.today():
            raise BusinessRuleError("The enrolment date cannot be in the future")
        if Decimal(application.application_fee) + Decimal(application.enrollment_fee) <= 0:
            raise BusinessRuleError("Enter the application fee and / or the enrollment fee received")
        self.db.flush()
        self.sync_credit(application)                    # corrected fees move the plot's paid amount too
        if fee_changes:
            self._commissions().accrue_for_application(application)   # re-accrued on the corrected fees
        self._audit(AuditAction.UPDATE, application, before=before,
                    after={"application_fee": str(application.application_fee), "enrollment_fee": str(application.enrollment_fee),
                           "mode": application.payment_mode, "received_on": str(application.received_on)},
                    summary=f"Application {application.receipt_number} corrected")
        return application

    def cancel_application(self, application_id: int, reason: str) -> Application:
        """Void an application entered by mistake (or refunded): its fees no longer count as collection."""
        if not self.actor.can(Permission.PAYMENT_APPROVE):
            raise PermissionDeniedError("Only an approver can cancel an application")
        application = self.applications.get_or_404(application_id)
        if application.status == "CANCELLED":
            raise BusinessRuleError("This application is already cancelled")
        if application.status != "OPEN":
            raise BusinessRuleError("A plot is allotted against this application — cancel or delete that booking first")
        self._commissions().withdraw_for_application(application, delete=False)   # its commissions stop counting too
        application.status = "CANCELLED"
        self.db.flush()
        self._audit(AuditAction.REJECT, application, before={"status": "OPEN"}, after={"status": "CANCELLED"},
                    summary=f"Application {application.receipt_number} cancelled: {reason}")
        return application

    def delete_application(self, application_id: int) -> None:
        """Remove an application that has no plot against it. An open one is cancelled first (its fees and commissions
        stop counting), then it is deleted."""
        if not self.actor.can(Permission.PAYMENT_APPROVE):
            raise PermissionDeniedError("Only an approver can delete an application")
        application = self.applications.get_or_404(application_id)
        if application.status == "ALLOTTED":
            raise BusinessRuleError("A plot is allotted against this application — cancel or delete that booking first")
        if application.status == "OPEN":
            self._commissions().withdraw_for_application(application, delete=False)
            application.status = "CANCELLED"
        self._audit(AuditAction.DELETE, application, before={"status": application.status},
                    summary=f"Application {application.receipt_number} cancelled and deleted")
        application.soft_delete(self.actor.name)
        self.db.flush()

    def sync_credit(self, application: Application, booking=None) -> None:
        """Count the customer's fees (application + enrollment) towards the plot they are allotted: the booking's paid
        amount goes up by them and its pending amount down. An open, cancelled or released application credits
        nothing. Safe to call any time: it only moves the difference."""
        from app.services.plan_service import PlanService

        booking = booking or application.booking
        live = (application.status == "ALLOTTED" and booking is not None and not booking.is_deleted
                and booking.status != "REJECTED")
        target = Decimal(application.total) if live else Decimal("0")
        delta = target - Decimal(application.credited_amount)
        if booking is None:
            application.credited_amount = Decimal("0")
            return
        if delta == 0:
            return
        if delta > 0:
            delta = min(delta, max(Decimal(booking.final_price) - Decimal(booking.paid_amount), Decimal("0")))
            if delta <= 0:
                return
            booking.paid_amount = Decimal(booking.paid_amount) + delta
            if booking.plan_id is not None:
                PlanService(self.db, self.actor).allocate_payment(booking.id, delta)
        else:
            take = min(-delta, Decimal(booking.paid_amount))      # paid may already be zero (money records erased)
            booking.paid_amount = Decimal(booking.paid_amount) - take
            if booking.plan_id is not None:
                PlanService(self.db, self.actor).release_payment(booking.id, take)
        application.credited_amount = Decimal(application.credited_amount) + delta
        self.db.flush()
        self._refresh_balances(booking)

    def _refresh_balances(self, booking) -> None:
        """Each payment and receipt prints the balance left after it. The fees counted on the plot lower that balance,
        so the figures already printed are worked out again, oldest payment first."""
        from sqlalchemy import select

        from app.models.payment import Payment, Receipt

        running = self.credited_for_booking(booking.id)
        payments = self.db.execute(select(Payment).where(
            Payment.booking_id == booking.id, Payment.is_deleted.is_(False), Payment.status != "CANCELLED"
        ).order_by(Payment.received_on, Payment.id)).scalars().all()
        for payment in payments:
            running += Decimal(payment.amount)
            left = max(Decimal(booking.final_price) - running, Decimal("0"))
            payment.balance_after = left
            for receipt in self.db.execute(select(Receipt).where(Receipt.payment_id == payment.id)).scalars():
                receipt.balance = left
        self.db.flush()

    def credited_for_booking(self, booking_id: int) -> Decimal:
        """The fees counted in this booking's paid amount (the rest of it is real payments)."""
        return sum((Decimal(a.credited_amount) for a in self.applications.list(filters={"booking_id": booking_id}, limit=50)),
                   Decimal("0"))

    def allot(self, application_id: int, booking) -> Application:
        """The customer has been allotted a plot: close the application against that booking."""
        application = self.applications.get_or_404(application_id)
        if application.customer_id != booking.customer_id:
            raise BusinessRuleError("This application belongs to a different customer")
        if application.status != "OPEN":
            raise BusinessRuleError(f"Application {application.receipt_number} is already {application.status.lower()}")
        application.status = "ALLOTTED"
        application.booking_id = booking.id
        self.db.flush()
        self.sync_credit(application, booking)       # the fees now count towards this plot
        return application

    def reopen_for_booking(self, booking_id: int) -> None:
        """The booking fell through (rejected or deleted): the customer's application is open again for another plot."""
        for application in self.applications.list(filters={"booking_id": booking_id}, limit=50):
            application.status = "OPEN"
            self.sync_credit(application)                # takes the fees back off the booking
            application.booking_id = None
        self.db.flush()
