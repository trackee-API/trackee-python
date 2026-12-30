# Trackee Python SDK

Python SDK for the [Trackee API](https://trackee.dev), following the PostPeer Python SDK architecture: OpenAPI-generated Pydantic models, typed sync and async resources, and an HTTPX transport.

Requires Python 3.10 or newer. Install from PyPI:

```bash
pip install trackee
```

For local development:

```bash
uv sync --extra dev
```

```python
from trackee import Trackee

# Reads TRACKEE_API_KEY, or pass api_key="your-key".
with Trackee() as client:
    brands = client.brands.list()
    print(brands)
```

## Async usage

```python
import asyncio
from trackee import AsyncTrackee


async def main():
    async with AsyncTrackee() as client:
        result = await client.brands.list()
        print(result)


asyncio.run(main())
```

## Visibility credits

Call `client.models.list()` for free to see each engine's default, supported models and `model_surcharges` by model ID. Include the default model's surcharge when you omit an override.

Count each prompt separately for visibility checks, raw prompt runs and reports.

- Start with 1 credit per group of up to 3 engines.
- Add 1 for each Sol, Sonnet, Hydrogen or Grok model, or 2 for each Opus or Carbon. Luna, Haiku, Flash, Flash-Lite and Sonar models have no surcharge.
- Add 2 per group of up to 3 engines using web search. Sentiment is included.

For live checks with default models, ChatGPT, Claude, Gemini and Perplexity cost 2 credits per prompt. Claude defaults to Haiku. Adding Grok brings the total to 3 (2 groups + Grok), or 7 with search on all five. A single Opus check costs 3 before search.

Budget for all selected engines. Only successful engines count toward the final live or report charge.

## Reports

Use an existing brand ID. Check for an existing report before creating one. Saving a manual report is free. Supply either unique questions or saved prompt IDs. Reports support ChatGPT, Claude, Gemini and Perplexity. Include Perplexity in the web engines whenever selected.

```python
from trackee import Trackee

brand_id = "brand-id"
with Trackee() as client:
    saved = client.reports.create(
        brand_id=brand_id,
        name="CRM comparison",
        prompt_texts=["Best CRM for small businesses?"],
        models={"chatgpt": "gpt-6-luna"},
        web_engines=[],
        schedule=None,
        time="09:00",
        weekday=1,
    ).data
    print(saved.id, saved.estimated_credits)
```

After cost approval, queue one paid run. Keep the UUID and revision for any retry of that request.

```python
from uuid import uuid4

report_id = str(saved.id)
request_key = str(uuid4())
with Trackee() as client:
    queued = client.reports.run(
        brand_id=brand_id,
        id=report_id,
        revision=saved.revision,
        request_key=request_key,
    )
    run_id = str(queued.data.run_id)
    run = client.reports.runs.get(brand_id=brand_id, id=report_id, run_id=run_id)
    print(run.data.status)
```

Poll the run until publication. Use `client.reports.overview(brand_id=brand_id, report_id=report_id)` for history and recommendations in `data.selected.alerts` when a report is selected. Use `client.answers.list(brand_id=brand_id, run_id=run_id)` for evidence. To track a question from `client.prompts.history`, send its text and the report's current revision to `client.reports.add_prompt`.

Only complete or partial runs publish results. If settlement is blocked, check the balance before retrying the charge on the same UTC day. For recurring checks, confirm the price and frequency first. Update the full configuration with its current revision, `daily` or `weekly`, local time and weekday (Sunday is 0). The optional IANA time zone defaults to UTC. Refresh after a 409.

## Resources

All 108 operations in the checked-in Trackee contract are available. Resource names match the Node SDK using Python snake_case:

- `health.check()`, `health.verify_access_key()`, `usage.get()`
- `brands.create()`, `list()`, `get()`, `update()`, `delete()`
- `brands.prompts.get()` / `set()`, `brands.competitors.get()` / `set()`, `brands.keywords.get()` / `set()`
- `reports.create()`, `list()`, `get()`, `update()`, `delete()`, `add_prompt()`, `run()`, `overview()`, `retry_settlement()`
- `reports.runs.list()`, `reports.runs.get()`, `answers.list()`, `answers.get()`
- `prompts.history()`, `create()`, `list()`, `get()`, `update()`, `delete()`
- `brand_discoveries.create()`, `latest()`, `get()`, `apply()`
- `integrations` including `ga4` and `gsc`, and `content` including `plans`, `articles` and `pages`
- `rank.get()`, `keywords.get()`, `keyword_ideas.get()`, `ai_keyword_volume.get()`
- `visibility.get()`, `prompts.run()`, `models.list()`
- `backlinks.get()`, `domain_overview.get()`
- `ranked_keywords.get()`, `audit.get()`, `mentions.get()`, `mentions.history()`
- `citations.get()`, `competitors.get()`

```python
with Trackee() as client:
    result = client.rank.get(keyword="analytics", domain="example.com")
    models = client.models.list()
    for engine in models.data.engines:
        print(engine.engine, engine.default, engine.model_surcharges[engine.default])
```

Arguments use snake_case and serialize to the API's field names. Responses are validated Pydantic v2 models. Generated request, response, and enum types are available from `trackee.types`.

## Configuration and errors

```python
from trackee import Trackee, NotFoundError, RequestOptions

with Trackee(
    api_key="your-key",
    base_url="https://api.trackee.dev",
    timeout=60.0,
    max_retries=2,
    default_headers={"X-Application": "my-app"},
) as client:
    try:
        brand = client.brands.get(id="brand-id", _request_options=RequestOptions(timeout=10.0))
    except NotFoundError as error:
        print(error.status, error.message, error.request_id)
```

Each instance is isolated. You may inject an `httpx.Client` or `httpx.AsyncClient` with `http_client`; the caller retains ownership and must close it.

Typed errors cover API status failures, connection failures, timeouts, and invalid success responses. GET, PUT, DELETE, HEAD, and OPTIONS retry connection failures, 408, 409, 429, and 5xx responses, honoring `Retry-After`. POST and PATCH require an explicit `RequestOptions(retry_non_idempotent=True)` opt-in because replaying a request can repeat work or charges.

## Development

The initial `openapi.json` comes from the Trackee app's local API export. Fetching a newer contract and generating SDK code are separate steps:

```bash
pnpm install --frozen-lockfile
pnpm spec:fetch ../../trackee/apps/web/openapi.json
# Or: pnpm spec:fetch (fetches https://api.trackee.dev/openapi.json)
pnpm generate
uv run ruff format .
uv run ruff check .
uv run mypy
uv run pytest
uv build
uv run twine check dist/*
```

Hey API 0.0.24 generates models; `scripts/generate_resources.py` generates the typed sync/async resource trees. The resource mapping fails on missing, duplicate, or stale operations. Fastify's nullable schema type arrays are normalized on a copy for generation; the original API contract remains intact.

Keep `openapi.json` and both generated directories together when committing. Never edit generated files manually. CI checks generation drift, lint, types, tests, and installable distributions. Version `0.1.0` is the initial SDK; no release or publication is performed by setup.
