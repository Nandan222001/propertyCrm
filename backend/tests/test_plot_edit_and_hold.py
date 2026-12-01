"""Add plots, then edit them (size, rate, price, facing); company hold in a customer's / agent's name."""

import uuid

import pytest


@pytest.fixture()
def customer(client, admin_headers, unique_email, unique_phone):
    created = client.post("/api/v1/customers", headers=admin_headers, json={
        "name": "Hold Customer", "email": unique_email, "phone": unique_phone, "city": "Mumbai",
        "pincode": "400001", "consent_given": True})
    assert created.status_code == 201, created.text
    return created.json()["data"]


def _project_with_plots(client, admin_headers):
    project = client.post("/api/v1/projects", headers=admin_headers, json={
        "name": f"Edit Plots {uuid.uuid4().hex[:5]}", "city": "Pune", "total_plots": 3}).json()["data"]
    created = client.post("/api/v1/plots/bulk", headers=admin_headers, json={
        "project_id": project["id"], "prefix": "E-", "start": 1, "count": 3, "layout": "Layout 1",
        "facing": "East", "area_sqft": "1500", "price": "1200000"})
    assert created.status_code == 201, created.text
    return created.json()["data"]


def test_a_plot_just_added_can_be_edited_for_size_price_and_facing(client, admin_headers):
    plot = _project_with_plots(client, admin_headers)[0]
    # 50 x 30 ft = 1500 sq.ft ; the form sends the area, and a rate of ₹1,600 / sq.ft gives ₹24,00,000
    edited = client.patch(f"/api/v1/plots/{plot['id']}", headers=admin_headers, json={
        "layout": "Layout 2", "area_sqft": "1800", "price": "2880000", "facing": "North-East", "is_corner": True})
    assert edited.status_code == 200, edited.text
    data = edited.json()["data"]
    assert (data["layout"], float(data["area_sqft"]), float(data["price"]), data["facing"], data["is_corner"]) == (
        "Layout 2", 1800.0, 2880000.0, "North-East", True)
    again = next(p for p in client.get("/api/v1/plots?page_size=200&search=E-", headers=admin_headers).json()["data"]
                 if p["id"] == plot["id"])
    assert float(again["area_sqft"]) == 1800.0 and float(again["price"]) == 2880000.0
    # the other plots of the run are untouched
    others = [p for p in client.get("/api/v1/plots?page_size=200&search=E-", headers=admin_headers).json()["data"]
              if p["project_id"] == plot["project_id"] and p["id"] != plot["id"]]
    assert others and all(float(p["area_sqft"]) == 1500.0 for p in others)


def test_company_hold_with_optional_customer_and_agent(client, admin_headers, customer):
    plots = _project_with_plots(client, admin_headers)
    agents = client.get("/api/v1/agents?page_size=200", headers=admin_headers).json()["data"]
    url = lambda p: f"/api/v1/plots/{p['id']}/status"      # noqa: E731
    # neither: simply kept back
    plain = client.post(url(plots[0]), headers=admin_headers, json={"status": "COMPANY_HOLD"})
    assert plain.status_code == 200, plain.text
    assert plain.json()["data"]["customer_id"] is None and plain.json()["data"]["agent_id"] is None
    # customer and agent
    both = client.post(url(plots[1]), headers=admin_headers, json={
        "status": "COMPANY_HOLD", "customer_id": customer["id"], "agent_id": agents[0]["id"]})
    assert both.status_code == 200, both.text
    held = both.json()["data"]
    assert held["status"] == "COMPANY_HOLD"
    assert held["customer_id"] == customer["id"] and held["agent_id"] == agents[0]["id"]
    # unknown ids are refused
    assert client.post(url(plots[2]), headers=admin_headers, json={
        "status": "COMPANY_HOLD", "customer_id": 99999999}).status_code in (400, 404, 409, 422)
    # releasing clears both
    freed = client.post(url(plots[1]), headers=admin_headers, json={"status": "AVAILABLE"}).json()["data"]
    assert freed["status"] == "AVAILABLE" and freed["customer_id"] is None and freed["agent_id"] is None
