# Changelog

## Unreleased

- Add brand discovery and Google integrations to synchronous and asynchronous clients.
- Refresh tracker schedules, Grok support, mention markets and nullable response fields.
- Snapshot responses require `competitors_found` and `competitor_candidates_found`. Include both arrays in fixtures.

## 0.1.0 — 2026-09-20

- Initial Trackee Python SDK based on the PostPeer Python architecture.
- Typed synchronous and asynchronous clients for all 50 OpenAPI operations.
- HTTPX transport, configurable retries, typed errors, and Pydantic models.
- Reproducible code generation, validation tests, and package CI.
