# Deploying Momentum Sense with AWS CDK

One command deploys the whole stack, `MomentumSense-<env>`, as a single CloudFormation stack. It replaces the hand-run steps in the [AgentCore deployment guide](../Momentum%20Sense%20AgentCore%20deployment%20guide.md) and `scripts/deploy_inbox.py`. Those scripts still work and are unchanged.

```bash
.venv/bin/pip install -r infra/requirements.txt     # plus Node.js for the CDK CLI (brew install node)
.venv/bin/python infra/deploy.py                    # build, deploy, demo users, frontend
```

## What the stack creates

| Part | AWS service | Wired to |
| --- | --- | --- |
| `data/` (without `state/` and `eval/`) | S3 data bucket, uploaded on every deploy | The Lambdas sync it on cold start (`MS_BUCKET`) |
| State | DynamoDB (`pk`/`sk`, on-demand, point-in-time recovery) | `MS_TABLE` on every Lambda |
| Sign-in | Cognito user pool: inbox client (people), agent client (client credentials, scope `ms-gateway/invoke`), hosted domain for the token URL | API authoriser, Gateway authoriser, Runtime |
| `lambda_tools.py` | Lambda `<prefix>-tools` | Gateway target |
| Tools for the agent | AgentCore Gateway (MCP, Cognito JWT) plus target `ms`, with tools read from `SPECS` in `src/tools.py` | Runtime (`GATEWAY_MCP_URL`) |
| Guardrails | AgentCore Policy engine with one Cedar `permit` per tool; `propose_action` capped at `policy_cost_cap_inr` | Gateway (`policy_mode`) |
| `main.py` agent | AgentCore Runtime, from a code zip | Inbox Lambda (`AGENT_RUNTIME_ARN`) |
| Models | Bedrock: no resource, only model IDs (`agent_model`, `tool_models`) and `bedrock:InvokeModel` | Runtime and tools Lambda |
| Lessons | AgentCore Memory (optional) | `MS_MEMORY_ID` |
| `src/inbox_api.py` | Lambda `<prefix>-inbox-api` behind an API Gateway HTTP API; every route needs a Cognito JWT | Frontend |
| Live feed | Lambda `<prefix>-live-ingest` on an EventBridge schedule, with a DLQ; archives each poll to `s3://<data>/live/raw/` | Alarms |
| Alerts | CloudWatch alarms on tool, inbox and ingest errors and on DLQ depth; SNS email if `alert_email` is set | |
| `frontend/` | S3 and CloudFront (private bucket, origin access control, single-page-app fallback) | Built against the stack's outputs |

## Configuration

Every setting is in `infra/config/<env>.json`; there is no hand-copied `.env.agentcore`. To add another environment, copy `dev.json` to `prod.json`, change `stack_name` and `prefix`, then run `deploy.py --env prod`.

