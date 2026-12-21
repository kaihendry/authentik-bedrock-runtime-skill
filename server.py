"""Stateless MCP demo. AgentCore authenticates requests before forwarding them."""

import base64
import hashlib
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


VERSION = "2026-07-28"
LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26")
PREFIX = "io.modelcontextprotocol/"
INFO = {"name": "greeting-demo", "version": "1.0.0"}
CAPABILITIES = {"resources": {}, "tools": {}, "extensions": {PREFIX + "skills": {}}}
CACHE = {"resultType": "complete", "ttlMs": 300_000, "cacheScope": "public"}
ECHO = {
    "name": "echo",
    "description": "Return the supplied message unchanged.",
    "inputSchema": {
        "type": "object",
        "properties": {"message": {"type": "string"}},
        "required": ["message"],
        "additionalProperties": False,
    },
}


def load_skill():
    raw = Path(__file__).with_name("skills").joinpath("greeting", "SKILL.md").read_bytes()
    text = raw.decode("utf-8")
    # This bundled file uses only single-line, plain string YAML fields.
    start, fields, _ = text.split("---\n", 2)
    frontmatter = dict(line.split(": ", 1) for line in fields.splitlines())
    if start or frontmatter["name"] != "greeting" or not frontmatter["description"]:
        raise ValueError("Invalid greeting frontmatter")
    file = {
        "uri": "skill://greeting/SKILL.md",
        "digest": "sha256:" + hashlib.sha256(raw).hexdigest(),
        "size": len(raw),
    }
    skill = {"uri": file["uri"], "frontmatter": frontmatter, "resources": [file]}
    return skill, {**file, "mimeType": "text/markdown", "text": text}


SKILL, CONTENT = load_skill()


class RpcError(Exception):
    def __init__(self, code, message, status=200, **data):
        self.status = status
        self.error = {"code": code, "message": message}
        if data:
            self.error["data"] = data


def dispatch(method, params):
    if method == "initialize":
        version = params.get("protocolVersion")
        return {
            "protocolVersion": version if version in LEGACY else LEGACY[0],
            "capabilities": CAPABILITIES,
            "serverInfo": INFO,
        }
    if method == "server/discover":
        return {
            **CACHE,
            "supportedVersions": [VERSION, *LEGACY],
            "capabilities": CAPABILITIES,
            "_meta": {PREFIX + "serverInfo": INFO},
        }
    if method == "ping":
        return {"resultType": "complete"}
    if method == "skills/list":
        return {**CACHE, "skills": [SKILL]}
    if method in ("skills/get", "resources/read"):
        if params.get("uri") != SKILL["uri"]:
            raise RpcError(-32602, "Unknown skill or resource URI")
        if method == "skills/get":
            return {**CACHE, "skill": SKILL}
        return {**CACHE, "contents": [CONTENT]}
    if method == "resources/list":
        resource = {
            "uri": SKILL["uri"],
            "name": "SKILL.md",
            "description": SKILL["frontmatter"]["description"],
            "mimeType": CONTENT["mimeType"],
            "size": CONTENT["size"],
        }
        return {**CACHE, "resources": [resource]}
    if method == "resources/templates/list":
        return {**CACHE, "resourceTemplates": []}
    if method == "tools/list":
        return {**CACHE, "tools": [ECHO]}
    if method == "tools/call":
        if params.get("name") != "echo":
            raise RpcError(-32602, "Unknown tool")
        args = params.get("arguments")
        valid = (isinstance(args, dict) and set(args) == {"message"}
                 and isinstance(args["message"], str))
        text = args["message"] if valid else "Expected a single string argument named message"
        return {
            "resultType": "complete",
            "content": [{"type": "text", "text": text}],
            "isError": not valid,
        }
    raise RpcError(-32601, "Method not found", 404)


