"""Seller payout wallets, revenue split, treasury, and the idempotent demo seed."""


def test_seller_wallet_split_and_treasury(client):
    customer = client.post("/bank/customers", json={"name": "Northmere Industrial Insights", "type": "company"}).json()
    seller = client.post("/bank/sellers", json={"customer_id": customer["customer_id"], "seller_id": "northmere"}).json()
    assert seller["wallet_address"].startswith("0x")
    again = client.post("/bank/sellers", json={"customer_id": customer["customer_id"], "seller_id": "northmere"}).json()
    assert again["wallet_address"] == seller["wallet_address"]

    bad = client.put("/bank/sellers/northmere/split", json={"parties": [
        {"party": "seller", "address": seller["wallet_address"], "pct": 80}]})
    assert bad.status_code == 422
    author = "0x" + "12" * 20
    ok = client.put("/bank/sellers/northmere/split", json={"parties": [
        {"party": "seller", "address": seller["wallet_address"], "pct": 85},
        {"party": "author", "address": author, "pct": 15}]})
    assert ok.status_code == 200
    t = client.get("/bank/sellers/northmere/treasury").json()
    assert [p["pct"] for p in t["split"]] == [85, 15] and t["revenue_total_usdc"] == 0
    assert client.post("/bank/sellers", json={"customer_id": customer["customer_id"], "seller_id": "Bad Id"}
                       ).status_code == 422


def test_demo_seed_is_idempotent(client):
    from bank import seed
    first = seed.seed_demo_buyer()
    second = seed.seed_demo_buyer()
    assert first == second
    assert first["mandate"]["approval_threshold_usdc"] == 1.0 and first["mandate"]["passkey_threshold_usdc"] == 5.0
    s1 = seed.seed_seller("velstrand", "Velstrand Research")
    s2 = seed.seed_seller("velstrand", "Velstrand Research")
    assert s1["wallet_address"] == s2["wallet_address"]
