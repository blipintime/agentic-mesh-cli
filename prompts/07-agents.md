# Step 7: Agents and Federation (`mesh agents`)

> Follow all shared rules, layout, dependencies, and exit codes in `00-foundation.md`.
> Verify A2A 1.0 routes and whether `GET /api/agents` exists in `agentic-mesh-api`. Treat `GET /api/agents` as a proposed route unless confirmed.

## Goal

Implement `mesh agents` commands to list, inspect, ping, validate, and send messages to A2A-compatible agents.

## Proposed Interface

```bash
mesh agents list
mesh agents inspect https://agent.example.com
mesh agents ping https://agent.example.com
mesh agents validate reference-agent
mesh agents send https://agent.example.com "Pick an animal"
```

## Requirements

- Inspect the advertised A2A version, interface, and capabilities.
- For the documented gateway, support **A2A 1.0 HTTP+JSON** at `POST /a2a/message:send` with:
  - A unique message ID
  - A user text part
- Handle both **text** and **data** replies.
- Use **destination-specific credentials** (never leak one host's token to another).
- Separate **metadata validation** from **live message exchange**.
- Show **connectivity, latency, and protocol errors independently**.
- If `GET /api/agents` is unavailable on the gateway, report that clearly instead of simulating results.
- Support `--json` and HTTPS enforcement outside loopback.

## Tests (Offline)

- Inspecting and validating A2A metadata.
- Sending A2A 1.0 `POST /a2a/message:send` with mocked text reply and data reply.
- Unique message ID generation.
- Credential isolation across different agent hosts.
- Independent reporting of connectivity, latency, and protocol errors.
- Missing `GET /api/agents` handled gracefully.

## Done When

- `uv run ruff check .`, `uv run ruff format --check .`, and `uv run pytest` pass.
- `README.md` documents `mesh agents` and A2A 1.0 usage.
