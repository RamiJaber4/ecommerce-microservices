from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from conftest import TEST_INTERNAL_API_KEY
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from product_catalog_service.cli import main as cli_main
from product_catalog_service.reservations.service import ReservationService

INTERNAL = {"X-Internal-Api-Key": TEST_INTERNAL_API_KEY}
UNKNOWN_ID = "0190f0f0-0000-7000-8000-000000000000"


@pytest.fixture
def make_product(client: TestClient, admin_headers: dict):
    category = client.post(
        "/categories",
        json={"name": "Laptops", "slug": "laptops"},
        headers=admin_headers,
    ).json()
    counter = iter(range(1000))

    def make(stock: int, is_active: bool = True) -> str:
        product = client.post(
            "/products",
            json={
                "sku": f"SKU-{next(counter)}",
                "name": "Product",
                "price": "10.00",
                "category_id": category["id"],
                "is_active": is_active,
            },
            headers=admin_headers,
        ).json()
        if stock:
            client.post(
                f"/products/{product['id']}/inventory/adjustments",
                json={"delta": stock},
                headers=admin_headers,
            )
        return product["id"]

    return make


@pytest.fixture
def stock(client: TestClient, admin_headers: dict):
    def read(product_id: str) -> tuple[int, int]:
        body = client.get(f"/products/{product_id}/inventory", headers=admin_headers).json()
        return body["quantity_on_hand"], body["quantity_reserved"]

    return read


def reserve(client: TestClient, order_id: str, items: dict[str, int]):
    return client.post(
        "/internal/reservations",
        json={
            "order_id": order_id,
            "items": [{"product_id": p, "quantity": q} for p, q in items.items()],
        },
        headers=INTERNAL,
    )


def settle(client: TestClient, order_id: str, action: str):
    return client.post(f"/internal/reservations/{order_id}/{action}", headers=INTERNAL)


# --- reserve --------------------------------------------------------------------------------


def test_reserve_holds_stock(client: TestClient, make_product, stock):
    laptop, mouse = make_product(10), make_product(5)
    order_id = str(uuid4())

    response = reserve(client, order_id, {laptop: 2, mouse: 5})

    assert response.status_code == 201
    body = response.json()
    assert body["order_id"] == order_id
    assert body["status"] == "reserved"
    assert sorted((i["product_id"], i["quantity"]) for i in body["items"]) == sorted(
        [(laptop, 2), (mouse, 5)]
    )
    expires_in = datetime.fromisoformat(body["expires_at"]) - datetime.now(UTC)
    assert timedelta(minutes=14) < expires_in <= timedelta(minutes=15)
    # Held, not yet removed from the shelf.
    assert stock(laptop) == (10, 2)
    assert stock(mouse) == (5, 5)


def test_repeating_a_reservation_does_not_hold_stock_twice(
    client: TestClient,
    make_product,
    stock,
):
    laptop = make_product(10)
    order_id = str(uuid4())
    first = reserve(client, order_id, {laptop: 3})

    retry = reserve(client, order_id, {laptop: 3})

    assert retry.status_code == 200
    assert retry.json() == first.json()
    assert stock(laptop) == (10, 3)


def test_same_order_with_different_items_returns_409(
    client: TestClient,
    make_product,
    stock,
):
    laptop = make_product(10)
    order_id = str(uuid4())
    reserve(client, order_id, {laptop: 3})

    response = reserve(client, order_id, {laptop: 4})

    assert response.status_code == 409
    assert stock(laptop) == (10, 3)


def test_reservation_is_all_or_nothing(client: TestClient, make_product, stock):
    laptop, mouse = make_product(10), make_product(1)
    order_id = str(uuid4())

    response = reserve(client, order_id, {laptop: 2, mouse: 2})

    assert response.status_code == 409
    assert response.json()["detail"] == {
        "message": "Not enough stock available",
        "product_id": mouse,
    }
    # Nothing was held for the laptop either, and no reservation was recorded.
    assert stock(laptop) == (10, 0)
    assert client.get(f"/internal/reservations/{order_id}", headers=INTERNAL).status_code == 404


def test_failed_reservation_can_be_retried_after_restock(
    client: TestClient,
    make_product,
    admin_headers: dict,
):
    laptop = make_product(1)
    order_id = str(uuid4())
    assert reserve(client, order_id, {laptop: 2}).status_code == 409

    client.post(
        f"/products/{laptop}/inventory/adjustments",
        json={"delta": 1},
        headers=admin_headers,
    )

    assert reserve(client, order_id, {laptop: 2}).status_code == 201


