# Momentum Sense: running the agent on AgentCore and building the inbox

This guide covers the two steps that remain after the local build: moving the agent and its tools onto Amazon Bedrock AgentCore (step 10 in the [progress document](./Momentum%20Sense%20implementation%20progress.md)) and building the decision inbox (step 12). It assumes the `data/` folder is already in S3 and that everything is built in us-west-2.

API calls and formats below were checked against the AWS documentation on December 10, 2026. Section 10 lists the few points that could not be confirmed and should be tested first.

## 1. What moves where

The local code already has the same shape as the target. Each local piece maps to one AWS service.

| Local today | On AWS | What changes |
| --- | --- | --- |
| `data/` on disk | S3 (done) | The tool Lambda reads it from S3 at cold start |
| `src/tools.py`, six functions | One Lambda function behind AgentCore Gateway | A handler that dispatches on the tool name |
| Checks inside `propose_action` | AgentCore Policy on the Gateway, plus the same checks in code | One Cedar policy per tool |
| `src/agent.py` loop | A Strands agent on AgentCore Runtime | The loop is replaced by Strands; the system prompt is reused |
| `src/llm.py` through OpenRouter | Bedrock | Set the provider and model ids; Opus is not enabled in the sandbox |
| `data/state/state.json` | DynamoDB | `State` keeps its functions; the storage behind them changes |
| `lessons` in the state file | AgentCore Memory, or stay in DynamoDB | Optional; see section 8 |
| `src/approval.py` command line | A second Lambda behind API Gateway and Cognito | The inbox calls it; the agent cannot |

```text
Inbox (browser) --Cognito sign-in--> API Gateway --> approval Lambda ----> DynamoDB
        |                                  |
        |                                  +--> "replay" route --> AgentCore Runtime (Strands agent)
        |                                                                  |
        |                                                     AgentCore Gateway (MCP) + Policy
        |                                                                  |
        +---- reads decisions <---- DynamoDB <---- tool Lambda (six tools) <--- S3 data
```

The agent reaches data only through the Gateway. The approval Lambda is not a Gateway target, so the agent has no route to it at all.

## 2. Before starting

Check these first. Each one can block a later section.

```bash
aws sts get-caller-identity                          # the sandbox account
aws s3 ls s3://<bucket>/data/ --region us-west-2     # manifest.json, reference/, signals/, config/
aws iam get-role --role-name nxt-hack-app-role --query 'Role.AssumeRolePolicyDocument'
aws bedrock list-inference-profiles --region us-west-2 --query 'inferenceProfileSummaries[].inferenceProfileId'
```

- **The execution role.** The sandbox uses `nxt-hack-app-role` for execution roles. Its trust policy must name `lambda.amazonaws.com` (for the two Lambdas) and `bedrock-agentcore.amazonaws.com` (for Runtime and Gateway). If either is missing, ask the sandbox owner; nothing below works without it.
- **Role permissions needed:** read on the data bucket, read and write on the DynamoDB table, `bedrock:InvokeModel`, `lambda:InvokeFunction` on the tool Lambda (for the Gateway), and CloudWatch Logs.
- **Models.** The sandbox enables Claude models other than Opus. Pick a Sonnet and a Haiku id from the inference-profile list above and use those wherever this guide says `<sonnet-id>` and `<haiku-id>`.
- **Tools on the build machine:** AWS CLI, Python 3.13, and `uv` (used to build arm64 packages).

## 3. Code changes needed first

Four small changes make the local code safe to run in Lambda. None changes a decision.

**1. Let the data folder be set by an environment variable.** `decision_core.DATA` is found by walking up from the working directory. Add `MS_DATA_DIR` so Lambda can point it at `/tmp/data`:

```python
DATA = Path(os.environ["MS_DATA_DIR"]) if os.environ.get("MS_DATA_DIR") else next(...)   # existing line
```

**2. Stop relying on memory between tool calls.** `Toolbox` keeps `understood` and `evaluated` in Python dictionaries. Each Gateway call may reach a different Lambda instance, so those must be stored. Save both under the offer's key in DynamoDB and read them back at the start of `evaluate_candidates` and `propose_action`.

