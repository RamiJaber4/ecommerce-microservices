import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

LAPTOPS = {"name": "Laptops", "slug": "laptops", "description": "Portable computers"}


@pytest.fixture
def category(client: TestClient, admin_headers: dict) -> dict:
    response = client.post("/categories", json=LAPTOPS, headers=admin_headers)
    assert response.status_code == 201
    return response.json()


def test_admin_creates_category(client: TestClient, category: dict):
    assert category["name"] == "Laptops"
    assert category["slug"] == "laptops"
    assert category["description"] == "Portable computers"
    assert category["created_at"]


def test_slug_is_normalized(client: TestClient, admin_headers: dict):
    response = client.post(
        "/categories",
        json={"name": "  Smart Phones ", "slug": " Smart-Phones "},
        headers=admin_headers,
    )

    assert response.status_code == 201
    assert response.json()["name"] == "Smart Phones"
    assert response.json()["slug"] == "smart-phones"


def test_anyone_can_list_and_read_categories(client: TestClient, category: dict):
    listed = client.get("/categories")
    read = client.get(f"/categories/{category['id']}")

    assert listed.status_code == 200
    assert listed.json() == [category]
    assert read.json() == category


def test_categories_are_listed_by_name(client: TestClient, admin_headers: dict):
    for name in ["Phones", "Audio", "Laptops"]:
        client.post("/categories", json={"name": name, "slug": name.lower()}, headers=admin_headers)

    assert [c["name"] for c in client.get("/categories").json()] == ["Audio", "Laptops", "Phones"]


def test_duplicate_slug_returns_409(client: TestClient, category: dict, admin_headers: dict):
    response = client.post(
        "/categories",
        json={"name": "Other", "slug": "LAPTOPS"},
        headers=admin_headers,
    )

    assert response.status_code == 409
    assert response.json() == {"detail": "A category with this slug already exists"}


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param({"name": "", "slug": "x"}, id="empty-name"),
        pytest.param({"name": "X", "slug": "two words"}, id="slug-with-space"),
        pytest.param({"name": "X", "slug": "-leading"}, id="slug-leading-hyphen"),
        pytest.param({"name": "X", "slug": "a--b"}, id="slug-double-hyphen"),
        pytest.param({"name": "X", "slug": "لابتوب"}, id="slug-not-ascii"),
        pytest.param({"name": "X"}, id="missing-slug"),
        pytest.param({"name": "X", "slug": "x", "id": "abc"}, id="unknown-field"),
    ],
)
def test_invalid_category_returns_422(client: TestClient, admin_headers: dict, payload: dict):
    assert client.post("/categories", json=payload, headers=admin_headers).status_code == 422


def test_update_category(client: TestClient, category: dict, admin_headers: dict):
    response = client.patch(
        f"/categories/{category['id']}",
        json={"name": "Notebooks", "description": None},
        headers=admin_headers,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "Notebooks"
    assert body["slug"] == "laptops"  # omitted, so unchanged
    assert body["description"] is None  # explicit null clears it


@pytest.mark.parametrize("field", ["name", "slug"])
def test_required_field_cannot_be_nulled(
    client: TestClient,
    category: dict,
    admin_headers: dict,
    field: str,
):
    response = client.patch(
        f"/categories/{category['id']}",
        json={field: None},
        headers=admin_headers,
    )

    assert response.status_code == 422


def test_update_to_taken_slug_returns_409(client: TestClient, category: dict, admin_headers: dict):
    other = client.post(
        "/categories",
        json={"name": "Phones", "slug": "phones"},
        headers=admin_headers,
    ).json()

    response = client.patch(
        f"/categories/{other['id']}",
        json={"slug": "laptops"},
        headers=admin_headers,
    )

    assert response.status_code == 409


def test_delete_empty_category(client: TestClient, category: dict, admin_headers: dict):
    response = client.delete(f"/categories/{category['id']}", headers=admin_headers)

    assert response.status_code == 204
    assert client.get(f"/categories/{category['id']}").status_code == 404


def test_category_with_products_cannot_be_deleted(
    client: TestClient,
    category: dict,
    admin_headers: dict,
    engine: Engine,
):
    client.post(
        "/products",
        json={"sku": "LP-1", "name": "Laptop", "price": "999.00", "category_id": category["id"]},
        headers=admin_headers,
    )

    response = client.delete(f"/categories/{category['id']}", headers=admin_headers)

    assert response.status_code == 409
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM categories")) == 1


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/categories/0190f0f0-0000-7000-8000-000000000000"),
        ("PATCH", "/categories/0190f0f0-0000-7000-8000-000000000000"),
        ("DELETE", "/categories/0190f0f0-0000-7000-8000-000000000000"),
    ],
)
def test_unknown_category_returns_404(
    client: TestClient,
    admin_headers: dict,
    method: str,
    path: str,
):
    assert client.request(method, path, json={}, headers=admin_headers).status_code == 404


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/categories"),
        ("PATCH", "/categories/0190f0f0-0000-7000-8000-000000000000"),
        ("DELETE", "/categories/0190f0f0-0000-7000-8000-000000000000"),
    ],
)
def test_writes_need_admin(
    client: TestClient,
    customer_headers: dict,
    method: str,
    path: str,
):
    assert client.request(method, path, json=LAPTOPS).status_code == 401
    assert client.request(method, path, json=LAPTOPS, headers=customer_headers).status_code == 403
