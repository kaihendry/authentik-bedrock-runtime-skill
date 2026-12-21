"""Check the remote Runtime without printing tokens, headers or response bodies."""
import hashlib
import json
import os
import re
import uuid
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

URL = os.environ["RUNTIME_URL"]
if not re.fullmatch(
    r"https://bedrock-agentcore\.eu-west-1\.amazonaws\.com/runtimes/"
    r"arn%3Aaws%3Abedrock-agentcore%3Aeu-west-1%3A806486808434%3Aruntime%2F"
    r"authentik_greeting_skill-[a-zA-Z0-9]+/invocations\?qualifier=DEFAULT", URL
):
    raise SystemExit("Unexpected runtime URL")
VERSION = "2026-07-28"
EXT = "io.modelcontextprotocol/skills"
SESSION = str(uuid.uuid4())


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


http = build_opener(NoRedirect)


def check(ok, reason):
    if not ok:
        raise SystemExit(reason)


def rpc(method, token=None, **params):
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        "Mcp-Method": method,
        "MCP-Protocol-Version": VERSION,
        "X-Amzn-Bedrock-AgentCore-Runtime-Session-Id": SESSION,
    }
    if method in ("tools/call", "resources/read"):
        headers["Mcp-Name"] = params.get("name") or params["uri"]
    if token:
        headers["Authorization"] = "Bearer " + token
    params["_meta"] = {
        "io.modelcontextprotocol/protocolVersion": VERSION,
        "io.modelcontextprotocol/clientInfo": {"name": "smoke", "version": "1"},
        "io.modelcontextprotocol/clientCapabilities": {"extensions": {EXT: {}}},
    }
    msg = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    req = Request(URL, json.dumps(msg).encode(), headers)
    with http.open(req, timeout=45) as response:
        body = json.load(response)
    check(body.get("id") == 1 and "result" in body, method + " failed")
    print("OK", method)
    return body["result"]


def service_token():
    # Only inside the Authentik server when the test client is enabled.
    from authentik.providers.oauth2.models import OAuth2Provider

    client = "agentcore-echo-806486808434"
    secret = OAuth2Provider.objects.get(client_id=client).client_secret
    body = urlencode(dict(client_id=client, client_secret=secret,
                          grant_type="client_credentials", scope="openid"))
    with http.open("https://id.dabase.com/application/o/token/", body.encode(), timeout=15) as r:
        return json.load(r)["access_token"]


def main():
    try:
        rpc("server/discover")
    except HTTPError as error:
        check(error.code == 401, f"Anonymous HTTP {error.code}, expected 401")
        check("resource_metadata=" in error.headers.get("WWW-Authenticate", ""),
              "Missing OAuth challenge")
        print("OK anonymous HTTP 401 with OAuth discovery")
    else:
        raise SystemExit("Anonymous access accepted")
    if os.environ.get("TEST_SERVICE") != "1":
        return
    token = service_token()
    caps = rpc("server/discover", token)["capabilities"]
    check(EXT in caps["extensions"] and "resources" in caps, "Missing skills extension")
    skill, = rpc("skills/list", token)["skills"]
    check(skill["frontmatter"]["name"] == "greeting", "Unexpected skill")
    uri = skill["uri"]
    check(rpc("skills/get", token, uri=uri)["skill"] == skill, "Metadata mismatch")
    resource, = rpc("resources/read", token, uri=uri)["contents"]
    raw = resource["text"].encode()
    file, = skill["resources"]
    check(file["uri"] == resource["uri"] == uri and len(raw) == file["size"]
          and file["digest"] == "sha256:" + hashlib.sha256(raw).hexdigest(),
          "Bad skill manifest")
    check(any(t["name"] == "echo" for t in rpc("tools/list", token)["tools"]), "Missing echo")
    result = rpc("tools/call", token, name="echo", arguments={"message": "Hello, Kai!"})
    check(not result.get("isError") and result["content"][0]["text"] == "Hello, Kai!",
          "Echo mismatch")
    print("OK greeting manifest and echo")


try:
    main()
except HTTPError as error:
    raise SystemExit(f"Request failed HTTP {error.code}") from None
except Exception as error:
    raise SystemExit(f"Test failed ({type(error).__name__})") from None
