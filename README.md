# Greeting skill on Bedrock AgentCore Runtime

This MCP server delivers [a greeting skill](skills/greeting/SKILL.md) and an
`echo` tool. Claude loads the skill, writes a greeting and calls the tool.
The server runs no model. The existing [AgentCore Gateway demo](https://github.com/kaihendry/authentik-bedrock-gateway)
continues to serve `my-mcp` separately.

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
- Both demos share the Authentik provider, issuer, audience and access policy.
  A valid browser token for one demo may also authorize the other. The
  [gateway repo](https://github.com/kaihendry/authentik-bedrock-gateway#why-adding-just-the-url-works)
  owns the Authentik Blueprint and Caddy discovery route. Keep them in place
  while either demo is in use. No new provider or client secret is required.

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
