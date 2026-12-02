# ruff: noqa: F811
"""One whole sale from start to finish, with the numbers worked out by hand.

agent added -> customer added and approved -> application fees -> premium plot -> payment scheme applied ->
booking approved -> payments (allotment + EMIs) -> receipts, ledger, plot status -> commissions along the agent
chain -> profit summary / dashboard -> company hold -> cancellation and deletion put everything back.
"""

from __future__ import annotations

import uuid
from decimal import Decimal as D

from tests.conftest import starting_password
from tests.test_payment_plans import make_plan
from tests.test_workflows import agent_approved_customer  # noqa: F401  (fixture: approved customer of the agent)


def money(value) -> D:
    """The API sends amounts as JSON numbers: compare them to the paisa, not to the float's last digits."""
    return D(str(value)).quantize(D("0.01"))


def _rows(client, headers, path, **params):
    return client.get(f"/api/v1/{path}", headers=headers, params={"page_size": 200, **params}).json()["data"]


def _plot(client, headers, plot_id):
    return next(p for p in _rows(client, headers, "plots") if p["id"] == plot_id)


def _booking(client, headers, booking_id):
    return next(b for b in _rows(client, headers, "bookings") if b["id"] == booking_id)


def _profit(client, headers):
    return {k: money(v) for k, v in client.get("/api/v1/expenses/profit-summary", headers=headers).json()["data"].items()
            if k in ("collected", "commissions", "expenses", "profit")}


