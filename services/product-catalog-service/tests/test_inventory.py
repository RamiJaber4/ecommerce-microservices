from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import bearer, make_token
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

UNKNOWN_ID = "0190f0f0-0000-7000-8000-000000000000"
ADMIN_ID = "0190f0f0-0000-7000-8000-0000000000ad"


@pytest.fixture
def admin_headers() -> dict[str, str]:
    # Overrides the conftest fixture to pin the admin id recorded in movements.
    return bearer(make_token("admin", sub=ADMIN_ID))


@pytest.fixture
def product_id(client: TestClient, admin_headers: dict) -> str:
    category = client.post(
        "/categories",
        json={"name": "Laptops", "slug": "laptops"},
        headers=admin_headers,
    ).json()
    product = client.post(
        "/products",
        json={"sku": "LP-1", "name": "Laptop", "price": "999.00", "category_id": category["id"]},
        headers=admin_headers,
    ).json()
    return product["id"]


def inventory_path(product_id: str) -> str:
    return f"/products/{product_id}/inventory"


def adjust(client: TestClient, headers: dict, product_id: str, delta: int, note: str | None = None):
    return client.post(
        f"{inventory_path(product_id)}/adjustments",
        json={"delta": delta, "note": note},
        headers=headers,
    )


def set_reserved(engine: Engine, product_id: str, reserved: int) -> None:
    # Reservations arrive in the next PR; until then, set the column directly.
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE inventory_items SET quantity_reserved = :r WHERE product_id = :p"),
            {"r": reserved, "p": product_id},
        )


def test_new_product_starts_with_empty_stock(
    client: TestClient,
    admin_headers: dict,
    product_id: str,
):
    response = client.get(inventory_path(product_id), headers=admin_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["product_id"] == product_id
    assert (body["quantity_on_hand"], body["quantity_reserved"], body["quantity_available"]) == (
        0,
        0,
        0,
    )


def test_adjustments_change_stock_and_are_recorded(
    client: TestClient,
    admin_headers: dict,
    product_id: str,
):
    assert (
        adjust(client, admin_headers, product_id, 10, "delivery #1").json()["quantity_on_hand"]
        == 10
    )
    response = adjust(client, admin_headers, product_id, -3, "damaged")

    assert response.status_code == 200
    assert response.json()["quantity_on_hand"] == 7

    movements = client.get(f"{inventory_path(product_id)}/movements", headers=admin_headers).json()
    assert [(m["delta"], m["quantity_on_hand_after"], m["note"]) for m in movements] == [
        (-3, 7, "damaged"),
        (10, 10, "delivery #1"),
    ]
    assert {m["kind"] for m in movements} == {"adjustment"}
    assert {m["created_by"] for m in movements} == {ADMIN_ID}


def test_stock_cannot_go_negative(
    client: TestClient,
    admin_headers: dict,
    product_id: str,
):
    adjust(client, admin_headers, product_id, 2)

    response = adjust(client, admin_headers, product_id, -3)

    assert response.status_code == 409
    assert (
        client.get(inventory_path(product_id), headers=admin_headers).json()["quantity_on_hand"]
        == 2
    )
    # The rejected adjustment left no movement behind.
    movements = client.get(f"{inventory_path(product_id)}/movements", headers=admin_headers)
    assert len(movements.json()) == 1


def test_stock_cannot_drop_below_reserved(
    client: TestClient,
    admin_headers: dict,
    product_id: str,
    engine: Engine,
):
    adjust(client, admin_headers, product_id, 10)
    set_reserved(engine, product_id, 6)

    assert adjust(client, admin_headers, product_id, -5).status_code == 409
    response = adjust(client, admin_headers, product_id, -4)

    assert response.status_code == 200
    assert response.json()["quantity_available"] == 0


def test_database_rejects_invalid_stock_directly(engine: Engine, product_id: str):
    # The CHECK constraints guard the invariants even for writes that bypass the API.
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(
            text("UPDATE inventory_items SET quantity_reserved = 1 WHERE product_id = :p"),
            {"p": product_id},
        )


def test_concurrent_adjustments_are_not_lost(
    client: TestClient,
    admin_headers: dict,
    product_id: str,
):
    # Read-modify-write would lose updates here; the single conditional UPDATE does not.
    with ThreadPoolExecutor(max_workers=10) as pool:
        responses = list(
            pool.map(lambda _: adjust(client, admin_headers, product_id, 1), range(20))
        )

    assert all(response.status_code == 200 for response in responses)
    inventory = client.get(inventory_path(product_id), headers=admin_headers).json()
    assert inventory["quantity_on_hand"] == 20


def test_concurrent_removals_never_oversell(
    client: TestClient,
    admin_headers: dict,
    product_id: str,
):
    adjust(client, admin_headers, product_id, 5)

    with ThreadPoolExecutor(max_workers=10) as pool:
        responses = list(
            pool.map(lambda _: adjust(client, admin_headers, product_id, -1), range(20))
        )

    statuses = sorted(response.status_code for response in responses)
    assert statuses.count(200) == 5
    assert statuses.count(409) == 15
    inventory = client.get(inventory_path(product_id), headers=admin_headers).json()
    assert inventory["quantity_on_hand"] == 0


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param({"delta": 0}, id="zero"),
        pytest.param({"delta": 1_000_001}, id="too-large"),
        pytest.param({"delta": 1.5}, id="fraction"),
        pytest.param({}, id="missing"),
        pytest.param({"delta": 1, "reserved": 5}, id="unknown-field"),
    ],
)
def test_invalid_adjustment_returns_422(
    client: TestClient,
    admin_headers: dict,
    product_id: str,
    payload: dict,
):
    response = client.post(
        f"{inventory_path(product_id)}/adjustments",
        json=payload,
        headers=admin_headers,
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    ("method", "suffix"),
    [("GET", ""), ("POST", "/adjustments"), ("GET", "/movements")],
)
def test_unknown_product_returns_404(
    client: TestClient,
    admin_headers: dict,
    method: str,
    suffix: str,
):
    response = client.request(
        method,
        inventory_path(UNKNOWN_ID) + suffix,
        json={"delta": 1},
        headers=admin_headers,
    )

    assert response.status_code == 404


@pytest.mark.parametrize(
    ("method", "suffix"),
    [("GET", ""), ("POST", "/adjustments"), ("GET", "/movements")],
)
def test_inventory_is_admin_only(
    client: TestClient,
    customer_headers: dict,
    product_id: str,
    method: str,
    suffix: str,
):
    path = inventory_path(product_id) + suffix

    assert client.request(method, path, json={"delta": 1}).status_code == 401
    assert (
        client.request(method, path, json={"delta": 1}, headers=customer_headers).status_code == 403
    )


def test_migration_backfills_stock_rows_for_existing_products(engine: Engine, alembic_config):
    from alembic import command

    command.downgrade(alembic_config, "2fcd07848896")
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO categories (id, name, slug) "
                "VALUES ('0190f0f0-0000-7000-8000-0000000000c1', 'C', 'c');"
                "INSERT INTO products (id, sku, name, price, category_id) "
                "VALUES ('0190f0f0-0000-7000-8000-0000000000a1', 'OLD-1', 'Old', 1, "
                "'0190f0f0-0000-7000-8000-0000000000c1')"
            )
        )

    command.upgrade(alembic_config, "head")

    with engine.connect() as connection:
        row = connection.execute(
            text("SELECT quantity_on_hand, quantity_reserved FROM inventory_items")
        ).one()
    assert tuple(row) == (0, 0)
