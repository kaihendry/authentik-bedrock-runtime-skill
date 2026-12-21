import hashlib
import io
import json
import socket
import unittest
from contextlib import redirect_stderr, redirect_stdout
from http.client import HTTPResponse
from pathlib import Path

from server import Handler


VERSION = "2026-07-28"
PREFIX = "io.modelcontextprotocol/"
URI = "skill://greeting/SKILL.md"


def http(method, path, body=b"", **headers):
    """Exercise the HTTP handler without binding a port or starting a service."""
    fields = {
        "Host": "localhost",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "Content-Length": len(body),
        **headers,
    }
    head = f"{method} {path} HTTP/1.1\r\n"
    head += "".join(f"{k}: {v}\r\n" for k, v in fields.items())
    client, server = socket.socketpair()
    with client, server:
        client.settimeout(2)
        client.sendall(head.encode() + b"\r\n" + body)
        client.shutdown(socket.SHUT_WR)
        Handler(server, ("localhost", 0), None)
        with HTTPResponse(client) as response:
            response.begin()
            data = response.read()
            return response.status, json.loads(data) if data else None


def post(method, params=None, *, modern=True, **headers):
    params = dict(params or {})
    if modern:
        params.setdefault("_meta", {PREFIX + "protocolVersion": VERSION,
                                    PREFIX + "clientCapabilities": {}})
        headers.setdefault("MCP-Protocol-Version", VERSION)
        headers.setdefault("Mcp-Method", method)
        if method in ("tools/call", "resources/read"):
            headers.setdefault("Mcp-Name", params.get("name", params.get("uri")))
    request = {"jsonrpc": "2.0", "id": "test", "method": method, "params": params}
    return http("POST", "/mcp", json.dumps(request).encode(), **headers)


class ServerTest(unittest.TestCase):
    def call(self, method, params=None, **kwargs):
        status, reply = post(method, params, **kwargs)
        self.assertEqual(status, 200, reply)
        self.assertEqual(reply["jsonrpc"], "2.0")
        self.assertEqual(reply["id"], "test")
        result = reply["result"]
        if method != "initialize":
            self.assertEqual(result["resultType"], "complete")
        if method not in ("initialize", "tools/call", "ping"):
            self.assertEqual(result["cacheScope"], "public")
            self.assertGreater(result["ttlMs"], 0)
        return result

    def test_discovery(self):
        result = self.call("server/discover")
        self.assertIn(VERSION, result["supportedVersions"])
        self.assertIn("name", result["_meta"][PREFIX + "serverInfo"])
        caps = result["capabilities"]
        self.assertEqual(caps["extensions"][PREFIX + "skills"], {})
        self.assertIn("resources", caps)
        self.assertIn("tools", caps)

    def test_direct_lookup_and_manifest(self):
        skill = self.call("skills/get", {"uri": URI})["skill"]
        self.assertEqual(self.call("skills/list")["skills"], [skill])
        self.assertEqual(skill["uri"], URI)
        raw = (Path(__file__).parent / "skills/greeting/SKILL.md").read_bytes()
        entry = {"uri": URI, "size": len(raw), "digest": "sha256:" + hashlib.sha256(raw).hexdigest()}
        self.assertEqual(skill["resources"], [entry])
        resource, = self.call("resources/list")["resources"]
        self.assertEqual(resource["uri"], URI)
        self.assertEqual(resource["size"], len(raw))
        content, = self.call("resources/read", {"uri": URI})["contents"]
        self.assertEqual(content, {**entry, "mimeType": "text/markdown", "text": raw.decode()})
        fields = skill["frontmatter"]
        self.assertEqual(fields["name"], "greeting")
        self.assertTrue(content["text"].startswith(
            f"---\nname: greeting\ndescription: {fields['description']}\n---\n"))
        self.assertIn("`echo`", content["text"])

    def test_echo(self):
        tool, = self.call("tools/list")["tools"]
        self.assertEqual(tool["name"], "echo")
        self.assertEqual(tool["inputSchema"]["required"], ["message"])
        for message in ("", "Hello, Kai! 👋\n"):
            result = self.call("tools/call", {"name": "echo", "arguments": {"message": message}})
            self.assertEqual(result["content"], [{"type": "text", "text": message}])
            self.assertFalse(result["isError"])
        for args in ({}, None, {"message": 42}, {"message": "hi", "extra": True}):
            self.assertTrue(self.call("tools/call", {"name": "echo", "arguments": args})["isError"])

    def test_legacy(self):
        for requested, expected in (("2025-06-18", "2025-06-18"), ("unknown", "2025-11-25")):
            init = self.call("initialize", {"protocolVersion": requested}, modern=False)
            self.assertEqual(init["protocolVersion"], expected)
            self.assertIn("tools", init["capabilities"])
        notification = b'{"jsonrpc":"2.0","method":"notifications/initialized"}'
        self.assertEqual(http("POST", "/mcp", notification), (202, None))
        self.call("tools/list", modern=False, **{"MCP-Protocol-Version": "2025-06-18"})
        self.call("ping", modern=False)

    def test_modern_headers(self):
        for key, wrong in (("Mcp-Method", "ping"), ("MCP-Protocol-Version", "2025-11-25")):
            status, reply = post("tools/list", **{key: wrong})
            self.assertEqual((status, reply["error"]["code"]), (400, -32020))
        params = {"name": "echo", "arguments": {"message": "hi"}}
        result = self.call("tools/call", params, **{"Mcp-Name": "=?base64?ZWNobw==?="})
        self.assertFalse(result["isError"])
        status, reply = post("tools/call", params, **{"Mcp-Name": "=?base64?%?="})
        self.assertEqual((status, reply["error"]["code"]), (400, -32020))

    def test_rpc_errors(self):
        for method in ("skills/get", "resources/read"):
            _, reply = post(method, {"uri": "file:///etc/passwd"})
            self.assertEqual(reply["error"]["code"], -32602)
        status, reply = post("unknown")
        self.assertEqual((status, reply["error"]["code"]), (404, -32601))
        status, reply = post("tools/list", {"_meta": {}})
        self.assertEqual((status, reply["error"]["code"]), (400, -32602))
        status, reply = post("resources/read", {"uri": URI}, **{"Mcp-Name": "wrong"})
        self.assertEqual((status, reply["error"]["code"]), (400, -32020))
        status, reply = post("tools/list", modern=False, **{"MCP-Protocol-Version": "unknown"})
        self.assertEqual((status, reply["error"]["code"]), (400, -32022))
        self.assertIn(VERSION, reply["error"]["data"]["supported"])

    def test_routes_and_no_logging(self):
        output = io.StringIO()
        with redirect_stderr(output), redirect_stdout(output):
            self.assertEqual(http("GET", "/ping"), (200, {"status": "Healthy"}))
            self.assertEqual(http("GET", "/mcp"), (405, None))
            self.assertEqual(http("DELETE", "/mcp"), (405, None))
            self.assertEqual(http("GET", "/missing"), (404, None))
            self.assertEqual(http("POST", "/mcp", Origin="null"), (403, None))
            status, reply = http("POST", "/mcp", b"invalid", Authorization="test")
            self.assertEqual((status, reply["error"]["code"]), (400, -32700))
            self.assertEqual(http("POST", "/mcp", **{"Content-Length": "1048577"})[0], 413)
        self.assertEqual(output.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
