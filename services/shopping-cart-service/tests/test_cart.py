from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import httpx2
import pytest
from conftest import FakeCatalog, bearer, make_token
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from shopping_cart_service.cart.service import MAX_DISTINCT_ITEMS


def put(client: TestClient, headers: dict, product_id: str, quantity: int):
    return client.put(f"/cart/items/{product_id}", json={"quantity": quantity}, headers=headers)


def get_cart(client: TestClient, headers: dict) -> dict:
    response = client.get("/cart", headers=headers)
    assert response.status_code == 200
    return response.json()


# --- reading --------------------------------------------------------------------------------


def test_new_user_has_an_empty_cart(client: TestClient, user_headers: dict, engine: Engine):
    assert get_cart(client, user_headers) == {
        "items": [],
        "total_quantity": 0,
        "subtotal": "0.00",
        "pricing_complete": True,
    }
    # Reading does not create a cart row; the first write does.
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM carts")) == 0


def test_cart_is_priced_with_current_catalog_data(
    client: TestClient,
    user_headers: dict,
    fake_catalog: FakeCatalog,
):
    laptop = fake_catalog.add("Laptop", "999.90")
    mouse = fake_catalog.add("Mouse", "19.99")
    put(client, user_headers, laptop, 1)
    put(client, user_headers, mouse, 3)

    # The catalog changes the price after the item was added; the cart shows the new one.
    fake_catalog.products[laptop]["price"] = "949.90"
    cart = get_cart(client, user_headers)

    assert [(line["product"]["name"], line["quantity"]) for line in cart["items"]] == [
        ("Laptop", 1),
        ("Mouse", 3),
    ]
    assert [line["line_total"] for line in cart["items"]] == ["949.90", "59.97"]
    assert Decimal(cart["subtotal"]) == Decimal("1009.87")
    assert cart["total_quantity"] == 4
    assert cart["pricing_complete"] is True


def test_whole_cart_is_priced_in_one_catalog_request(
    client: TestClient,
    user_headers: dict,
    fake_catalog: FakeCatalog,
):
    for _ in range(5):
        put(client, user_headers, fake_catalog.add(), 1)
    fake_catalog.requests.clear()

    get_cart(client, user_headers)

    assert len(fake_catalog.requests) == 1


def test_product_that_stopped_being_sold_is_flagged(
    client: TestClient,
    user_headers: dict,
    fake_catalog: FakeCatalog,
):
    laptop, mouse = fake_catalog.add("Laptop", "10.00"), fake_catalog.add("Mouse", "5.00")
    put(client, user_headers, laptop, 1)
    put(client, user_headers, mouse, 1)

    fake_catalog.products[mouse]["is_active"] = False
    cart = get_cart(client, user_headers)

    by_id = {line["product_id"]: line for line in cart["items"]}
    assert by_id[laptop]["available"] is True
    assert by_id[mouse]["available"] is False
    assert by_id[mouse]["product"] is None
    assert by_id[mouse]["line_total"] is None
    # The line stays (the user decides what to do), but is not counted in the subtotal.
    assert cart["subtotal"] == "10.00"
    assert cart["pricing_complete"] is False


@pytest.mark.parametrize(
    "failure",
    [
        pytest.param(httpx2.ConnectError("connection refused"), id="down"),
        pytest.param(httpx2.ReadTimeout("too slow"), id="timeout"),
        pytest.param(500, id="server-error"),
    ],
)
def test_cart_is_still_shown_when_the_catalog_fails(
    client: TestClient,
    user_headers: dict,
    fake_catalog: FakeCatalog,
    failure,
):
    laptop = fake_catalog.add()
    put(client, user_headers, laptop, 2)

    fake_catalog.failure = failure
    cart = get_cart(client, user_headers)

    # Degraded, not broken: the lines are there, the prices are not.
    assert [(line["product_id"], line["quantity"]) for line in cart["items"]] == [(laptop, 2)]
    assert cart["items"][0]["available"] is None
    assert cart["items"][0]["product"] is None
    assert cart["subtotal"] == "0.00"
    assert cart["pricing_complete"] is False


