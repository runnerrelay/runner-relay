---
name: runner-relay
description: Run GitHub Actions jobs on Runner Relay's per-minute Linux runners, and start on-demand machines over SSH, through the runner-relay MCP server. Use it when the user asks to move their own repository's or organization's CI to Runner Relay, to check its balance, usage or jobs, or asks what Runner Relay is.
---

# Runner Relay

Runner Relay rents GitHub Actions runners and on-demand Linux machines that an agent sets up and runs by itself. The tools come from the `runner-relay` MCP server at `https://runnerrelay.com/mcp`, which this plugin adds.

The full, current guide is https://runnerrelay.com/skill.md. Read it before setting up an account; it has the prices, the labels and every step.

## How it works

1. The first tool call that needs an account asks the person to sign in with GitHub. The person who installs the Runner Relay GitHub App on an organization is the one who can sign in for it. If they have not installed it yet, the sign-in page gives the install link. Installing the App is the registration; there is no other signup.
2. Call `status` to see the balance, the `runs-on` labels, and queued and running jobs with the reason a job has not started.
3. In the workflows the person chose, set `runs-on` to one of those labels and push. Runner Relay never moves a job on its own and never edits a repository.
4. `usage` reports minutes and cost per repository and day. `billing_export_start` and `billing_export_status` build a ZIP of the whole billing history. `machines_start`, `machines_list` and `machines_stop` run an on-demand machine you log in to over SSH. `keys_list`, `keys_create` and `keys_revoke` manage keys; revoking an `OAuth:` key disconnects that app.
5. `account_link` returns a one-time link (24 hours) for a person to open the account page at https://runnerrelay.com/account and sign in with Google. Members see the balance, usage, top-ups, invoices and saved cards, can top up, and can invite other members. Give the link only to someone who should see the account's billing.

## Slow or expensive CI

If the person wants CI to cost less or finish sooner, read https://runnerrelay.com/skills/slim-ci.md first: most minutes usually go to runs that were superseded or tests the change did not need. Faster or more runners help when jobs wait in the queue.

## Guardrails are yours

Runner Relay does not ask a person before it spends the prepaid balance. Check with the person before you start an on-demand machine or ask for a top-up, and do not change a repository's CI unless the person asked for it.

## Contact

support@runnerrelay.com. Terms: https://runnerrelay.com/terms. Privacy: https://runnerrelay.com/privacy.