def validate_metadata(method, params, headers):
    meta = params.get("_meta", {})
    if not isinstance(meta, dict):
        raise RpcError(-32602, "Invalid metadata", 400)
    version = headers.get("MCP-Protocol-Version")
    declared = meta.get(PREFIX + "protocolVersion")
    if any(len(headers.get_all(key, [])) > 1 for key in
           ("MCP-Protocol-Version", "Mcp-Method", "Mcp-Name")):
        raise RpcError(-32020, "Duplicate MCP header", 400)
    if version != declared and declared is not None:
        raise RpcError(-32020, "Protocol version header mismatch", 400)
    if version is None or version in LEGACY:
        return  # Early Streamable HTTP clients send no version header.
    if version != VERSION:
        raise RpcError(-32022, "Unsupported protocol version", 400,
                       requested=version, supported=[VERSION, *LEGACY])
    if not declared or not isinstance(meta.get(PREFIX + "clientCapabilities"), dict):
        raise RpcError(-32602, "Missing required request metadata", 400)
    if headers.get("Mcp-Method") != method:
        raise RpcError(-32020, "Method header mismatch", 400)
    if method in ("tools/call", "resources/read"):
        name = headers.get("Mcp-Name", "")
        if name.startswith("=?base64?") and name.endswith("?="):
            try:
                name = base64.b64decode(name[9:-2], validate=True).decode("utf-8")
            except ValueError:
                raise RpcError(-32020, "Invalid name header", 400) from None
        if not name or name != params.get("name" if method == "tools/call" else "uri"):
            raise RpcError(-32020, "Name header mismatch", 400)


def rpc(request, headers):
    response = {"jsonrpc": "2.0", "id": None}
    try:
        if (not isinstance(request, dict) or request.get("jsonrpc") != "2.0"
                or not isinstance(request.get("method"), str)):
            raise RpcError(-32600, "Invalid request", 400)
        if "id" not in request:
            return 202, None
        if type(request["id"]) not in (int, str):
            raise RpcError(-32600, "Invalid request ID", 400)
        response["id"] = request["id"]
        params = request.get("params", {})
        if not isinstance(params, dict):
            raise RpcError(-32602, "Expected object params", 400)
        validate_metadata(request["method"], params, headers)
        response["result"] = dispatch(request["method"], params)
        return 200, response
    except RpcError as exc:
        return exc.status, {**response, "error": exc.error}


class Handler(BaseHTTPRequestHandler):
    timeout = 15

    def log_message(self, *args):
        pass  # Never log request data, including on HTTP errors.

    def reply(self, status, data=None):
        body = b"" if data is None else json.dumps(data).encode("utf-8")
        self.send_response(status)
        if status == 405:
            self.send_header("Allow", "POST")
        if body:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):
        if "Origin" in self.headers:
            return self.reply(403)
        if self.path == "/ping":
            return self.reply(200, {"status": "Healthy"})
        self.reply(405 if self.path == "/mcp" else 404)

    def do_DELETE(self):
        if "Origin" in self.headers:
            return self.reply(403)
        self.reply(405 if self.path == "/mcp" else 404)

    def do_POST(self):
        # This endpoint is for native MCP clients only. No browser origins allowed.
        if "Origin" in self.headers:
            return self.reply(403)
        if self.path != "/mcp":
            return self.reply(404)
        if self.headers.get_content_type() != "application/json":
            return self.reply(415)
        lengths = self.headers.get_all("Content-Length", [])
        if "Transfer-Encoding" in self.headers or len(lengths) != 1:
            return self.reply(400)
        length = lengths[0]
        if not length.isascii() or not length.isdigit():
            return self.reply(400)
        if len(length) > 7 or int(length) > 1_048_576:
            return self.reply(413)
        try:
            request = json.loads(self.rfile.read(int(length)).decode("utf-8"))
        except (ValueError, RecursionError):
            return self.reply(400, {"jsonrpc": "2.0", "id": None,
                                    "error": {"code": -32700, "message": "Parse error"}})
        self.reply(*rpc(request, self.headers))


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