# --- writing --------------------------------------------------------------------------------


def test_put_sets_the_quantity_and_is_idempotent(
    client: TestClient,
    user_headers: dict,
    fake_catalog: FakeCatalog,
):
    laptop = fake_catalog.add()

    first = put(client, user_headers, laptop, 2)
    retry = put(client, user_headers, laptop, 2)

    assert first.status_code == retry.status_code == 200
    # A retried request leaves 2, not 4.
    assert retry.json()["items"][0]["quantity"] == 2

    changed = put(client, user_headers, laptop, 5)
    assert changed.json()["items"][0]["quantity"] == 5
    assert len(changed.json()["items"]) == 1


def test_items_keep_the_order_they_were_added_in(
    client: TestClient,
    user_headers: dict,
    fake_catalog: FakeCatalog,
):
    ids = [fake_catalog.add(f"P{n}") for n in range(3)]
    for product_id in ids:
        put(client, user_headers, product_id, 1)
    # Changing a quantity does not move the line.
    put(client, user_headers, ids[0], 9)

    assert [line["product_id"] for line in get_cart(client, user_headers)["items"]] == ids


@pytest.mark.parametrize("kind", ["unknown", "inactive"])
def test_cannot_add_a_product_that_is_not_for_sale(
    client: TestClient,
    user_headers: dict,
    fake_catalog: FakeCatalog,
    kind: str,
):
    if kind == "unknown":
        product_id = "0190f0f0-0000-7000-8000-000000000000"
    else:
        product_id = fake_catalog.add(active=False)

    response = put(client, user_headers, product_id, 1)

    assert response.status_code == 422
    assert get_cart(client, user_headers)["items"] == []


def test_cannot_add_while_the_catalog_is_down(
    client: TestClient,
    user_headers: dict,
    fake_catalog: FakeCatalog,
):
    laptop = fake_catalog.add()
    fake_catalog.failure = httpx2.ConnectError("connection refused")

    response = put(client, user_headers, laptop, 1)

    # It cannot check the product, so it does not accept it.
    assert response.status_code == 503


@pytest.mark.parametrize(
    "body",
    [{"quantity": 0}, {"quantity": 101}, {"quantity": 1.5}, {}, {"quantity": 1, "price": "1"}],
)
def test_invalid_quantity_returns_422(
    client: TestClient,
    user_headers: dict,
    fake_catalog: FakeCatalog,
    body: dict,
):
    response = client.put(f"/cart/items/{fake_catalog.add()}", json=body, headers=user_headers)

    assert response.status_code == 422


def test_remove_item_is_idempotent(
    client: TestClient,
    user_headers: dict,
    fake_catalog: FakeCatalog,
):
    laptop, mouse = fake_catalog.add(), fake_catalog.add()
    put(client, user_headers, laptop, 1)
    put(client, user_headers, mouse, 1)

    first = client.delete(f"/cart/items/{laptop}", headers=user_headers)
    again = client.delete(f"/cart/items/{laptop}", headers=user_headers)

    assert first.status_code == again.status_code == 204
    assert [line["product_id"] for line in get_cart(client, user_headers)["items"]] == [mouse]


def test_removing_from_a_cart_that_does_not_exist_is_fine(client: TestClient, user_headers: dict):
    response = client.delete(
        "/cart/items/0190f0f0-0000-7000-8000-000000000000", headers=user_headers
    )

    assert response.status_code == 204


def test_clear_cart(client: TestClient, user_headers: dict, fake_catalog: FakeCatalog):
    put(client, user_headers, fake_catalog.add(), 1)
    put(client, user_headers, fake_catalog.add(), 1)

    assert client.delete("/cart", headers=user_headers).status_code == 204
    assert client.delete("/cart", headers=user_headers).status_code == 204
    assert get_cart(client, user_headers)["items"] == []