def test_unknown_or_inactive_product_returns_422(client: TestClient, make_product):
    hidden = make_product(10, is_active=False)

    for product_id in [UNKNOWN_ID, hidden]:
        response = reserve(client, str(uuid4()), {product_id: 1})

        assert response.status_code == 422
        assert response.json()["detail"]["product_id"] == product_id


@pytest.mark.parametrize(
    "items",
    [
        pytest.param([], id="no-items"),
        pytest.param([{"product_id": UNKNOWN_ID, "quantity": 0}], id="zero-quantity"),
        pytest.param([{"product_id": UNKNOWN_ID, "quantity": 10_001}], id="huge-quantity"),
        pytest.param(
            [{"product_id": UNKNOWN_ID, "quantity": 1}, {"product_id": UNKNOWN_ID, "quantity": 2}],
            id="duplicate-product",
        ),
    ],
)
def test_invalid_reservation_returns_422(client: TestClient, items: list):
    response = client.post(
        "/internal/reservations",
        json={"order_id": str(uuid4()), "items": items},
        headers=INTERNAL,
    )

    assert response.status_code == 422


# --- release / commit -----------------------------------------------------------------------


def test_release_gives_stock_back_and_is_idempotent(
    client: TestClient,
    make_product,
    stock,
):
    laptop = make_product(10)
    order_id = str(uuid4())
    reserve(client, order_id, {laptop: 4})

    first = settle(client, order_id, "release")
    again = settle(client, order_id, "release")

    assert first.status_code == again.status_code == 200
    assert first.json()["status"] == "released"
    assert stock(laptop) == (10, 0)


def test_commit_removes_stock_records_the_sale_and_is_idempotent(
    client: TestClient,
    make_product,
    stock,
    admin_headers: dict,
):
    laptop = make_product(10)
    order_id = str(uuid4())
    reserve(client, order_id, {laptop: 4})

    first = settle(client, order_id, "commit")
    again = settle(client, order_id, "commit")

    assert first.status_code == again.status_code == 200
    assert first.json()["status"] == "committed"
    assert stock(laptop) == (6, 0)
    sale = client.get(f"/products/{laptop}/inventory/movements", headers=admin_headers).json()[0]
    assert (sale["kind"], sale["delta"], sale["quantity_on_hand_after"]) == ("sale", -4, 6)
    assert sale["note"] == f"order {order_id}"


@pytest.mark.parametrize(
    ("first", "then"),
    [("commit", "release"), ("release", "commit")],
)
def test_settled_reservation_cannot_go_the_other_way(
    client: TestClient,
    make_product,
    stock,
    first: str,
    then: str,
):
    laptop = make_product(10)
    order_id = str(uuid4())
    reserve(client, order_id, {laptop: 4})
    settle(client, order_id, first)
    before = stock(laptop)

    response = settle(client, order_id, then)

    assert response.status_code == 409
    assert stock(laptop) == before


@pytest.mark.parametrize("action", ["release", "commit"])
def test_settling_unknown_order_returns_404(client: TestClient, action: str):
    assert settle(client, UNKNOWN_ID, action).status_code == 404
    assert client.get(f"/internal/reservations/{UNKNOWN_ID}", headers=INTERNAL).status_code == 404


def test_released_stock_can_be_reserved_again(client: TestClient, make_product):
    laptop = make_product(1)
    first = str(uuid4())
    reserve(client, first, {laptop: 1})
    assert reserve(client, str(uuid4()), {laptop: 1}).status_code == 409

    settle(client, first, "release")

    assert reserve(client, str(uuid4()), {laptop: 1}).status_code == 201


# --- expiry ---------------------------------------------------------------------------------


def test_expired_reservations_are_released(
    client: TestClient,
    make_product,
    stock,
    session_factory: sessionmaker[Session],
):
    laptop = make_product(10)
    expiring, fresh = str(uuid4()), str(uuid4())
    reserve(client, expiring, {laptop: 3})
    reserve(client, fresh, {laptop: 2})
    later = datetime.now(UTC) + timedelta(minutes=16)

    with session_factory() as session:
        # Both expire 15 minutes after creation, so both are past due "16 minutes from now".
        assert ReservationService(session).release_expired(now=later) == 2

    assert stock(laptop) == (10, 0)
    # A payment that completes after the hold expired cannot take the stock any more.
    assert settle(client, expiring, "commit").status_code == 409


def test_unexpired_and_settled_reservations_are_left_alone(
    client: TestClient,
    make_product,
    stock,
    session_factory: sessionmaker[Session],
):
    laptop = make_product(10)
    committed = str(uuid4())
    reserve(client, committed, {laptop: 3})
    settle(client, committed, "commit")
    reserve(client, str(uuid4()), {laptop: 2})

    with session_factory() as session:
        assert ReservationService(session).release_expired() == 0

    assert stock(laptop) == (7, 2)


