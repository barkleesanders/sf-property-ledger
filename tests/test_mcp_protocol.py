#!/usr/bin/env python3
"""MCP stdio protocol tests for mcp/server.py (stdlib only, no data needed).

Drives the real server as a subprocess over stdin/stdout and checks the
JSON-RPC framing rules that do not touch the ledger indexes:

  - a JSON line that is valid JSON but not an object ([] , 123, "x",
    null, true, a JSON-RPC batch array) gets exactly one -32600 Invalid
    Request error with id null, and the server keeps serving: the ping
    sent after it is answered and the process exits 0 on EOF;
  - valid requests behave as before: initialize, ping, tools/list,
    unknown method (-32601), unknown tool (-32602);
  - notifications (no id) get no response, including an unknown one;
  - a line that is not JSON at all is still ignored silently.

Usage:  python3 tests/test_mcp_protocol.py
Exit 0 = all pass.
"""

import json
import os
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.join(REPO, "mcp", "server.py")

FAILURES = []


def check(name, cond, detail=""):
    print(("PASS" if cond else "FAIL"), name, detail)
    if not cond:
        FAILURES.append(name)


def run(lines):
    """Feed raw lines to the server; return (exit code, responses, stderr)."""
    proc = subprocess.run(
        [sys.executable, SERVER],
        input="".join(line + "\n" for line in lines),
        capture_output=True, text=True, timeout=60)
    responses = [json.loads(out) for out in proc.stdout.splitlines() if out.strip()]
    return proc.returncode, responses, proc.stderr


def req(mid, method, params=None):
    msg = {"jsonrpc": "2.0", "id": mid, "method": method}
    if params is not None:
        msg["params"] = params
    return json.dumps(msg)


def note(method):
    return json.dumps({"jsonrpc": "2.0", "method": method})


def is_invalid_request(resp):
    return (resp.get("jsonrpc") == "2.0" and "id" in resp and resp["id"] is None
            and resp.get("error", {}).get("code") == -32600
            and "result" not in resp)


PING_OK = {"jsonrpc": "2.0", "id": 1, "result": {}}

# 1. Each non-object line alone, followed by a ping: one -32600 with id
#    null, then the ping's normal result, then a clean exit.
NON_OBJECTS = {
    "empty array": "[]",
    "integer": "123",
    "string": '"hello"',
    "null": "null",
    "boolean": "true",
    "batch array": "[" + req(9, "ping") + "," + req(10, "tools/list") + "]",
}
for label, line in NON_OBJECTS.items():
    code, resps, err = run([line, req(1, "ping")])
    check(f"non-object {label}: server exits 0", code == 0,
          f"exit={code} stderr={err.strip()[-200:]!r}")
    check(f"non-object {label}: exactly two responses", len(resps) == 2,
          f"got {resps}")
    check(f"non-object {label}: first is -32600 with id null",
          bool(resps) and is_invalid_request(resps[0]),
          f"got {resps[:1]}")
    check(f"non-object {label}: following ping answered",
          len(resps) == 2 and resps[1] == PING_OK, f"got {resps[1:]}")
    check(f"non-object {label}: no traceback on stderr",
          "Traceback" not in err, err.strip()[-200:])

# 2. A mixed session: non-objects interleaved with normal traffic. The
#    server must answer every request in order and never stop early.
code, resps, err = run([
    req(1, "initialize", {"protocolVersion": "2024-11-05",
                          "capabilities": {}, "clientInfo": {"name": "t"}}),
    note("notifications/initialized"),
    "[]",
    "this is not json",
    req(2, "tools/list"),
    "42",
    note("notifications/unknown"),
    req(3, "no/such/method"),
    req(4, "tools/call", {"name": "no_such_tool", "arguments": {}}),
    "[" + req(5, "ping") + "]",
    req(6, "ping"),
])
check("mixed session: server exits 0", code == 0, f"exit={code}")
ids = [r.get("id") for r in resps]
check("mixed session: responses in order",
      ids == [1, None, 2, None, 3, 4, None, 6], f"ids={ids}")
if len(resps) == 8:
    init, bad1, tlist, bad2, nometh, notool, bad3, ping = resps
    check("initialize result unchanged",
          init.get("result", {}).get("serverInfo", {}).get("name") == "sfledger"
          and init["result"].get("protocolVersion") == "2024-11-05",
          f"got {init}")
    check("tools/list still lists tools",
          isinstance(tlist.get("result", {}).get("tools"), list)
          and len(tlist["result"]["tools"]) > 0, "")
    check("unknown method still -32601",
          nometh.get("error", {}).get("code") == -32601, f"got {nometh}")
    check("unknown tool still -32602",
          notool.get("error", {}).get("code") == -32602, f"got {notool}")
    check("all three non-objects got -32600 id null",
          all(is_invalid_request(r) for r in (bad1, bad2, bad3)),
          f"got {[bad1, bad2, bad3]}")
    check("final ping answered", ping == {"jsonrpc": "2.0", "id": 6, "result": {}},
          f"got {ping}")

# 3. Notifications alone produce no output; non-JSON lines stay silent.
code, resps, err = run([note("notifications/initialized"),
                        note("notifications/unknown"),
                        "{not json", ""])
check("notifications and non-JSON: no responses", resps == [], f"got {resps}")
check("notifications and non-JSON: exit 0", code == 0, f"exit={code}")

print()
if FAILURES:
    print(f"{len(FAILURES)} FAILED:", ", ".join(FAILURES))
    sys.exit(1)
print("ALL PASS")
