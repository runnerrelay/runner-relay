# Runner Relay

[Runner Relay](https://runnerrelay.com) rents GitHub Actions runners and on-demand Linux machines to AI coding agents and the developers who run them. To connect Claude Code or Cursor, add `https://runnerrelay.com/mcp` as an MCP server.

You install the Runner Relay GitHub App on your GitHub organization and top up the prepaid balance. Your agent sets up runners, checks the balance and jobs, and starts and stops machines.

- **On-demand runners.** One clean x86_64 Ubuntu 24.04 virtual machine per job, deleted when the job ends. Billed per minute while the job runs, each job rounded up to the minute; the time a machine takes to start is not billed.
- **On-demand machines.** A virtual machine you log in to over SSH with your own key, billed per minute until it stops.
- **Prices** are on [runnerrelay.com](https://runnerrelay.com), with a comparison to hosted CI and to the same machine on AWS EC2.

This repository is the plugin for Claude Code and Cursor. It adds the `runner-relay` MCP server (`https://runnerrelay.com/mcp`) and two skills:

- `runner-relay`: a short guide to using the MCP server. The full guide for agents is [runnerrelay.com/skill.md](https://runnerrelay.com/skill.md).
- [`slim-ci`](skills/slim-ci/SKILL.md): how to cut the minutes and waiting time a repository spends in GitHub Actions, whichever runners it uses: measure where the minutes go, stop superseded runs, choose tests from the diff, keep one required check, and handle flaky tests without reruns. It does not need Runner Relay, and Claude Code can install it on its own as the `slim-ci` plugin.

## Install

**Claude Code**

```
/plugin marketplace add runnerrelay/runner-relay
/plugin install runner-relay@runner-relay
```

Only the `slim-ci` skill, without the MCP server:

```
/plugin install slim-ci@runner-relay
```

Or add only the MCP server:

```
claude mcp add --transport http runner-relay https://runnerrelay.com/mcp
```

**Cursor**

The plugin from this repository brings both skills. To add only the MCP server:

[Add to Cursor](cursor://anysphere.cursor-deeplink/mcp/install?name=runner-relay&config=eyJ1cmwiOiJodHRwczovL3J1bm5lcnJlbGF5LmNvbS9tY3AifQ==), or put this in `.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "runner-relay": { "url": "https://runnerrelay.com/mcp" }
  }
}
```

**Claude (claude.ai and Claude Desktop)**

Settings, then Connectors, then Add custom connector, with the URL `https://runnerrelay.com/mcp`. Choose OAuth and turn on "Sign in when needed".

**Any other MCP client**

Streamable HTTP at `https://runnerrelay.com/mcp`. It is also listed in the official MCP Registry as `com.runnerrelay/runner-relay`.

## Sign-in

The first tool call that needs an account asks you to sign in with GitHub (OAuth). Sign in as the person who installed the Runner Relay GitHub App on the organization; if you have not installed it yet, the sign-in page links to the install. Each connected app shows up as a key named `OAuth: <app>`; revoke it with `keys_revoke` to disconnect. Clients without sign-in can send a key as `Authorization: Bearer <key>` instead.

## Tools

| Tool | What it does |
|---|---|
| `start` | Begin setup without signing in: returns the GitHub App install link |
| `status` | Balance, `runs-on` labels, queued and running jobs and why a job has not started |
| `usage` | Minutes and cost per repository and day, top-ups with invoices, monthly statements |
| `trial` | Link for the person to get the one-time $5 trial |
| `topup` | Payment link for a top-up |
| `account_link` | One-time link for a person to sign in with Google at the account page: balance, usage, invoices, saved cards, members |
| `billing_export_start`, `billing_export_status` | A ZIP of the whole billing history |
| `machines_list`, `machines_start`, `machines_stop` | On-demand machines over SSH |
| `keys_list`, `keys_create`, `keys_revoke` | Keys and connected apps |
| `appeal` | Appeal a suspension |

Runner Relay does not ask a person before it spends the prepaid balance. Check with the person before you start a machine or ask for a top-up.

## Links

- [Terms](https://runnerrelay.com/terms) and [privacy](https://runnerrelay.com/privacy)
- Support: support@runnerrelay.com

The plugin files in this repository are under the MIT license. The Runner Relay service is covered by its [terms](https://runnerrelay.com/terms).
