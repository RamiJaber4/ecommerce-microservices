from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

UNKNOWN_ID = "0190f0f0-0000-7000-8000-000000000000"


@pytest.fixture
def category_id(client: TestClient, admin_headers: dict) -> str:
    response = client.post(
        "/categories",
        json={"name": "Laptops", "slug": "laptops"},
        headers=admin_headers,
    )
    return response.json()["id"]


@pytest.fixture
def create_product(client: TestClient, admin_headers: dict, category_id: str):
    def create(**fields) -> dict:
        payload = {
            "sku": "LP-100",
            "name": "Laptop Pro 14",
            "price": "1299.99",
            "category_id": category_id,
            **fields,
        }
        response = client.post("/products", json=payload, headers=admin_headers)
        assert response.status_code == 201, response.text
        return response.json()

    return create


# --- create ---------------------------------------------------------------------------------


def test_admin_creates_product(create_product, category_id: str):
    product = create_product(
        sku=" lp-100 ",
        description="14-inch laptop",
        image_url="https://cdn.example.com/products/lp-100.jpg",
    )

    assert product["sku"] == "LP-100"
    assert product["price"] == "1299.99"  # a string, so no float rounding on the way
    assert product["image_url"] == "https://cdn.example.com/products/lp-100.jpg"
    assert product["category_id"] == category_id
    assert product["is_active"] is True


def test_price_is_stored_exactly(create_product, engine: Engine):
    create_product(price="0.10")

    with engine.connect() as connection:
        assert connection.scalar(text("SELECT price FROM products")) == Decimal("0.10")


def test_duplicate_sku_returns_409(create_product, client: TestClient, admin_headers: dict):
    product = create_product()

    # Same SKU in different case: normalized to the same value, so still a duplicate.
    response = client.post(
        "/products",
        json={
            "sku": "lp-100",
            "name": "Another",
            "price": "1.00",
            "category_id": product["category_id"],
        },
        headers=admin_headers,
    )

    assert response.status_code == 409
    assert response.json() == {"detail": "A product with this SKU already exists"}


def test_unknown_category_returns_422(client: TestClient, admin_headers: dict):
    response = client.post(
        "/products",
        json={"sku": "X-1", "name": "X", "price": "1.00", "category_id": UNKNOWN_ID},
        headers=admin_headers,
    )

    assert response.status_code == 422
    assert response.json() == {"detail": "Category does not exist"}


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"price": "-1.00"}, id="negative-price"),
        pytest.param({"price": "1.999"}, id="three-decimals"),
        pytest.param({"price": "10000000000.00"}, id="price-too-large"),
        pytest.param({"price": "abc"}, id="price-not-a-number"),
        pytest.param({"sku": "has space"}, id="sku-with-space"),
        pytest.param({"sku": ""}, id="empty-sku"),
        pytest.param({"name": "   "}, id="blank-name"),
        pytest.param({"image_url": "not a url"}, id="bad-url"),
        pytest.param({"image_url": "ftp://cdn.example.com/a.jpg"}, id="non-http-url"),
        pytest.param({"image_url": "javascript:alert(1)"}, id="javascript-url"),
        pytest.param({"stock": 5}, id="unknown-field"),
    ],
)
def test_invalid_product_returns_422(
    client: TestClient,
    admin_headers: dict,
    category_id: str,
    overrides: dict,
):
    payload = {"sku": "X-1", "name": "X", "price": "1.00", "category_id": category_id}

    response = client.post("/products", json=payload | overrides, headers=admin_headers)

    assert response.status_code == 422


# --- read -----------------------------------------------------------------------------------


def test_anyone_can_read_active_product(client: TestClient, create_product):
    product = create_product()

    assert client.get(f"/products/{product['id']}").json() == product


def test_inactive_product_is_hidden_from_customers_but_not_admins(
    client: TestClient,
    create_product,
    customer_headers: dict,
    admin_headers: dict,
):
    product = create_product(is_active=False)
    path = f"/products/{product['id']}"

    assert client.get(path).status_code == 404
    assert client.get(path, headers=customer_headers).status_code == 404
    assert client.get(path, headers=admin_headers).status_code == 200


def test_invalid_token_on_public_endpoint_is_still_401(client: TestClient, create_product):
    product = create_product()

    response = client.get(f"/products/{product['id']}", headers={"Authorization": "Bearer x"})

    assert response.status_code == 401


# --- list -----------------------------------------------------------------------------------


def test_list_newest_first_with_pagination(client: TestClient, create_product):
    for number in range(5):
        create_product(sku=f"SKU-{number}", name=f"Product {number}")

    first = client.get("/products", params={"limit": 2}).json()
    second = client.get("/products", params={"limit": 2, "offset": 2}).json()

    assert first["total"] == 5
    assert [p["sku"] for p in first["items"]] == ["SKU-4", "SKU-3"]
    assert [p["sku"] for p in second["items"]] == ["SKU-2", "SKU-1"]
    assert (second["limit"], second["offset"]) == (2, 2)


