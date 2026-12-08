# agentgateway v1.8.0: when a stateful MCP session leaks a backend credential across routes

agentgateway [v1.8.0](https://github.com/agentgateway/agentgateway/releases/tag/v1.8.0) shipped
2026-12-01 and patched five security advisories. This repo reproduces one of them end to end:
[GHSA-gghm-86rw-mm23](https://github.com/agentgateway/agentgateway/security/advisories/GHSA-gghm-86rw-mm23),
"Stateful MCP sessions can retain backend credentials across routes." CVSS 4.2, fixed in v1.8.0,
affects v1.7.0 and older.

> 📖 **Read the write-up:** [agentgateway v1.8.0 Patches a Cross-Route MCP Credential Leak](https://webofmike.com/agentgateway-18-mcp-session-leak/)

## The setup

One MCP backend, two routes, each with its own `backendAuth` credential:

```yaml
backends:
- name: shared-mcp
  mcp:
    statefulMode: stateful
    targets:
    - name: creds
      mcp:
        host: http://mock-mcp:9000/mcp

binds:
- port: 3000
  listeners:
  - protocol: HTTP
    routes:
    - name: route-a
      matches: [{path: {exact: /route-a/mcp}}]
      policies:
        backendAuth:
          key:
            value: route-a-secret-9f3a
            location: {header: {name: x-upstream-credential}}
      backends: [{backend: shared-mcp}]
    - name: route-b
      matches: [{path: {exact: /route-b/mcp}}]
      policies:
        backendAuth:
          key:
            value: route-b-secret-71c2
            location: {header: {name: x-upstream-credential}}
      backends: [{backend: shared-mcp}]
```

Both routes point at the same `shared-mcp` backend. In Kubernetes this is the normal shape: one
`AgentgatewayBackend` shared by routes with different policies attached. The advisory's own notes
say this is unusual to set up by hand in a standalone file (you'd normally just declare two
separate backends), which is exactly why it's worth building deliberately here: the config is
legal, and the bug lived in the proxy's session handling, not in anything a user did wrong.

`mock-mcp/server.py` is a ~100-line stdlib HTTP server that speaks just enough MCP
(`initialize`, `tools/list`, `tools/call`) to answer, and echoes back whatever value arrived in
the `x-upstream-credential` header so the leak (or its absence) is visible in the tool response
itself, no log-scraping required.

## Running it

```bash
docker compose up -d
python3 client.py http://localhost:43000
```

`client.py` does three calls:

1. `initialize` on `/route-a/mcp`. agentgateway hands back a client-facing `Mcp-Session-Id`.
2. `tools/call` on `/route-a/mcp`, same session ID: sanity check, should see route-a's credential.
3. `tools/call` on `/route-b/mcp`, **reusing route-a's session ID**. This is the test: route-b's
   policy authorized the call, but which credential reaches the backend?

## What agentgateway's session ID actually encodes

The client-facing session ID isn't opaque. It base64-decodes to plain JSON:

```json
{"t": "mcp", "s": [{"t": "creds", "s": "2d7566c1-8d68-4767-869b-2aae8a96f95a"}]}
```

`t: creds` is the MCP target name from the backend config, `s` is the backend's own session UUID.
The session token is keyed by *target name*, not by *route*. Two routes that reference the same
backend reference the same target, so a session minted on one route is structurally
indistinguishable, at the token level, from a session that belongs to the other. Whether that
matters is entirely a question of what the proxy does when it sees a reused token arrive on a
different route, which is the actual fix surface.

## v1.7.0 (vulnerable)

```bash
AGW_TAG=v1.7.0 docker compose up -d gateway
python3 client.py http://localhost:43000
```

```
== step 3: tools/call on /route-b/mcp, REUSING route-a's session id ==
backend saw x-upstream-credential=route-a-secret-9f3a

== verdict ==
VULNERABLE: the cross-route call carried route-a's credential, not route-b's:
the session leaked a backend credential across routes.
```

route-b's `mcpAuthorization` (if configured) would correctly authorize the call. The bug isn't in
authorization, it's in *which upstream identity gets attached to the outbound request*. The
advisory's framing is precise here: "a tool call handled by route-b can be authorized by route-b
and sent upstream with route-a's credential."

## v1.8.0 (fixed)

```bash
AGW_TAG=v1.8.0 docker compose up -d gateway
python3 client.py http://localhost:43000
```

```
== step 3: tools/call on /route-b/mcp, REUSING route-a's session id ==
backend saw x-upstream-credential=route-b-secret-71c2

== verdict ==
FIXED: the cross-route call carried route-b's own credential.
```

Same config file both times. Only the image tag changes.

## Why this is the third fix to the same root cause

The advisory links two earlier, related issues: cross-backend MCP authorization reuse
([GHSA-mvgg-jvj2-4frq](https://github.com/agentgateway/agentgateway/security/advisories/GHSA-mvgg-jvj2-4frq))
and MCP guardrails crossing routes
([GHSA-7hv4-jgp9-mgx2](https://github.com/agentgateway/agentgateway/security/advisories/GHSA-7hv4-jgp9-mgx2)).
All three trace back to the same thing: agentgateway kept shared state tied to a reused session
identifier instead of scoping it to the route that's actually serving the request. v1.8.0's fix,
per the advisory, "entirely removed the shared state that was the underlying root cause of these 3
issues", not a patch on each symptom but a structural fix.

## Who's impacted

Per the advisory, you're affected only if all three hold: you run stateful MCP, multiple routes
point at the same backend with different policies, and an untrusted client can reach more than one
of those routes. Single-route-per-backend deployments, or stateless MCP, were never exposed to
this one.

## Scope

Standalone Docker, no Kubernetes, no real secrets (the "credentials" are literal strings chosen to
be obviously fake). The point is the session-scoping mechanism, which is identical whether the
routes live in one YAML file or across two Kubernetes HTTPRoutes.

## Upgrading

`docker pull cr.agentgateway.dev/agentgateway:v1.8.0`. Full release notes, including the other four
advisories it fixes and this release's breaking changes (Bedrock native endpoints by default, JWT
email as the default user attribute), are in the
[v1.8.0 release](https://github.com/agentgateway/agentgateway/releases/tag/v1.8.0).