| Key | Meaning |
| --- | --- |
| `execution_role_name` | Imports an existing role, such as the sandbox's `nxt-hack-app-role`. The stack then creates **no IAM roles or policies**. Set it to `null` to let the stack create one role with exactly the grants each part needs. |
| `use_cdk_bootstrap` | `false`: no `cdk bootstrap` is needed, because bootstrapping creates roles. `deploy.py` creates a plain asset bucket, and CloudFormation runs with your own credentials. Set it to `true` in accounts where bootstrapping is allowed. |
| `agent_model`, `tool_models` | Bedrock inference-profile IDs. Every model call uses Opus. Opus must be enabled for the account in Bedrock; if it is not, calls fail with an access error and these three ids can be set back to `us.anthropic.claude-sonnet-5-5`. |
| `policy_mode`, `policy_cost_cap_inr` | `ENFORCE` or `LOG_ONLY`; the largest `cost_inr` the agent may propose. |
| `memory_enabled`, `live_ingest.enabled` | Optional parts. |
| `instagram_secret_name` | When set, `deploy.py` stores `IG_ACCESS_TOKEN` (taken from the environment or `.env.agentcore`) in Secrets Manager, and the Lambdas receive it through a CloudFormation dynamic reference. When `null` (for accounts that can't create secrets), the token goes to the Lambdas directly as an environment variable. |
| `alert_email` | Sends alarm emails through SNS. |

## With the sandbox role

When `execution_role_name` is set, the role must already have the following:

- **Trust:** `lambda.amazonaws.com` and `bedrock-agentcore.amazonaws.com`.
- **Access:**
  - S3 read and write on the data bucket;
  - DynamoDB read and write;
  - `bedrock:InvokeModel`;
  - `lambda:InvokeFunction` on `<prefix>-tools` and `<prefix>-inbox-api`;
  - `bedrock-agentcore:InvokeAgentRuntime` and the Memory event APIs;
  - CloudWatch Logs.

These are the same permissions the guide's section 2 lists. The data-upload helper Lambda also runs as this role, so the role needs read access to the asset bucket.

## Commands

```bash
.venv/bin/python infra/deploy.py --synth            # package and synthesize only; no AWS changes
.venv/bin/python infra/deploy.py --skip-frontend    # infrastructure only
.venv/bin/python infra/deploy.py --skip-build       # reuse build/cdk/*.zip
.venv/bin/python infra/deploy.py --destroy          # delete the stack (the S3 data bucket, table and user pool are retained)
.venv/bin/python -m pytest tests/test_infra.py      # synthesizes with placeholder zips and checks the wiring
```

Stack outputs are written to `infra/cdk-outputs-<env>.json`; `WebUrl` is the inbox.

## Points to check on the first deploy

- **`GatewayUrl`.** It is passed to the Runtime as `GATEWAY_MCP_URL` unchanged. It should already end in `/mcp`; if it does not, append `/mcp` in `momentum_stack.py`.
- **The Cedar policies.** They use `IGNORE_ALL_FINDINGS` because the validator flags every per-tool `permit` as "Overly Permissive" (the Gateway's Cognito JWT authorizer already limits callers). Policy names are unique per account, ignoring case, so they carry the stack prefix (`ms_dev_allow_*`) to avoid clashing with hand-deployed `allow_*` policies.
- **The Cognito domain prefix.** It must be globally unique. It defaults to `<prefix>-<account>`; override it with `cognito_domain_prefix`.

## Checking the deployed app by hand

Every address is in `infra/cdk-outputs-<env>.json` (written by `deploy.py`), and in the CloudFormation console
under the stack's **Outputs** tab.

1. **Stack.** CloudFormation console, region us-west-2, stack `MomentumSense-dev`: status `CREATE_COMPLETE` or
   `UPDATE_COMPLETE`. The **Resources** tab lists everything the stack owns.
2. **Frontend.** Open `WebUrl` and sign in with a demo user. `deploy.py` prints the usernames and passwords once,
   on the run that creates them. To set a new password:
   `aws cognito-idp admin-set-user-password --user-pool-id <UserPoolId> --username <user> --password '<new>' --permanent`
3. **API.** `curl -i <ApiUrl>/decisions` returns `401`, which shows the Cognito JWT check is on.
4. **Agent.** In the inbox, **Replay** (Director of Marketing or above) runs the agent on each new offer.
   Alternatively, in the AgentCore console open **Runtimes**, then `ms_dev_agent`, then **Test**, with
   `{"offer_id": "SB01"}`. Expected result: A06, Daypart points boost, Rs 19,06,373.
5. **Logs.** CloudWatch log groups `/aws/lambda/ms-dev-inbox-api`, `/aws/lambda/ms-dev-tools`,
   `/aws/lambda/ms-dev-live-ingest`, and the runtime's group under `/aws/bedrock-agentcore/runtimes/`.
6. **Live ingest.** Runs every 30 minutes. Each run writes a JSON file to `s3://<DataBucket>/live/raw/YYYY/MM/DD/`.
   To run it now: `aws lambda invoke --function-name ms-dev-live-ingest /dev/stdout`.

Redeploy after a code change with `.venv/bin/python infra/deploy.py` (add `--skip-users` to leave Cognito alone).
Remove everything with `.venv/bin/python infra/deploy.py --destroy`. Note that the data bucket, table and user
pool are kept, because `retain_data` is true.