def test_a_whole_sale_adds_up_from_agent_to_profit(client, admin_headers, unique_phone):
    # ------------------------------------------------ 1. the project, with premiums, and its plots
    project = client.post("/api/v1/projects", headers=admin_headers, json={
        "name": f"Lifecycle {uuid.uuid4().hex[:6]}", "city": "Nashik", "total_plots": 4,
        "premium_corner": "50000", "premium_park_facing": "20000"}).json()["data"]
    created = client.post("/api/v1/plots/bulk", headers=admin_headers, json={
        "project_id": project["id"], "prefix": "L-", "start": 1, "count": 3, "layout": "Layout A", "facing": "East",
        "area_sqft": "1000", "price": "1000000"})
    assert created.status_code == 201, created.text
    plots = created.json()["data"]
    assert [p["plot_number"] for p in plots] == ["L-1", "L-2", "L-3"] and {p["status"] for p in plots} == {"AVAILABLE"}
    plain, corner, both = plots
    # a corner plot carries the project's corner premium; corner + park carries both; a plain plot carries none
    assert client.patch(f"/api/v1/plots/{corner['id']}", headers=admin_headers, json={"is_corner": True}).status_code == 200
    assert client.patch(f"/api/v1/plots/{both['id']}", headers=admin_headers,
                        json={"is_corner": True, "is_park_facing": True}).status_code == 200
    totals = {p["plot_number"]: (D(p["premium"]), D(p["total_price"])) for p in _rows(client, admin_headers, "plots")
              if p["project_id"] == project["id"]}
    assert totals == {"L-1": (D("0"), D("1000000")), "L-2": (D("50000"), D("1050000")), "L-3": (D("70000"), D("1070000"))}

    # ------------------------------------------------ 2. an agent chain: pool holder 20%, a sub-agent on 12%
    top = client.post("/api/v1/agents", headers=admin_headers, json={
        "name": "Life Top", "email": f"{uuid.uuid4().hex[:8]}@example.demo", "phone": unique_phone,
        "commission_rate": "0.20"})
    assert top.status_code == 201, top.text
    top = top.json()["data"]
    sub_phone = "9" + unique_phone[1:][::-1]
    sub_email = f"{uuid.uuid4().hex[:8]}@example.demo"
    sub = client.post("/api/v1/agents/team", headers=admin_headers, json={
        "name": "Life Sub", "email": sub_email, "phone": sub_phone, "share": "0.12", "parent_agent_id": top["id"]})
    assert sub.status_code == 201, sub.text
    sub = sub.json()["data"]
    assert float(sub["commission_rate"]) == 0.12 and sub["parent_agent_id"] == top["id"]
    tokens = client.post("/api/v1/auth/login", json={"email": sub_email, "password": starting_password("Life Sub", sub_phone)})
    assert tokens.status_code == 200, tokens.text
    sub_headers = {"Authorization": f"Bearer {tokens.json()['data']['tokens']['access_token']}"}

    # ------------------------------------------------ 3. the sub-agent adds a customer; the admin approves
    customer = client.post("/api/v1/customers", headers=sub_headers, json={
        "name": "Life Customer", "email": f"{uuid.uuid4().hex[:8]}@example.demo", "phone": "8" + unique_phone[1:],
        "city": "Nashik", "pincode": "422001", "consent_given": True}).json()["data"]
    assert customer["agent_id"] == sub["id"]
    refused = client.post("/api/v1/applications", headers=sub_headers, json={
        "customer_id": customer["id"], "project_id": project["id"], "application_fee": "500", "enrollment_fee": "5000",
        "payment_mode": "UPI"})
    assert refused.status_code in (400, 409, 422), "an unapproved customer cannot apply yet"
    assert client.post(f"/api/v1/customers/{customer['id']}/decision", headers=admin_headers,
                       json={"status": "APPROVED", "reason": "KYC verified"}).status_code == 200

    # ------------------------------------------------ 4. application: both fees are money received
    before = _profit(client, admin_headers)
    application = client.post("/api/v1/applications", headers=sub_headers, json={
        "customer_id": customer["id"], "project_id": project["id"], "application_fee": "500", "enrollment_fee": "5000",
        "payment_mode": "UPI", "reference": "UTR1"})
    assert application.status_code == 201, application.text
    application = application.json()["data"]
    assert application["status"] == "OPEN" and D(application["total"]) == D("5500")
    after = _profit(client, admin_headers)
    assert after["collected"] - before["collected"] == D("5500")             # application fee 500 + enrollment fee 5,000
    enrol_rows = [c for c in _rows(client, admin_headers, "commissions") if c["application_id"] == application["id"]]
    assert {c["agent_name"] for c in enrol_rows} == {"Life Sub", "Life Top"}
    # the enrollment fee (never the application fee) earns commission along the chain: 12% + 8% = 20% of 5,000
    assert sorted(float(c["gross_amount"]) for c in enrol_rows) == [400.0, 600.0]

    # ------------------------------------------------ 5. the payment scheme, applied to the corner plot
    scheme = make_plan(client, admin_headers, project["id"], {
        "name": "6 months", "kind": "EMI", "discount_percent": "8", "emi_count": 6, "allotment_amount": "100000"})
    quote = client.post("/api/v1/plans/quote", headers=admin_headers, json={
        "plan_id": scheme["id"], "plot_id": corner["id"], "application_id": application["id"]}).json()["data"]
    # price 10,50,000; allotment 1,00,000; discount 8% of (10,50,000 - 1,00,000 - 5,500 fees) = 75,560
    assert D(quote["fees_considered"]) == D("5500") and D(quote["discount_amount"]) == D("75560.00")
    assert D(quote["total_payable"]) == D("100000") + D("950000") - D("75560.00") == D("974440.00")
    assert sum(D(row["amount"]) for row in quote["schedule"]) == D(quote["total_payable"])
    assert len([r for r in quote["schedule"] if r["kind"] == "EMI"]) == 6

    # an agent cannot book at any other price; the scheme's own price goes through and waits for approval
    body = {"customer_id": customer["id"], "plot_id": corner["id"], "plan_id": scheme["id"],
            "application_id": application["id"], "token_amount": "100000"}
    cheat = client.post("/api/v1/bookings", headers=sub_headers, json={**body, "final_price": "900000"})
    assert cheat.status_code in (400, 409, 422) and "fixed at" in cheat.text
    booked = client.post("/api/v1/bookings", headers=sub_headers, json={**body, "final_price": quote["total_payable"]})
    assert booked.status_code == 201, booked.text
    booking = booked.json()["data"]
    assert booking["status"] == "PENDING_APPROVAL" and D(booking["final_price"]) == D("974440.00")
    assert _plot(client, admin_headers, corner["id"])["status"] == "HOLD"        # held while it waits
    clash = client.post("/api/v1/bookings", headers=admin_headers, json={
        "customer_id": customer["id"], "plot_id": corner["id"], "final_price": "1050000"})
    assert clash.status_code in (400, 409), "a held plot cannot be booked twice"
    closed = next(a for a in _rows(client, admin_headers, "applications") if a["id"] == application["id"])
    assert closed["status"] == "ALLOTTED" and closed["booking_id"] == booking["id"]
    # both fees (application 500 + enrollment 5,000) now count towards this plot: paid goes up, pending comes down
    assert money(closed["credited_amount"]) == money("5500")
    assert money(_booking(client, admin_headers, booking["id"])["paid_amount"]) == money("5500")

    # ------------------------------------------------ 6. approval: the plot is booked, the schedule exists
    assert client.post(f"/api/v1/bookings/{booking['id']}/approve", headers=admin_headers, json={"reason": "ok"}).status_code == 200
    assert _plot(client, admin_headers, corner["id"])["status"] == "BOOKED"
    lines = client.get(f"/api/v1/bookings/{booking['id']}/installments", headers=admin_headers).json()["data"]
    assert len(lines) == 7 and D(lines[0]["amount"]) == D("100000")                      # allotment + 6 EMIs
    assert sum(D(i["amount"]) for i in lines) == D("974440.00")

    # ------------------------------------------------ 7. payments: the allotment is already in; then an EMI; overpaying is refused
    pay = lambda amount: client.post("/api/v1/payments", headers=admin_headers, json={   # noqa: E731
        "booking_id": booking["id"], "amount": str(amount), "mode": "UPI"})
    # the allotment (token) was recorded as the first payment when the booking was approved
    assert money(_booking(client, admin_headers, booking["id"])["paid_amount"]) == money("100000") + money("5500")
    emi = money(lines[1]["amount"])
    second = pay(emi)
    assert second.status_code == 201, second.text
    paid = D("100000") + emi
    row = _booking(client, admin_headers, booking["id"])
    fees = money("5500")                                       # the fees count towards the plot as well
    assert money(row["paid_amount"]) == money(paid) + fees and money(row["balance"]) == money(D("974440.00") - paid - fees)
    assert pay("99999999").status_code in (400, 409, 422)
    receipts = [r for r in _rows(client, admin_headers, "receipts") if r["booking_id"] == booking["id"]]
    assert sorted(money(r["amount"]) for r in receipts) == sorted([money("100000"), emi])
    ledger = next(r for r in _rows(client, admin_headers, "ledger") if r["booking_number"] == booking["booking_number"])
    assert money(ledger["paid_amount"]) == money(paid) + fees and money(ledger["balance"]) == money(D("974440.00") - paid - fees)

    # ------------------------------------------------ 8. commissions: each payment once per agent on the chain
    rows = [c for c in _rows(client, admin_headers, "commissions") if c["booking_id"] == booking["id"]]
    assert len(rows) == 4 and {c["agent_name"] for c in rows} == {"Life Sub", "Life Top"}
    sub_total = sum(money(c["gross_amount"]) for c in rows if c["agent_name"] == "Life Sub")
    top_total = sum(money(c["gross_amount"]) for c in rows if c["agent_name"] == "Life Top")
    assert sub_total == money(paid * D("0.12")) and top_total == money(paid * D("0.08"))
    assert {c["source_agent_name"] for c in rows if c["agent_name"] == "Life Top"} == {"Life Sub"}
    mine = _rows(client, sub_headers, "commissions")
    assert {c["agent_name"] for c in mine} == {"Life Sub"}                             # an agent sees only their own

    # ------------------------------------------------ 9. profit summary: fees + payments in, commission out
    now = _profit(client, admin_headers)
    assert now["collected"] - before["collected"] == D("5500") + paid
    commission_made = now["commissions"] - before["commissions"]
    assert commission_made == sub_total + top_total + sum(money(c["gross_amount"]) for c in enrol_rows)
    assert now["profit"] - before["profit"] == D("5500") + paid - commission_made

    # ------------------------------------------------ 10. cancelling a payment takes its money and commission back
    pay_rows = [p for p in _rows(client, admin_headers, "payments") if p["booking_id"] == booking["id"]]
    last = max(pay_rows, key=lambda p: p["id"])
    assert client.post(f"/api/v1/payments/{last['id']}/cancel", headers=admin_headers, json={"reason": "bounced"}).status_code == 200
    assert money(_booking(client, admin_headers, booking["id"])["paid_amount"]) == money(paid - D(str(last["amount"])) + fees)
    live = [c for c in _rows(client, admin_headers, "commissions") if c["booking_id"] == booking["id"] and c["status"] != "CANCELLED"]
    assert len(live) == 2

    # ------------------------------------------------ 11. a company hold keeps a free plot back, in a customer / agent name
    held = client.post(f"/api/v1/plots/{plain['id']}/status", headers=admin_headers, json={
        "status": "COMPANY_HOLD", "customer_id": customer["id"], "agent_id": sub["id"]})
    assert held.status_code == 200 and held.json()["data"]["customer_id"] == customer["id"]
    assert client.post("/api/v1/bookings", headers=admin_headers, json={
        "customer_id": customer["id"], "plot_id": plain["id"], "final_price": "1000000"}).status_code in (400, 409)
    freed = client.post(f"/api/v1/plots/{plain['id']}/status", headers=admin_headers, json={"status": "AVAILABLE"}).json()["data"]
    assert freed["status"] == "AVAILABLE" and freed["customer_id"] is None and freed["agent_id"] is None

    # ------------------------------------------------ 12. deleting the booking frees the plot and reopens the application
    gone = client.post(f"/api/v1/bookings/{booking['id']}/delete", headers=admin_headers,
                       json={"password": "Demo@12345", "delete_payments": True})
    assert gone.status_code == 200, gone.text
    assert _plot(client, admin_headers, corner["id"])["status"] == "AVAILABLE"
    reopened = next(a for a in _rows(client, admin_headers, "applications") if a["id"] == application["id"])
    assert reopened["status"] == "OPEN" and reopened["booking_id"] is None and money(reopened["credited_amount"]) == 0
    final = _profit(client, admin_headers)
    assert final["collected"] - before["collected"] == D("5500")                       # only the fees are still received