def test_cli_releases_expired_reservations(
    client: TestClient,
    make_product,
    stock,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    laptop = make_product(10)
    reserve(client, str(uuid4()), {laptop: 3})

    real_now = datetime.now

    class _Later(datetime):
        # The sweep sees a clock just past the 15-minute hold.
        @classmethod
        def now(cls, tz=None):
            return real_now(tz) + timedelta(minutes=16)

    monkeypatch.setattr("product_catalog_service.reservations.service.datetime", _Later)

    assert cli_main(["release-expired-reservations"]) == 0
    assert "Released 1 expired reservation(s)" in capsys.readouterr().out
    assert stock(laptop) == (10, 0)


# --- auth -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "headers",
    [
        pytest.param({}, id="no-key"),
        pytest.param({"X-Internal-Api-Key": "wrong-key-of-a-reasonable-length-1234"}, id="wrong"),
    ],
)
def test_internal_endpoints_need_the_api_key(client: TestClient, headers: dict):
    path = f"/internal/reservations/{UNKNOWN_ID}"

    assert client.get(path, headers=headers).status_code == 401
    assert client.post(f"{path}/commit", headers=headers).status_code == 401


def test_admin_user_token_is_not_an_internal_credential(client: TestClient, admin_headers: dict):
    response = client.get(f"/internal/reservations/{UNKNOWN_ID}", headers=admin_headers)

    assert response.status_code == 401


# --- concurrency ----------------------------------------------------------------------------


def run_in_parallel(calls: list, workers: int = 10) -> list:
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(lambda call: call(), calls))


def test_concurrent_orders_never_oversell(client: TestClient, make_product, stock):
    laptop = make_product(5)

    responses = run_in_parallel(
        [lambda: reserve(client, str(uuid4()), {laptop: 1}) for _ in range(20)]
    )

    statuses = [response.status_code for response in responses]
    assert statuses.count(201) == 5
    assert statuses.count(409) == 15
    assert stock(laptop) == (5, 5)


def test_concurrent_retries_of_one_order_hold_stock_once(
    client: TestClient,
    make_product,
    stock,
):
    laptop = make_product(10)
    order_id = str(uuid4())

    responses = run_in_parallel([lambda: reserve(client, order_id, {laptop: 3}) for _ in range(10)])

    statuses = [response.status_code for response in responses]
    assert statuses.count(201) == 1
    assert statuses.count(200) == 9
    assert stock(laptop) == (10, 3)


def test_orders_sharing_products_in_any_order_do_not_deadlock(
    client: TestClient,
    make_product,
    stock,
):
    first, second = make_product(100), make_product(100)

    # Half the orders list the products one way round, half the other way.
    calls = [
        (lambda items: lambda: reserve(client, str(uuid4()), items))(
            {first: 1, second: 1} if n % 2 else {second: 1, first: 1}
        )
        for n in range(20)
    ]
    responses = run_in_parallel(calls)

    assert [response.status_code for response in responses] == [201] * 20
    assert stock(first) == stock(second) == (100, 20)


def test_concurrent_commit_and_release_settle_exactly_once(
    client: TestClient,
    make_product,
    stock,
):
    laptop = make_product(10)
    order_id = str(uuid4())
    reserve(client, order_id, {laptop: 4})

    responses = run_in_parallel(
        [lambda: settle(client, order_id, "commit"), lambda: settle(client, order_id, "release")]
        * 5
    )

    final = client.get(f"/internal/reservations/{order_id}", headers=INTERNAL).json()["status"]
    winner = "commit" if final == "committed" else "release"
    for response, action in zip(responses, ["commit", "release"] * 5, strict=True):
        assert response.status_code == (200 if action == winner else 409)
    assert stock(laptop) == ((6, 0) if final == "committed" else (10, 0))


def test_cli_loop_survives_a_failed_sweep(monkeypatch: pytest.MonkeyPatch):
    import product_catalog_service.cli as cli

    outcomes = iter([RuntimeError("database is down"), 2])

    def sweep() -> int:
        outcome = next(outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    class Stop(Exception):
        pass

    sleeps = []

    def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) == 2:
            raise Stop()

    monkeypatch.setattr(cli, "release_expired_reservations", sweep)
    monkeypatch.setattr(cli.time, "sleep", fake_sleep)

    with pytest.raises(Stop):
        cli.main(["release-expired-reservations", "--every", "60"])

    # The failure did not end the loop: it slept and swept again.
    assert sleeps == [60, 60]
