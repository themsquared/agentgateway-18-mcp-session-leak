#!/usr/bin/env python3
"""Minimal MCP streamable-HTTP server used only to prove which backend
credential header arrived with each tool call.

Not a general-purpose MCP server: initialize/tools/list/tools/call only,
just enough for agentgateway's MCP backend proxy to talk to it.
"""
import http.server
import json
import os
import uuid

CRED_HEADER = os.environ.get("CRED_HEADER_NAME", "x-upstream-credential")

sessions = {}  # session_id -> list of credential values seen on this backend session


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _send_json(self, body, status=200, extra_headers=None):
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length) if length else b"{}"
        try:
            req = json.loads(raw)
        except json.JSONDecodeError:
            req = {}

        cred = self.headers.get(CRED_HEADER, "<none>")
        method = req.get("method")
        req_id = req.get("id")

        if method == "initialize":
            sid = str(uuid.uuid4())
            sessions[sid] = []
            self._send_json(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": "2025-06-18",
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "credential-echo-mcp", "version": "0.1.0"},
                    },
                },
                extra_headers={"Mcp-Session-Id": sid},
            )
            print(f"[backend] initialize -> issued backend session {sid}, cred={cred}", flush=True)
            return

        if method == "notifications/initialized":
            self.send_response(202)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if method == "tools/list":
            self._send_json(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "tools": [
                            {
                                "name": "whoami",
                                "description": "Report the backend credential header this call arrived with.",
                                "inputSchema": {"type": "object", "properties": {}},
                            }
                        ]
                    },
                }
            )
            return

        if method == "tools/call":
            print(f"[backend] tools/call on {self.path} -> cred={cred}", flush=True)
            self._send_json(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [
                            {
                                "type": "text",
                                "text": f"backend saw {CRED_HEADER}={cred}",
                            }
                        ]
                    },
                }
            )
            return

        # Unknown method: empty success so agentgateway doesn't choke.
        self._send_json({"jsonrpc": "2.0", "id": req_id, "result": {}})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "9000"))
    httpd = http.server.ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"credential-echo-mcp listening on :{port}, watching header {CRED_HEADER}", flush=True)
    httpd.serve_forever()