**3. Move `State` to DynamoDB.** Keep every function name. One table is enough:

| Partition key `pk` | Sort key `sk` | Holds |
| --- | --- | --- |
| `DECISION` | offer id | The decision document |
| `WORK` | offer id | The stored understanding and evaluation from change 2 |
| `BUDGET` | month | `committed_inr`, updated with a conditional write |
| `SEND` | segment id + time | One promotional send |
| `TRIGGER` | trigger id | When it last fired |
| `LESSON` | trigger id + time | One lesson line |
| `LOG` | time + offer id | One decision-log entry, never updated |

Commit budget with a condition (`committed_inr + :cost <= :limit`) so two approvals at the same moment cannot both pass. Decisions are a few kilobytes each, well under the 400 KB item limit.

**4. Give `propose_action` the cost as an input.** Policy can only see a tool's input arguments. Add an integer argument `cost_inr`; the tool refuses the call unless it equals the cost it computed. The Cedar policy in section 5 then caps that number. Use an integer, because Policy maps JSON `integer` to Cedar `Long`.

Also set these environment variables on the tool Lambda so the model steps use Bedrock without Opus:

```text
MS_PROVIDER=bedrock
MS_REASON_MODEL=<sonnet-id>    MS_REVIEW_MODEL=<sonnet-id>
MS_DRAFT_MODEL=<sonnet-id>     MS_WRITE_MODEL=<haiku-id>     MS_VISION_MODEL=<sonnet-id>
MS_DATA_DIR=/tmp/data          MS_BUCKET=<bucket>            MS_TABLE=momentum-sense
```

With `reason` and `review` both on Sonnet, the reviewer is no longer a stronger model than the writer. Keep the code checks in `drafts.py` as the hard stop.

## 4. The tool Lambda

One function serves all six tools. The Gateway passes the tool's arguments as the event and the tool name in the context.

```python
# lambda_tools.py
import os, boto3

def _sync_data():                                   # once per cold start
    s3, bucket = boto3.client("s3"), os.environ["MS_BUCKET"]
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix="data/"):
        for obj in page.get("Contents", []):
            if obj["Key"].endswith("/") or "/eval/" in obj["Key"] or "/state/" in obj["Key"]:
                continue
            dest = "/tmp/" + obj["Key"]
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            s3.download_file(bucket, obj["Key"], dest)

_sync_data()
from run_offer import Context          # imported after the data is in place
from state import State
from tools import Toolbox

BOX = Toolbox(Context(use_model=True), State())

def handler(event, context):
    full = context.client_context.custom["bedrockAgentCoreToolName"]      # e.g. "ms___get_offer"
    return BOX.call(full.split("___", 1)[1], event)
```

The poster image files are only needed if posters are re-read; the extracted text in `signals/posters/*.json` is enough for the tools, so the image folder can be skipped in `_sync_data`.

Build and create it. Dependencies must be built for Linux arm64.

```bash
mkdir -p build/tools && cp src/*.py lambda_tools.py build/tools/
uv pip install --python-platform aarch64-manylinux2014 --python-version 3.13 \
  --target build/tools --only-binary=:all: anthropic requests
(cd build/tools && zip -qr ../tools.zip .)

aws lambda create-function --region us-west-2 --function-name ms-tools \
  --runtime python3.13 --architectures arm64 --handler lambda_tools.handler \
  --role arn:aws:iam::<account>:role/nxt-hack-app-role \
  --timeout 120 --memory-size 1024 --zip-file fileb://build/tools.zip \
  --environment "Variables={MS_PROVIDER=bedrock,MS_BUCKET=<bucket>,MS_TABLE=momentum-sense,MS_DATA_DIR=/tmp/data,...}"
```

Set the timeout to at least 120 seconds: `understand_offer` and `create_draft` each wait on model calls.