def test_list_filters_by_category(
    client: TestClient,
    create_product,
    admin_headers: dict,
):
    phones = client.post(
        "/categories",
        json={"name": "Phones", "slug": "phones"},
        headers=admin_headers,
    ).json()
    create_product(sku="LP-1")
    create_product(sku="PH-1", category_id=phones["id"])

    body = client.get("/products", params={"category_id": phones["id"]}).json()

    assert body["total"] == 1
    assert body["items"][0]["sku"] == "PH-1"


def test_search_is_case_insensitive_and_treats_wildcards_literally(
    client: TestClient,
    create_product,
):
    create_product(sku="A", name="Laptop Pro")
    create_product(sku="B", name="Gaming Mouse")
    create_product(sku="C", name="Charger 100% fast")

    def search(q: str) -> list[str]:
        return [p["sku"] for p in client.get("/products", params={"q": q}).json()["items"]]

    assert search("laptop") == ["A"]
    assert search("%") == ["C"]
    assert search("_") == []


def test_list_hides_inactive_products(client: TestClient, create_product):
    create_product(sku="ON")
    create_product(sku="OFF", is_active=False)

    body = client.get("/products").json()

    assert body["total"] == 1
    assert [p["sku"] for p in body["items"]] == ["ON"]


def test_admin_can_list_inactive_products(
    client: TestClient,
    create_product,
    admin_headers: dict,
    customer_headers: dict,
):
    create_product(sku="ON")
    create_product(sku="OFF", is_active=False)
    params = {"include_inactive": True}

    assert client.get("/products", params=params, headers=admin_headers).json()["total"] == 2
    assert client.get("/products", params=params, headers=customer_headers).status_code == 403
    assert client.get("/products", params=params).status_code == 403


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 101}, {"offset": -1}])
def test_invalid_paging_returns_422(client: TestClient, params: dict):
    assert client.get("/products", params=params).status_code == 422


# --- update ---------------------------------------------------------------------------------


def test_update_product(client: TestClient, create_product, admin_headers: dict):
    product = create_product(description="old")

    response = client.patch(
        f"/products/{product['id']}",
        json={"price": "999.50", "description": None},
        headers=admin_headers,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["price"] == "999.50"
    assert body["description"] is None
    assert body["name"] == product["name"]


def test_deactivate_and_reactivate(client: TestClient, create_product, admin_headers: dict):
    product = create_product()
    path = f"/products/{product['id']}"

    client.patch(path, json={"is_active": False}, headers=admin_headers)
    assert client.get(path).status_code == 404

    client.patch(path, json={"is_active": True}, headers=admin_headers)
    assert client.get(path).status_code == 200


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param({"sku": "NEW-1"}, id="sku-not-editable"),
        pytest.param({"name": None}, id="null-name"),
        pytest.param({"price": None}, id="null-price"),
        pytest.param({"category_id": None}, id="null-category"),
        pytest.param({"is_active": None}, id="null-is-active"),
    ],
)
def test_invalid_update_returns_422(
    client: TestClient,
    create_product,
    admin_headers: dict,
    payload: dict,
):
    product = create_product()

    response = client.patch(f"/products/{product['id']}", json=payload, headers=admin_headers)

    assert response.status_code == 422


def test_update_to_unknown_category_returns_422(
    client: TestClient,
    create_product,
    admin_headers: dict,
):
    product = create_product()

    response = client.patch(
        f"/products/{product['id']}",
        json={"category_id": UNKNOWN_ID},
        headers=admin_headers,
    )

    assert response.status_code == 422


def test_update_unknown_product_returns_404(client: TestClient, admin_headers: dict):
    response = client.patch(f"/products/{UNKNOWN_ID}", json={}, headers=admin_headers)

    assert response.status_code == 404


@pytest.mark.parametrize(
    ("method", "path"),
    [("POST", "/products"), ("PATCH", f"/products/{UNKNOWN_ID}")],
)
def test_writes_need_admin(client: TestClient, customer_headers: dict, method: str, path: str):
    assert client.request(method, path, json={}).status_code == 401
    assert client.request(method, path, json={}, headers=customer_headers).status_code == 403


def test_list_by_ids_returns_only_those_active_products(
    client: TestClient,
    create_product,
):
    wanted = create_product(sku="A")
    hidden = create_product(sku="B", is_active=False)
    create_product(sku="C")

    response = client.get("/products", params={"ids": [wanted["id"], hidden["id"], UNKNOWN_ID]})

    # Inactive and unknown ids are left out rather than failing the whole request.
    assert response.status_code == 200
    assert [p["id"] for p in response.json()["items"]] == [wanted["id"]]


def test_list_by_too_many_ids_returns_422(client: TestClient):
    ids = [f"0190f0f0-0000-7000-8000-{n:012d}" for n in range(101)]

    assert client.get("/products", params={"ids": ids}).status_code == 422
