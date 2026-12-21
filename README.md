# Greeting skill on Bedrock AgentCore Runtime

This MCP server delivers [a greeting skill](skills/greeting/SKILL.md) and an
`echo` tool. Claude loads the skill, writes a greeting and calls the tool.
The server runs no model. The existing [AgentCore Gateway demo](https://github.com/kaihendry/authentik-bedrock-gateway)
continues to serve `my-mcp` separately. Both use the same [Authentik setup](#authentik-setup).

## Try it in Claude Code

Register once from any directory, keeping the URL quoted.

```sh
claude mcp add -s user --transport http my-skills 'https://bedrock-agentcore.eu-west-1.amazonaws.com/runtimes/arn%3Aaws%3Abedrock-agentcore%3Aeu-west-1%3A806486808434%3Aruntime%2Fauthentik_greeting_skill-NWSYZrD5A3/invocations?qualifier=DEFAULT'
claude mcp login my-skills
claude mcp get my-skills
```

Sign in to Authentik as `ohendry` and approve **AgentCore Echo Claude** if
prompted. This is the shared OAuth application. After switching accounts,
if the Authentik dashboard says only internal users may enter, stay signed
in and repeat the login command. Check for **Connected**.

Start a new Claude Code session, open `/skills` and run

```text
/my-skills:greeting Kai
```

Look for the skill and the `my-skills` echo tool call with the text
`Hello, Kai!`. A plain reply alone doesn't prove the skill loaded.
If only the tool appears, check the [Claude Code skill requirements](https://code.claude.com/docs/en/mcp#use-skills-from-mcp-servers)
including client version, model, plan and organization settings. Hosting
this server on AWS does not select the model provider used by Claude Code.

## What runs where

- [server.py](server.py) is a standard-library Python Streamable HTTP server
  on port 8000. AgentCore handles JWT validation. The process itself trusts
  that boundary. Do not expose its port directly to the internet.
- The server advertises `io.modelcontextprotocol/skills` in `server/discover`.
  `skills/list` and `skills/get` return the greeting manifest.
  `resources/read` returns the same bytes used for its size and SHA-256 digest.
  See the [MCP Skills specification](https://modelcontextprotocol.io/extensions/skills/overview).
- [runtime.yaml](runtime.yaml) uses the [AgentCore MCP protocol](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-mcp.html)
  directly. The V2 ARM64 microVM has a 60-second idle timeout, a one-hour
  session lifetime and consumption pricing. Code storage is billed separately.
  Its role can read the packaged ZIP from the private [S3 bucket](artifacts.yaml).

## Authentik setup

**For the existing deployment, just sign in using the commands above.**
Claude connects directly to AgentCore Runtime. The gateway and Runtime share
the **AgentCore Echo Claude** application at `https://id.dabase.com`, which
explains the name on the consent screen. Neither deployment requires a
client secret for browser login.

The two endpoints trust the same issuer and audience. A browser token issued
for one demo may also authorize the other. Changing the shared login policy
affects both. Keep the provider and discovery route in place while either
demo is running.

### How URL-only login works

1. An anonymous MCP request gets HTTP 401. The Runtime's `WWW-Authenticate`
   header points Claude to protected resource metadata, which names the
   Authentik authorization server.
2. Claude reads the [OAuth metadata served by Caddy](https://id.dabase.com/.well-known/oauth-authorization-server/application/o/agentcore-echo-claude).
   The key setting is `"client_id_metadata_document_supported": true`. It
   lets Claude use its [published metadata URL](https://claude.ai/oauth/claude-code-client-metadata)
   as its client ID. We pre-register that exact ID in Authentik. Claude
   can therefore skip dynamic client registration and the user only needs
   the MCP URL.
3. Claude opens Authentik in the browser. After login and consent,
   Authentik redirects to Claude's local callback. Claude uses S256 PKCE
   to exchange the authorization code for tokens and manages refresh.
4. [AgentCore Runtime](runtime.yaml) reads Authentik's separate
   [OIDC discovery document](https://id.dabase.com/application/o/agentcore-echo-claude/.well-known/openid-configuration)
   to find the issuer and public signing keys. Its `CustomJWTAuthorizer`
   checks the bearer token before forwarding the request to `server.py`.

### Reproduce the shared configuration

The [gateway repository](https://github.com/kaihendry/authentik-bedrock-gateway)
owns the [native Blueprint](https://github.com/kaihendry/authentik-bedrock-gateway/blob/main/authentik.yaml)
and [Caddy site configuration](https://github.com/kaihendry/authentik-bedrock-gateway/blob/main/id.dabase.com.conf).
You can use those files without deploying the AWS gateway. This repo's
`./stack deploy` configures the AWS side only.

The browser provider uses these settings on `five`.

| Setting | Value |
| --- | --- |
| Application and provider name | `AgentCore Echo Claude` |
| Application slug | `agentcore-echo-claude` |
| OAuth2/OIDC client type | Public |
| Client ID and Runtime `AllowedAudience` | `https://claude.ai/oauth/claude-code-client-metadata` |
| Issuer mode and expected issuer | Per provider, `https://id.dabase.com/application/o/agentcore-echo-claude/` |
| Grants | `authorization_code`, `refresh_token` |
| Scope mappings and Runtime `AllowedScopes` | `openid`, `offline_access` |
| Access and refresh token lifetimes | 5 minutes and 8 hours, respectively |
| Authorization flow | `default-provider-authorization-explicit-consent` |
| Invalidation flow | `default-provider-invalidation-flow` |
| Signing key | `authentik Self-signed Certificate` (RS256) |
| Application policy | `AgentCore Echo Claude login` requires username `ohendry`, a code challenge and method `S256`. The binding denies access on policy errors. |

Set the authorization redirect URI to **regex** matching. Claude chooses a
free port, so allow only the loopback hosts and the exact callback path.

```regex
^http://(localhost|127\.0\.0\.1):[1-9][0-9]{3,4}/callback$
```

**On a fresh installation**, check that the account `ohendry` exists and
that the names and client IDs in the Blueprint are available. The Blueprint
also manages the separate **AgentCore Echo Test** service client used by
the optional integration test. It does not create the human account.

From a checkout of the **gateway repository**, run the
[Blueprint helper](https://github.com/kaihendry/authentik-bedrock-gateway/blob/main/blueprint)
with SSH access to `five` and Docker Compose access in `~/authentik`.
Review the dry run before applying it.

```sh
./blueprint --dry-run
./blueprint --apply
```

On `five`, merge the exact OAuth metadata route from the linked Caddy file
into `~/authentik/id.dabase.com.conf` and the active copy at
`/etc/caddy/caddy.conf.d/id.dabase.com.conf`. Preserve the reverse proxy
to `127.0.0.1:9000` for all other paths. Validate and reload on `five`.

```sh
sudo caddy validate --config /etc/caddy/Caddyfile &&
  sudo caddy reload --config /etc/caddy/Caddyfile
```

### Verify discovery without credentials

Run these checks with `curl` and `jq` from the **Runtime repository** after
deployment. They read only public metadata and stack configuration.

```sh
url=$(./stack url)
curl -fsS "${url%\?*}/.well-known/oauth-protected-resource?qualifier=DEFAULT" |
  jq '{resource, authorization_servers}'
base=https://id.dabase.com
slug=agentcore-echo-claude
curl -fsS "$base/.well-known/oauth-authorization-server/application/o/$slug" |
  jq '{issuer, client_id_metadata_document_supported, code_challenge_methods_supported}'
curl -fsS "$base/application/o/$slug/.well-known/openid-configuration" |
  jq '{issuer, jwks_uri, scopes_supported}'
./stack status
./smoke
```

The authorization server should point to the Claude application. Both
discovery documents should show the same issuer, including the trailing
slash. Check for `true` and `S256` in the Caddy response and compare the
Runtime audience and scopes with the table above. If Claude reports that
dynamic registration is unsupported, check the Caddy route first. If the
Runtime trusts `agentcore-echo-806486808434`, it is in service mode.
Run `./stack deploy` to restore browser login.

## Test and deploy

Use Python 3, Bash and AWS CLI v2 with the signed-in `agentcore` profile.
The helper verifies account `806486808434` and region `eu-west-1` before
touching the stacks. The deploying role needs CloudFormation, IAM role
creation and passing, S3 and AgentCore Runtime permissions.

```sh
python3 -m unittest -v
./stack validate
./stack deploy
./stack status
./stack url
./smoke
```

The helper uploads only `server.py` and `skills/greeting/SKILL.md` in a
content-addressed ZIP. Edit the skill and redeploy to distribute an update.
Keep the two simple single-line frontmatter fields. A replacement Runtime
gets a different URL, so use `./stack url` after recreating it.
`./smoke` checks anonymous rejection and the OAuth challenge. It never
reads Claude credentials.

### Optional operator integration test

This procedure temporarily switches **only this Runtime** to the existing
Authentik service client. It interrupts browser access to `my-skills`.
Use it in a test window with SSH and Docker Compose access on five.
Restore the default browser authorizer even if the service test fails.

```sh
./stack deploy-service
./smoke --service
./stack deploy
./smoke
```

The service check runs inside Authentik on five. It verifies the live
Skills extension, manifest, file content and echo invocation. The secret
stays on five. Do not turn on shell tracing or log headers or tokens.

## Remove

```sh
claude mcp logout my-skills
claude mcp remove -s user my-skills
./stack delete
```

This removes the Runtime and role, the ZIP releases and the artifact bucket.
Leave the shared Authentik configuration and `my-mcp` alone.