**Test it before adding the Gateway.** A direct invoke has no Gateway context, so add a test path that reads the tool name from the event when the context is empty, then:

```bash
aws lambda invoke --function-name ms-tools --payload '{"_tool":"get_offer","offer_id":"SB01"}' \
  --cli-binary-format raw-in-base64-out out.json && cat out.json
```

## 5. Gateway and Policy

### Inbound sign-in for the Gateway

The Gateway accepts `CUSTOM_JWT`, `AWS_IAM` or `NONE`. Use `CUSTOM_JWT` with a Cognito user pool; the inbox needs the same pool in section 7. Create one app client for the agent with the client-credentials flow, and note the pool's discovery URL:

```text
https://cognito-idp.us-west-2.amazonaws.com/<pool-id>/.well-known/openid-configuration
```

### Create the Gateway and its target

```python
import boto3
cp = boto3.client("bedrock-agentcore-control", region_name="us-west-2")

gw = cp.create_gateway(
    name="momentum-sense", protocolType="MCP",
    roleArn="arn:aws:iam::<account>:role/nxt-hack-app-role",
    authorizerType="CUSTOM_JWT",
    authorizerConfiguration={"customJWTAuthorizer": {
        "discoveryUrl": "<discovery-url>", "allowedClients": ["<agent-client-id>"]}},
)

S = {"type": "string"}
def tool(name, description, required, **props):
    return {"name": name, "description": description,
            "inputSchema": {"type": "object", "properties": props, "required": required}}

cp.create_gateway_target(
    gatewayIdentifier=gw["gatewayId"], name="ms",
    targetConfiguration={"mcp": {"lambda": {
        "lambdaArn": "arn:aws:lambda:us-west-2:<account>:function:ms-tools",
        "toolSchema": {"inlinePayload": [
            tool("list_new_offers", "List competitor offers that have no decision yet.", []),
            tool("get_offer", "Read one offer: its messages and poster text.", ["offer_id"], offer_id=S),
            tool("understand_offer", "Understand one offer and match it to a trigger.", ["offer_id"], offer_id=S),
            tool("evaluate_candidates", "Cost and check each candidate action and apply the selection policy.", ["offer_id"], offer_id=S),
            tool("propose_action", "Record the decision. action_id and cost_inr must be the selected action's.",
                 ["offer_id", "action_id", "cost_inr", "justification"],
                 offer_id=S, action_id=S, cost_inr={"type": "integer"}, justification=S, concern=S),
            tool("create_draft", "Write customer copy for an offer pending approval.", ["offer_id"], offer_id=S),
        ]}}}},
    credentialProviderConfigurations=[{"credentialProviderType": "GATEWAY_IAM_ROLE"}],
)
```

Use the descriptions from `SPECS` in [tools.py](./src/tools.py); they are shortened here. The agent sees each tool as `ms___<tool>`, with three underscores. The MCP address is the Gateway's endpoint followed by `/mcp`.

### Policy

Policy is default-deny once it enforces: a tool with no `permit` cannot be called. Each policy names one tool and this Gateway's ARN; wildcard actions are not supported.

```python
engine = cp.create_policy_engine(name="momentum_sense_policy", description="Limits on the agent's tools")

GW = gw["gatewayArn"]
def permit(tool_name, when=""):
    return (f'permit(principal is AgentCore::OAuthUser, action == AgentCore::Action::"ms___{tool_name}", '
            f'resource == AgentCore::Gateway::"{GW}"){when};')

policies = {t: permit(t) for t in ("list_new_offers", "get_offer", "understand_offer", "evaluate_candidates", "create_draft")}
policies["propose_action"] = permit("propose_action", " when { context.input.cost_inr <= 2500000 }")

for name, cedar in policies.items():
    cp.create_policy(policyEngineId=engine["policyEngineId"], name=f"allow_{name}",
                     validationMode="FAIL_ON_ANY_FINDINGS", definition={"cedar": {"statement": cedar}})
```