def test_cart_has_a_limit_on_distinct_products(
    client: TestClient,
    user_headers: dict,
    fake_catalog: FakeCatalog,
):
    ids = [fake_catalog.add() for _ in range(MAX_DISTINCT_ITEMS + 1)]
    for product_id in ids[:-1]:
        assert put(client, user_headers, product_id, 1).status_code == 200

    response = put(client, user_headers, ids[-1], 1)

    assert response.status_code == 409
    # Changing the quantity of a line that is already there is still allowed.
    assert put(client, user_headers, ids[0], 2).status_code == 200


# --- isolation, auth and concurrency --------------------------------------------------------


def test_each_user_sees_only_their_own_cart(client: TestClient, fake_catalog: FakeCatalog):
    alice = bearer(make_token(sub="0190f0f0-0000-7000-8000-00000000a11c"))
    bob = bearer(make_token(sub="0190f0f0-0000-7000-8000-000000000b0b"))
    laptop = fake_catalog.add()

    put(client, alice, laptop, 3)

    assert get_cart(client, bob)["items"] == []
    assert get_cart(client, alice)["items"][0]["quantity"] == 3


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/cart"),
        ("DELETE", "/cart"),
        ("PUT", "/cart/items/0190f0f0-0000-7000-8000-000000000000"),
        ("DELETE", "/cart/items/0190f0f0-0000-7000-8000-000000000000"),
    ],
)
def test_cart_needs_a_token(client: TestClient, method: str, path: str):
    assert client.request(method, path, json={"quantity": 1}).status_code == 401
    bad = {"Authorization": "Bearer not-a-jwt"}
    assert client.request(method, path, json={"quantity": 1}, headers=bad).status_code == 401


def test_concurrent_first_writes_create_one_cart(
    client: TestClient,
    user_headers: dict,
    fake_catalog: FakeCatalog,
    engine: Engine,
):
    ids = [fake_catalog.add() for _ in range(10)]

    with ThreadPoolExecutor(max_workers=10) as pool:
        responses = list(pool.map(lambda pid: put(client, user_headers, pid, 1), ids))

    assert [response.status_code for response in responses] == [200] * 10
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM carts")) == 1
        assert connection.scalar(text("SELECT count(*) FROM cart_items")) == 10


def test_concurrent_adds_cannot_exceed_the_limit(
    client: TestClient,
    user_headers: dict,
    fake_catalog: FakeCatalog,
):
    for _ in range(MAX_DISTINCT_ITEMS - 2):
        put(client, user_headers, fake_catalog.add(), 1)
    extra = [fake_catalog.add() for _ in range(10)]

    with ThreadPoolExecutor(max_workers=10) as pool:
        responses = list(pool.map(lambda pid: put(client, user_headers, pid, 1), extra))

    statuses = [response.status_code for response in responses]
    assert statuses.count(200) == 2
    assert statuses.count(409) == 8
    assert len(get_cart(client, user_headers)["items"]) == MAX_DISTINCT_ITEMS


def test_products_the_cart_did_not_ask_for_are_ignored(
    client: TestClient,
    user_headers: dict,
    fake_catalog: FakeCatalog,
):
    laptop = fake_catalog.add("Laptop")
    put(client, user_headers, laptop, 1)
    stranger = fake_catalog.add("Not in the cart")

    # A catalog that ignores the ids filter returns other products too.
    def ignore_ids(request: httpx2.Request) -> httpx2.Response:
        items = [fake_catalog.products[stranger], fake_catalog.products[laptop]]
        return httpx2.Response(200, json={"items": items})

    fake_catalog.handle = ignore_ids
    cart = get_cart(client, user_headers)

    assert [line["product"]["name"] for line in cart["items"]] == ["Laptop"]
