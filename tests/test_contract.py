"""Exercise every sync and async operation against the checked-in wire contract."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import quote

import httpx
import pytest

from scripts.generate_resources import OPERATION_PATHS, snake_case
from trackee import AsyncTrackee, Trackee

SPEC = json.loads((Path(__file__).resolve().parents[1] / "openapi.json").read_text())
OPERATIONS = [
    (path, method, operation)
    for path, item in SPEC["paths"].items()
    for method, operation in item.items()
    if method in {"get", "post", "put", "patch", "delete"}
]


def sample(schema):
    if "$ref" in schema:
        value = SPEC
        for part in schema["$ref"][2:].split("/"):
            value = value[part]
        return sample(value)
    if "anyOf" in schema:
        return sample(schema["anyOf"][0])
    if "enum" in schema:
        return schema["enum"][0]
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next(t for t in kind if t != "null")
    if kind == "object":
        return {key: sample(schema["properties"][key]) for key in schema.get("required", [])}
    if kind == "array":
        return [sample(schema["items"]) for _ in range(schema.get("minItems", 0))]
    if kind == "boolean":
        return True
    if kind in {"integer", "number"}:
        return max(1, schema.get("minimum", 0))
    if kind == "string":
        if schema.get("format") == "uuid":
            return "b53c90b9-88f1-4b6f-8031-30c42236416a"
        pattern = schema.get("pattern", "")
        if "{24}" in pattern:
            return "a" * 24
        if "2[0-3]" in pattern and "T" not in pattern:
            return "09:00"
        if "1[0-2]" in pattern:
            return "2026-09"
        if schema.get("format") == "date-time":
            return "2026-09-20T00:00:00Z"
        if schema.get("format") == "date":
            return "2026-09-20"
        return "x" * max(1, schema.get("minLength", 0))
    return None


@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize(
    "path,method,operation", OPERATIONS, ids=[o[2]["operationId"] for o in OPERATIONS]
)
async def test_operation_wire_contract(path, method, operation, asynchronous):
    status, response = next((s, r) for s, r in operation["responses"].items() if s.startswith("2"))
    response_schema = response.get("content", {}).get("application/json", {}).get("schema")
    response_body = sample(response_schema) if response_schema else None
    body_schema = (
        operation.get("requestBody", {})
        .get("content", {})
        .get("application/json", {})
        .get("schema")
    )
    expected_body = sample(body_schema) if body_schema else None
    kwargs = {snake_case(k): v for k, v in (expected_body or {}).items()}
    expected_path = path
    expected_query = {}
    for parameter in operation.get("parameters", []):
        if not parameter.get("required"):
            continue
        value = sample(parameter["schema"])
        kwargs[snake_case(parameter["name"])] = value
        if parameter["in"] == "path":
            expected_path = expected_path.replace(
                "{" + parameter["name"] + "}", quote(str(value), safe="")
            )
        elif parameter["in"] == "query":
            expected_query[parameter["name"]] = str(value)
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(int(status), json=response_body)

    raw = (httpx.AsyncClient if asynchronous else httpx.Client)(
        transport=httpx.MockTransport(handler)
    )
    client = (AsyncTrackee if asynchronous else Trackee)(api_key="test", http_client=raw)
    call = client
    for segment in OPERATION_PATHS[operation["operationId"]]:
        call = getattr(call, segment)
    try:
        result = await call(**kwargs) if asynchronous else call(**kwargs)
        assert (result is not None) == (response_schema is not None)
        assert len(requests) == 1
        request = requests[0]
        assert request.method == method.upper()
        assert request.url.path == expected_path
        assert dict(request.url.params) == expected_query
        assert (json.loads(request.content) if request.content else None) == expected_body
    finally:
        if asynchronous:
            await raw.aclose()
        else:
            raw.close()