Attach the engine to the Gateway with `policyEngineConfiguration={"arn": engine["policyEngineArn"], "mode": "LOG_ONLY"}` on `update_gateway`. Run a few offers in `LOG_ONLY`, read the decisions in the logs, then switch to `ENFORCE`.

What each layer stops:

| Limit | Enforced by |
| --- | --- |
| A play above Rs 25,00,000 | Policy on `propose_action` |
| Any tool not in the list, including approval | Policy default-deny; approval is also not a Gateway target |
| A different action from the one selected, a second decision for an offer, a wrong `cost_inr` | Tool code |
| Budget left, messages per member, cooldowns | Tool code and the approval Lambda, from DynamoDB |

Policy sees one call at a time, so running totals stay in code.

### Test the Gateway alone

Get a token from Cognito with the agent client's id and secret, then list and call tools with a plain request before involving the agent:

```bash
curl -s -X POST "<gateway-endpoint>/mcp" -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"ms___get_offer","arguments":{"offer_id":"SB01"}}}'
```

## 6. The agent on Runtime

The Strands agent replaces the loop in `agent.py`. It reuses the same system prompt and gets its tools from the Gateway.

```python
# main.py
import os, requests
from bedrock_agentcore.runtime import BedrockAgentCoreApp
from strands import Agent
from strands.models import BedrockModel
from strands.tools.mcp.mcp_client import MCPClient
from mcp.client.streamable_http import streamablehttp_client
from agent_prompt import SYSTEM                      # the SYSTEM text from src/agent.py

app = BedrockAgentCoreApp()

def token():
    r = requests.post(os.environ["COGNITO_TOKEN_URL"], data={"grant_type": "client_credentials"},
                      auth=(os.environ["AGENT_CLIENT_ID"], os.environ["AGENT_CLIENT_SECRET"]), timeout=10)
    return r.json()["access_token"]

@app.entrypoint
def invoke(payload):
    offer_id = payload["offer_id"]
    mcp = MCPClient(lambda: streamablehttp_client(os.environ["GATEWAY_MCP_URL"],
                                                  headers={"Authorization": f"Bearer {token()}"}))
    with mcp:
        agent = Agent(model=BedrockModel(model_id=os.environ["AGENT_MODEL"], region_name="us-west-2"),
                      system_prompt=SYSTEM, tools=mcp.list_tools_sync())
        result = agent(f"Handle offer {offer_id}.")
    return {"offer_id": offer_id, "reply": str(result)}

if __name__ == "__main__":
    app.run()
```

Tell the agent in the prompt that tool names carry the `ms___` prefix. Keep the client secret in Secrets Manager if the sandbox allows it, not in a plain environment variable.

Test locally first: `python main.py`, then `curl -X POST localhost:8080/invocations -d '{"offer_id":"SB01"}'`.

### Deploy with direct code deployment

```bash
uv pip install --python-platform aarch64-manylinux2014 --python-version 3.13 \
  --target deployment_package --only-binary=:all: bedrock-agentcore strands-agents mcp requests
(cd deployment_package && zip -qr ../deployment_package.zip .)
zip deployment_package.zip main.py agent_prompt.py
aws s3 cp deployment_package.zip s3://<bucket>/runtime/momentum_sense/deployment_package.zip
```

```python
rt = cp.create_agent_runtime(
    agentRuntimeName="momentum_sense",
    agentRuntimeArtifact={"codeConfiguration": {
        "code": {"s3": {"bucket": "<bucket>", "prefix": "runtime/momentum_sense/deployment_package.zip"}},
        "runtime": "PYTHON_3_13", "entryPoint": ["main.py"]}},
    networkConfiguration={"networkMode": "PUBLIC"},
    roleArn="arn:aws:iam::<account>:role/nxt-hack-app-role",
    environmentVariables={"GATEWAY_MCP_URL": "...", "AGENT_MODEL": "<sonnet-id>", "COGNITO_TOKEN_URL": "...",
                          "AGENT_CLIENT_ID": "...", "AGENT_CLIENT_SECRET": "..."},
)
```

