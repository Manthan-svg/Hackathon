import httpx
import pytest

from app.main import app
from app.models import ErrorResponse, FindRequest

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as session:
        yield session


URL = "https://docs.example.com/api"
VALID = {
    "/inspect": {"url": URL, "query": "upload limits"},
    "/open": {"url": URL, "slice_id": "i83bc_s003"},
}


@pytest.mark.parametrize("path, payload", [
    ("/find", {"query": "  "}),
    ("/find", {"query": "a" * 501}),
    ("/find", {"query": "limits", "role": "unknown"}),
    ("/find", {"query": "limits", "freshness": "decade"}),
    ("/inspect", {"url": "file:///test", "query": "limits"}),
    ("/inspect", {"url": URL}),
    ("/open", {"url": URL, "slice_id": "p7f2a_s003"}),
    ("/open", {"url": URL}),
    ("/open", {**VALID["/open"], "query": "limits"}),
])
async def test_invalid_request(client, path, payload):
    response = await client.post(path, json=payload)
    assert response.status_code == 422
    assert ErrorResponse.model_validate(response.json()).error.code == "VALIDATION_ERROR"


def test_find_defaults():
    request = FindRequest(query=" limits ")
    assert (request.query, request.role, request.freshness) == ("limits", "general", "any")


async def test_documentation(client):
    assert (await client.get("/docs")).status_code == 200
    schema = (await client.get("/openapi.json")).json()
    assert set(schema["paths"]) == set(VALID) | {"/find"}
    for route in schema["paths"].values():
        assert set(route) == {"post"}
        assert {"200", "422"} <= route["post"]["responses"].keys()
        assert "501" not in route["post"]["responses"]
