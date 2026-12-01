"""
Tests for the restocking endpoints and the demand fields they depend on.
"""
from datetime import datetime, timedelta


class TestDemandCostFields:
    def test_demand_includes_cost_supplier_and_lead_time(self, client):
        response = client.get("/api/demand")
        assert response.status_code == 200
        data = response.json()
        assert len(data) > 0
        for item in data:
            assert item["unit_cost"] > 0
            assert item["supplier"]
            assert item["lead_time_days"] > 0


class TestCreateRestockOrder:
    def test_create_order_computes_totals_and_lead_time(self, client):
        demand = {d["item_sku"]: d for d in client.get("/api/demand").json()}
        skus = list(demand)[:2]
        payload = {
            "budget": 100000,
            "items": [{"item_sku": s, "quantity": 10} for s in skus],
        }
        response = client.post("/api/restock-orders", json=payload)
        assert response.status_code == 201
        order = response.json()

        expected_total = round(sum(10 * demand[s]["unit_cost"] for s in skus), 2)
        expected_lead = max(demand[s]["lead_time_days"] for s in skus)
        assert order["total_cost"] == expected_total
        assert order["lead_time_days"] == expected_lead
        assert order["status"] == "Submitted"
        assert order["id"].startswith("RST-")
        expected_date = (datetime.now() + timedelta(days=expected_lead)).strftime("%Y-%m-%d")
        assert order["expected_delivery_date"] == expected_date
        assert len(order["items"]) == 2

    def test_empty_items_rejected(self, client):
        response = client.post("/api/restock-orders", json={"budget": 1000, "items": []})
        assert response.status_code == 400

    def test_unknown_sku_rejected(self, client):
        payload = {"budget": 1000, "items": [{"item_sku": "NOPE-999", "quantity": 1}]}
        assert client.post("/api/restock-orders", json=payload).status_code == 400

    def test_non_positive_quantity_rejected(self, client):
        sku = client.get("/api/demand").json()[0]["item_sku"]
        payload = {"budget": 1000, "items": [{"item_sku": sku, "quantity": 0}]}
        assert client.post("/api/restock-orders", json=payload).status_code == 400

    def test_duplicate_sku_rejected(self, client):
        sku = client.get("/api/demand").json()[0]["item_sku"]
        payload = {"budget": 100000, "items": [
            {"item_sku": sku, "quantity": 1}, {"item_sku": sku, "quantity": 1}]}
        assert client.post("/api/restock-orders", json=payload).status_code == 400

    def test_over_budget_rejected(self, client):
        sku = client.get("/api/demand").json()[0]["item_sku"]
        payload = {"budget": 1, "items": [{"item_sku": sku, "quantity": 100}]}
        response = client.post("/api/restock-orders", json=payload)
        assert response.status_code == 400
        assert "exceeds budget" in response.json()["detail"]

    def test_zero_budget_rejected(self, client):
        sku = client.get("/api/demand").json()[0]["item_sku"]
        payload = {"budget": 0, "items": [{"item_sku": sku, "quantity": 1}]}
        assert client.post("/api/restock-orders", json=payload).status_code == 400


class TestListRestockOrders:
    def test_empty_by_default(self, client):
        response = client.get("/api/restock-orders")
        assert response.status_code == 200
        assert response.json() == []

    def test_lists_newest_first(self, client):
        sku = client.get("/api/demand").json()[0]["item_sku"]
        for qty in (1, 2):
            client.post("/api/restock-orders",
                        json={"budget": 100000, "items": [{"item_sku": sku, "quantity": qty}]})
        orders = client.get("/api/restock-orders").json()
        assert [o["items"][0]["quantity"] for o in orders] == [2, 1]