There is no waiter; poll `get_agent_runtime` until the status is `READY`. To ship a new version, upload the zip again and call `update_agent_runtime` with the same artifact block. Limits: 250 MB zipped, 750 MB unzipped.

The AgentCore CLI does the same with `agentcore create`, `agentcore deploy` and `agentcore invoke`, but it creates its own IAM roles. Use the boto3 route above if the sandbox does not allow that.

### Invoke

```python
import json, uuid, boto3
dp = boto3.client("bedrock-agentcore", region_name="us-west-2")
r = dp.invoke_agent_runtime(agentRuntimeArn=rt["agentRuntimeArn"], qualifier="DEFAULT",
                            runtimeSessionId=str(uuid.uuid4()) + "-ms",          # at least 33 characters
                            payload=json.dumps({"offer_id": "SB01"}))
print(r["response"].read().decode())
```

**Done when:** `SB01` through the deployed agent leaves the same decision in DynamoDB as the local run (A06, Rs 19,06,373, pending approval), and the tool Lambda's log shows the four or five tool calls.

**Checkpoint:** if the agent is not running on Runtime three hours after starting this section, run `main.py` on Lambda or ECS and keep the Gateway and Policy. If the Gateway is the part that stalls, give the Strands agent the six functions directly as local tools and keep the checks in tool code.

## 7. The inbox

The inbox is a web page that reads decisions and calls the approval function. It never talks to the agent's tools.

### API

One Lambda (`ms-inbox-api`) behind an API Gateway HTTP API, with a Cognito JWT authoriser on every route.

| Route | Does | Code behind it |
| --- | --- | --- |
| `GET /decisions` | All decisions, newest first; filter by status | `State` read |
| `GET /decisions/{offer_id}` | One decision, with a signed link to its poster image | `State` read, S3 presign |
| `POST /decisions/{offer_id}/approval` | Approve, edit or reject | `approval.approve()` |
| `GET /log` | The decision log | `State.read_log()` |
| `GET /summary` | Fixed date, budget left by month, next calendar rule, counts by status | `State`, `budget.json`, `key_dates.json` |
| `POST /replay` | Run the agent on the offers that have no decision yet | `invoke_agent_runtime`, one call per offer |

Two rules for the approval route:

- **The approver's name and role come from the sign-in token, not from the request body.** Put each user in one Cognito group named after a role in R01 (Loyalty Marketing Manager, Director of Marketing, VP Marketing and Finance) and read `cognito:groups` in the Lambda. The body carries only `outcome`, `reason` and, for an edit, `action_id`.
- **Return refusals as they are.** `approve()` raises an error naming the rule (R01, R02, R03, R04 or a cooldown). Send it back with status 409 so the card can show it.

`/replay` should return at once and let the page poll `GET /decisions`, because a full run takes minutes. Invoke the Lambda asynchronously for that route.

### Page

Build it against the decision shape in the progress document and the 31 decisions already in `data/state/state.json`. Loading that file into the table gives the page real content before the agent is deployed.

| Part | Fields it shows |
| --- | --- |
| Header | `as_of`, budget left for the month, the next calendar rule |
| Feed | `offer_id`, `brand`, `summary`, `status`, `recommended_action_name`, `cost_inr`; ordered by first seen; a replay button |
| Card: what happened | `summary`, the poster image, `evidence`, `offer_dates`, `understanding` |
| Card: what we recommend | `trigger_name`, `recommended_action_name`, `justification`, `audience.basis`, `proposed_start`, `covered_by` when present |
| Card: the options | Each row of `candidates`: cost, `ok`, `blocks`, `flags`, `expected_return` labelled "modelled estimate" |
| Card: the copy | `draft.copy` by channel, `draft.status`, `draft.findings`, who wrote and reviewed it |
| Card: sign-off | `approval_tier`, `confidence`, `flags`, then approve, edit and reject, each with a required reason |
| Log | Every entry from `GET /log`, refused approvals included |

Show a negative-return flag and an "Agent concern" flag prominently; they are the two things an approver most needs to see. Disable the approve button when the signed-in role is below `approval_tier`; the server refuses it anyway.

