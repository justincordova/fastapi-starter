import asyncio
import uuid
from typing import Any

import pytest
from fastapi import FastAPI
from httpx2 import AsyncClient

from app.core.database import SessionDep
from app.modules.example import service
from app.modules.example.dependencies import find_example
from app.modules.example.models import Example

URL = "/api/example"


async def create(client: AsyncClient, name: str = "Alice", **fields: Any) -> dict[str, Any]:
    body = {"name": name, "email": f"{name.lower()}@example.com", **fields}
    response = await client.post(URL, json=body)
    assert response.status_code == 201
    data: dict[str, Any] = response.json()["data"]
    return data


async def test_list_is_empty_at_first(client: AsyncClient) -> None:
    response = await client.get(URL)
    assert response.status_code == 200
    assert response.json() == {"success": True, "data": [], "count": 0}


async def test_list_pages_oldest_first_and_counts_everything(client: AsyncClient) -> None:
    for name in ("Ann", "Bob", "Cat"):
        await create(client, name)
    body = (await client.get(URL, params={"limit": 2, "offset": 1})).json()
    assert [row["name"] for row in body["data"]] == ["Bob", "Cat"]
    assert body["count"] == 3


async def test_created_example_can_be_fetched(client: AsyncClient) -> None:
    created = await create(client, "  Alice ", email="Alice@Example.com", age=30)
    assert (created["name"], created["email"], created["age"]) == ("Alice", "alice@example.com", 30)

    fetched = await client.get(f"{URL}/{created['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["data"] == created


async def test_update_changes_only_the_fields_sent(client: AsyncClient) -> None:
    created = await create(client, age=40)
    renamed = await client.patch(f"{URL}/{created['id']}", json={"name": "Alicia"})
    assert renamed.status_code == 200
    data = renamed.json()["data"]
    assert (data["name"], data["age"]) == ("Alicia", 40)
    assert data["updated_at"] > created["updated_at"]

    cleared = await client.patch(f"{URL}/{created['id']}", json={"age": None})
    assert cleared.json()["data"]["age"] is None


async def test_deleted_example_is_gone(client: AsyncClient) -> None:
    created = await create(client)
    deleted = await client.delete(f"{URL}/{created['id']}")
    assert deleted.status_code == 200
    assert deleted.json() == {"success": True, "message": "Example deleted successfully"}
    assert (await client.get(f"{URL}/{created['id']}")).status_code == 404


@pytest.mark.parametrize("method", ["GET", "PATCH", "DELETE"])
async def test_unknown_id_returns_404(client: AsyncClient, method: str) -> None:
    missing = uuid.uuid4()
    body = {"name": "Nobody"} if method == "PATCH" else None
    response = await client.request(method, f"{URL}/{missing}", json=body)
    assert response.status_code == 404
    assert response.json()["message"] == f"Example with ID {missing} not found"


@pytest.mark.parametrize(
    "body",
    [
        {"email": "a@example.com"},
        {"name": " ", "email": "a@example.com"},
        {"name": "Alice", "email": "not-an-email"},
        {"name": "Alice", "email": "a@example.com", "age": -1},
    ],
)
async def test_create_rejects_invalid_bodies(client: AsyncClient, body: dict[str, Any]) -> None:
    response = await client.post(URL, json=body)
    assert response.status_code == 422
    assert response.json()["error"] == "Validation Error"
    assert response.json()["details"][0].keys() == {"loc", "msg", "type"}


@pytest.mark.parametrize("body", [{}, {"name": None}, {"email": None}])
async def test_update_rejects_invalid_bodies(client: AsyncClient, body: dict[str, Any]) -> None:
    created = await create(client)
    response = await client.patch(f"{URL}/{created['id']}", json=body)
    assert response.status_code == 422


async def test_malformed_id_and_json_return_the_error_envelope(client: AsyncClient) -> None:
    bad_id = await client.get(f"{URL}/abc")
    bad_json = await client.post(
        URL, content="{not json", headers={"Content-Type": "application/json"}
    )
    for response in (bad_id, bad_json):
        assert response.status_code == 422
        assert response.json()["success"] is False


async def test_duplicate_email_returns_409(client: AsyncClient) -> None:
    await create(client, "Alice")
    bob = await create(client, "Bob")
    created = await client.post(URL, json={"name": "Other", "email": "ALICE@example.com"})
    updated = await client.patch(f"{URL}/{bob['id']}", json={"email": "alice@example.com"})
    assert (created.status_code, updated.status_code) == (409, 409)
    assert (await client.get(URL)).json()["count"] == 2


async def test_simultaneous_duplicates_create_only_one(client: AsyncClient) -> None:
    body = {"name": "Alice", "email": "alice@example.com"}
    responses = await asyncio.gather(*(client.post(URL, json=body) for _ in range(5)))
    assert sorted(response.status_code for response in responses) == [201, 409, 409, 409, 409]


async def test_update_of_a_row_deleted_meanwhile_returns_409(
    app: FastAPI, client: AsyncClient
) -> None:
    created = await create(client)

    async def find_then_lose(example_id: uuid.UUID, session: SessionDep) -> Example:
        example = await service.get_example(session, example_id)
        async with app.state.database.session() as other:
            await service.delete_example(other, await service.get_example(other, example_id))
            await other.commit()
        return example

    app.dependency_overrides[find_example] = find_then_lose
    response = await client.patch(f"{URL}/{created['id']}", json={"name": "Alicia"})
    assert response.status_code == 409
    assert response.json()["success"] is False


async def test_text_postgres_cannot_store_returns_400(client: AsyncClient) -> None:
    response = await client.post(URL, json={"name": "a\x00b", "email": "a@example.com"})
    assert response.status_code == 400
    assert response.json()["success"] is False