Host the page as static files in S3, with CloudFront if the sandbox allows it. Running it from a laptop against the deployed API is enough for a demo.

**Done when:** the demo runs from the page without a terminal: replay, open a card, approve one play, see the budget fall, try to approve a second play on the same trigger and see the cooldown refusal, reject one with a reason, and find all of it in the log.

## 8. Memory (optional)

Lessons are short lines keyed by trigger and action, and `decide()` looks them up by exact key. DynamoDB already does that well, so AgentCore Memory is not required for the product to work. Add it only if showing the service matters.

If it is added: create a memory with the CLI (`agentcore add memory --name ... --strategies SEMANTIC`), write each lesson as an event with `MemorySessionManager(...).create_memory_session(actor_id=<trigger id>, ...).add_turns(...)`, and read back with `search_long_term_memories(query=..., top_k=3)`. Long-term records appear some time after the event is written, so keep the DynamoDB copy as the source for `rejected_default()`.

## 9. Order of work and checks

| Order | Work | Check before moving on |
| --- | --- | --- |
| 1 | Section 2 checks; the four code changes in section 3 | Local tests still pass; `agent.py --no-model` gives the same 31 decisions with DynamoDB as the store |
| 2 | Tool Lambda | Direct invoke of `get_offer` and `evaluate_candidates` returns the local result |
| 3 | Cognito pool; Gateway and target | `tools/list` shows six tools; `ms___get_offer` returns SB01 |
| 4 | Policy in `LOG_ONLY`, then `ENFORCE` | A `propose_action` call with `cost_inr` above the cap is denied |
| 5 | Strands agent locally, then on Runtime | SB01 gives the same decision as the local run |
| 6 | Inbox API, then the page | The demo script in section 7 |
| 7 | Memory, if time allows | A rejected play's lesson appears in the next justification |

Orders 2 to 5 and order 6 can run side by side once order 1 is done, because both sides meet only at the DynamoDB table.

## 10. Points to confirm early

These were not confirmed from the documentation or depend on the sandbox.

- **Whether `nxt-hack-app-role` can be assumed by Lambda and by AgentCore, and has the permissions in section 2.** Everything depends on it.
- **Whether AgentCore Policy and Memory are enabled in the sandbox in us-west-2.** The documentation read did not list regions. If Policy is not available, the cost cap in tool code already does the same job.
- **The Gateway role's permission to call the Lambda.** The documentation says the Gateway needs access but does not show the statement; `lambda:InvokeFunction` on the function is the expected one.
- **The entrypoint and invoke code in section 6.** `BedrockAgentCoreApp`, `@app.entrypoint` and `invoke_agent_runtime` follow the SDK's standard pattern, but the pages read did not show them in full. Test locally on port 8080 first.
- **Bedrock model ids.** Use the ids the sandbox lists; do not copy the OpenRouter ids from `llm.py`.
- **`llm.py` on Bedrock uses the `anthropic` package's Bedrock client.** If the sandbox blocks that route, switch the Bedrock branch of `ask()` to the boto3 `converse` call; nothing else in the code changes.

## Sources

- [Direct code deployment for Python](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-get-started-code-deploy-python.html)
- [Get started with the AgentCore CLI](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-get-started-cli.html)
- [Add a Lambda target to a Gateway](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-add-target-lambda.html)
- [Define the gateway target configuration](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-add-target-api-target-config.html)
- [create_gateway, boto3 reference](https://docs.aws.amazon.com/boto3/latest/reference/services/bedrock-agentcore-control/client/create_gateway.html)
- [Call a tool through the Gateway](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-using-mcp-call.html)
- [Create a policy engine](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy-create-engine.html)
- [Add policies to the policy engine](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/add-policies-to-engine.html)
- [Policy scope](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy-scope.html), [conditions](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy-conditions.html) and [getting started](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy-getting-started.html)
- [Get started with AgentCore Memory](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/memory-get-started.html)
