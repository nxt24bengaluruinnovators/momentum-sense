# Momentum Sense: live feed, pending work on AWS

December 11, 2026

The live feed (real Instagram posts and news headlines, read by the agent when an approver presses Run agent) is built and runs on a laptop. **None of it is on AWS.** This note lists what is still to do there, in the order to do it, for the engineer who will deploy. The feature itself is described in section 13 of the [implementation progress](./Momentum%20Sense%20implementation%20progress.md#13-live-feed-build-log).

Nothing below has been run. The machine the feature was built on has no AWS credentials and no `.env.agentcore`. Commands follow the patterns already used for this stack in section 12 of the implementation progress; check each one before running it.

## 1. Summary

| # | Work | Kind | Needed for a deployed demo? |
| --- | --- | --- | --- |
| 1 | Commit and push the code | Git | Yes |
| 2 | Add the Instagram token to `.env.agentcore` | Setting | Yes |
| 3 | Redeploy `ms-inbox-api` with `scripts/deploy_inbox.py` | Deploy | Yes |
| 4 | Redeploy `ms-tools` by hand | Deploy | Yes |
| 5 | Check IAM and network access | Check | Yes |
| 6 | Decide the business date (`now`) | Decision | Yes, if the demo is not on December 10 |
| 7 | Serve the new frontend against the deployed API | Deploy | Yes |
| 8 | Run the verification sequence | Check | Yes |
| 9 | Record a failed agent run on AWS | Code | Recommended |
| 10 | Test the DynamoDB path | Code | Recommended |
| 11 | Move the token to Secrets Manager and narrow its scope | Hardening | After the demo |
| 12 | Set up AgentCore Observability (section 5) | Setup and deploy | Recommended; it is how a failed run is diagnosed |

What does **not** need to change: the AgentCore Gateway, the Policy, the agent on Runtime (`main.py`, `agent_prompt.py`), the Cognito pool and its users, the DynamoDB table definition, and the data in S3 (except item 6). The feature adds no tool, so the Gateway's tool list and the Policy's rules are the same.

## 2. How the feature runs on AWS

It helps to know which component does what, because the feature touches two Lambdas.

| Step | Component | What happens |
| --- | --- | --- |
| The page asks for the feed | `ms-inbox-api`, `GET /feed` | Calls the Instagram Graph API and Google News, then adds each row's run status from DynamoDB |
| An approver presses Run agent | `ms-inbox-api`, `POST /feed/run` | Writes the live offer to DynamoDB (`pk=LIVE`), then invokes itself asynchronously for that offer |
| The agent runs | `ms-inbox-api` (async) calls the `momentum_sense` Runtime | The Strands agent calls the six tools through the Gateway |
| Each tool call | `ms-tools` | Reads the live offer from DynamoDB, does the work, and writes the step trail to the offer's `WORK` item |
| The page polls | `ms-inbox-api`, `GET /feed` | Returns the steps so far and, when it exists, the decision |

So `ms-inbox-api` needs the new routes, the token and internet access, and `ms-tools` needs the new code to see a live offer at all. If only one is redeployed, the feed will show but every run will fail with "unknown offer_id".

## 3. Steps

### Step 1. Commit and push

All changes are uncommitted in a working folder on `main`.

- New: `src/live_feed.py`, `tests/test_live_feed.py`.
- Changed: `src/inbox_api.py`, `src/tools.py`, `src/state.py`, `src/understand_offer.py`, `src/run_offer.py`, `src/agent.py`, `scripts/deploy_inbox.py`, three files under `frontend/src/`, and two documents.

Commit on a branch and open a pull request, so the person who deploys builds from reviewed code. Do not commit `.env`.

### Step 2. Add the token to `.env.agentcore`

`deploy_inbox.py` now copies `IG_ACCESS_TOKEN` to the Lambda when the file has it. Add one line:

```
IG_ACCESS_TOKEN=<the Instagram token>
```

Notes on the token:

- It is a user token for the app `nxt24innovator`, linked to the Instagram account `@nxt24innovate`. It expires on February 8, 2027.
- `IG_USER_ID` is optional. Without it, the Lambda looks the account up from the token once per container. To save that call, add `IG_USER_ID=17841479888884894`; the script does not copy this variable yet, so set it on the Lambda by hand or add it to `managed_vars` beside the token.
- Without the token the feed still works and shows news only, with one error line on the page.

### Step 3. Redeploy `ms-inbox-api`

```bash
.venv/bin/python scripts/deploy_inbox.py
```

What this run changes:

- **Code.** The zip is rebuilt from `src/*.py`, so it picks up `live_feed.py` and the changed modules.
- **Routes.** `GET /feed` and `POST /feed/run` are created on the HTTP API, both behind the Cognito authorizer. Existing routes are left alone.
- **Environment.** `IG_ACCESS_TOKEN` is merged into the Lambda's variables. Variables set by hand are kept.

Things to watch:

- The script also writes `frontend/.env.local` and may print demo passwords if it creates users. It is written to be safe to re-run, but read its output.
- The Lambda's timeout stays at 300 seconds, which the agent run needs.

### Step 4. Redeploy `ms-tools`

It has no deploy script. Package it the same way as before:

```bash
rm -rf build/tools && mkdir -p build/tools && cp src/*.py lambda_tools.py build/tools/
uv pip install --python-platform aarch64-manylinux2014 --python-version 3.13 \
  --target build/tools --only-binary=:all: anthropic requests
(cd build/tools && zip -qr ../tools.zip .)
unzip -l build/tools.zip | grep -E "live_feed.py|tools.py|state.py"     # all three must be listed
aws lambda update-function-code --region us-west-2 --function-name ms-tools --zip-file fileb://build/tools.zip
aws lambda wait function-updated --region us-west-2 --function-name ms-tools
```

No environment variable changes. `ms-tools` does not call Instagram or Google, so it does not need the token.

Two behaviour changes arrive with this code, for pack offers as well as live ones:

- Every tool call now writes a step record to the offer's `WORK` item, before and after the call. That is two extra DynamoDB writes per tool call.
- Each tool call starts with one DynamoDB query for `pk=LIVE`, to learn which live offers exist.

### Step 5. Check IAM and network access

| Check | Why | How |
| --- | --- | --- |
| `ms-tools` may run `dynamodb:Query` on the table | `State.live()` is a query. `ms-tools` used `GetItem` and `PutItem` before; it may never have needed `Query` | Invoke `get_offer` directly after step 4 (see step 8). An `AccessDeniedException` means the role needs `dynamodb:Query` |
| `ms-inbox-api` may invoke itself | `POST /feed/run` uses the same async self-invocation as replay | Already needed by replay, so it should be in place |
| `ms-inbox-api` can reach the internet | It calls `graph.facebook.com` and `news.google.com` | A Lambda outside a VPC has internet access. If it was put in a VPC, it needs a NAT gateway. `GET /feed` returning rows proves it |
| API Gateway's 30-second limit | `GET /feed` on a cold container syncs data from S3, then makes 11 outbound calls | The calls run in parallel and took a few seconds locally. If the first call times out, call it again; the container is then warm |

### Step 6. Decide the business date

`data/config/runtime.json` fixes `now` at December 10, 2026, 07:00 IST. Every rule that depends on time uses it: trigger windows, send hours, lead times, freeze days, offer expiry.

- A live post from a later day is "in the future" for the rules. A dated offer in it may fail its window check for the wrong reason.
- Moving `now` to the real date fixes that, but it also changes the 31 pack offers. Several of them have offers that end in December, so their decisions and the published figures (SB01 at Rs 19,06,373, the Rs 62.2 lakh total) may change on a replay.

Choose one before the demo:

| Option | Effect |
| --- | --- |
| Keep December 10 | Pack decisions stay as published. Live items are read as if it were December 10. Good enough if the demo shows posts without near dates |
| Move `now` to the demo date | Live items are judged correctly. Reset the table and replay the 31 offers first, and expect some to change |

If `now` changes, upload the file: `aws s3 sync data/ "s3://$MS_BUCKET/$MS_BUCKET_PREFIX" --region us-west-2` with the same exclusions as before (never `data/state/`), then wait for new Lambda containers or redeploy so they sync again.

### Step 7. Serve the new frontend

The page is the React app in `frontend/`. The Live Feed tab is in the source, so the deployed page needs rebuilding or the dev server restarting.

- With `frontend/.env.local` in place (written by step 3), run `npm run dev` in `frontend/`, or `npm run build` and serve `frontend/dist/`.
- Start the dev server **after** any `npm run build`. A dev server that was already running when a build ran served a page with no styling until it was restarted.
- Sign in with a Cognito user whose `custom:role` is a cost approver. The Run agent button is shown only to those roles, and the server checks again.

### Step 8. Verification sequence

Run these in order and stop at the first failure. `$API` is the HTTP API's address and `$TOKEN` a Cognito id token for an approver.

1. **The tool Lambda still works for a pack offer.**
   ```bash
   aws lambda invoke --region us-west-2 --function-name ms-tools --cli-binary-format raw-in-base64-out \
     --payload '{"_tool":"get_offer","offer_id":"CS01"}' out.json && head -c 300 out.json
   ```
   Expect the offer and its messages. This also proves the `Query` permission from step 5.
2. **The feed returns rows.**
   ```bash
   curl -s -H "Authorization: Bearer $TOKEN" "$API/feed" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d['counts'], d['errors'])"
   ```
   Expect about 25 Instagram rows, about 10 news rows, and no errors.
3. **A run starts.** Take the `id` of one row from step 2.
   ```bash
   curl -s -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
     -d '{"id":"<row id>"}' "$API/feed/run"
   ```
   Expect `202` and an `offer_id` such as `LIVE-SB-01`.
4. **Steps appear, then a decision.** Call `GET /feed` every few seconds. The row's `run` goes from `running` to `done`, `steps` fills with four or five entries, and `decision` appears. Locally this took 15 to 21 seconds; allow longer on Runtime.
5. **The decision is a normal decision.** `GET /decisions/LIVE-SB-01` returns it with its evidence, and the page opens it from the row.
6. **A second press is refused.** Repeat step 3 with the same id; expect `409`.
7. **Unchanged behaviour.** The Gateway still lists six tools, a pack offer still replays, and an approval still commits budget.

Then check the page in a browser: the tab, the step trail filling in, the decision panel, and "Open to approve" on a recommended play.

## 4. Code still to write

### 4.1 Record a failed agent run on AWS (recommended before a demo)

Locally, when the model does not answer, the agent records a failed step, the item gets no decision, and the page offers "Run agent again" at once. That logic lives in `src/agent.py`, which AWS does not use: there the Strands agent on Runtime does the work.

On AWS today, if the Runtime call fails or the agent stops before proposing, nothing is recorded. The row shows "running" for ten minutes and only then offers a retry. A failed async invocation is also retried by Lambda, up to twice, by default.

To fix, in `handler()` in [inbox_api.py](./src/inbox_api.py), where `REPLAY_MARKER` is handled: for a live offer, catch an exception from `run_replay_one`, and afterwards check whether the offer has a decision. If it has none, append a `failed` step to its `WORK` item, as `Toolbox.fail()` does. Add a test with `run_replay_one` replaced by a function that raises.

### 4.2 Test the DynamoDB path (recommended)

`State.save_live()`, `State.live()` and the `steps` argument of `save_work()` have a DynamoDB branch that no test runs. The tests in [test_live_feed.py](./tests/test_live_feed.py) use the local JSON store only. This is the class of bug that earlier reviews found three times in this project.

To fix, rewrite the stateful tests in that file to use the `box` fixture from [conftest.py](./tests/conftest.py), which runs each test on both the JSON store and a `moto` DynamoDB table.

### 4.3 Smaller items

- **A feed row can leave the feed before it is run.** `POST /feed/run` looks the row up in a fresh fetch. If a brand posts five newer items in between, the lookup returns 404. The page then needs a refresh. Storing the last fetched rows would remove this.
- **Query pagination.** `State.live()` reads one page of a DynamoDB query, like `all_decisions()`. That is enough for a demo; hundreds of live offers would need paging.
- **Concurrent runs.** On AWS several items can run at once. This is designed to work, since each offer has its own items, but it has never been tried.
- **The suggestion is not on the full decision card.** The model's suggested next step shows on the feed row only.

### 4.4 Logs and traces

This gap is older than the live feed, and the feed makes it more visible.

| What exists today | Where |
| --- | --- |
| Lambda start, end and error lines | CloudWatch Logs, by default, for `ms-tools` and `ms-inbox-api`. The code prints nothing of its own |
| The decision log: proposals, drafts, approvals, sign-offs | DynamoDB (`pk=LOG`), shown in the inbox's Audit Log tab. This is a business record, not a system log |
| The agent's step trail per offer | DynamoDB (`WORK` items), shown on the feed row |

Not set up: AgentCore Observability, OpenTelemetry, X-Ray, structured logs, alarms, or an id that ties a log line to one agent run. If a live run fails on AWS, the only evidence is a stack trace in CloudWatch.

Section 5 gives the steps to set up AgentCore Observability. Separately from that, print one JSON line per tool call in `ms-tools` and per route in `ms-inbox-api` (offer id, tool, seconds, error), so the Lambdas' own logs are useful.

## 5. Setting up AgentCore Observability

AgentCore Observability sends the agent's traces, spans, logs and metrics to Amazon CloudWatch, where each agent run can be opened as a session and followed step by step: every model call, every tool call through the Gateway, timings and errors. It is not set up for this stack.

These steps come from the AWS developer guide (links at the end of this section), read on December 11, 2026. They have not been run on this account. Where the guide's own pages disagree, that is said.

### Step 1. Turn on CloudWatch Transaction Search (once per account)

Nothing appears in the observability pages until this is on.

In the console: CloudWatch, then Application Signals (APM), then Transaction search, then Enable Transaction Search. Tick the box to ingest spans as structured logs, and save. Indexing 1% of traces is free; the percentage can be raised later.

Or with the CLI:

```bash
# 1. let X-Ray write spans to CloudWatch Logs (replace the region and account id)
aws logs put-resource-policy --policy-name MomentumSenseTransactionSearch --policy-document '{
  "Version": "2012-10-17",
  "Statement": [{
    "Sid": "TransactionSearchXRayAccess", "Effect": "Allow",
    "Principal": {"Service": "xray.amazonaws.com"}, "Action": "logs:PutLogEvents",
    "Resource": ["arn:aws:logs:us-west-2:<account-id>:log-group:aws/spans:*",
                 "arn:aws:logs:us-west-2:<account-id>:log-group:/aws/application-signals/data:*"],
    "Condition": {"ArnLike": {"aws:SourceArn": "arn:aws:xray:us-west-2:<account-id>:*"},
                  "StringEquals": {"aws:SourceAccount": "<account-id>"}}}]}'
# 2. send trace segments to CloudWatch Logs
aws xray update-trace-segment-destination --destination CloudWatchLogs
# 3. optional: the share of traces to index
aws xray update-indexing-rule --name "Default" --rule '{"Probabilistic": {"DesiredSamplingPercentage": 100}}'
```

The guide's two pages give different values for `aws:SourceArn` (one uses the `xray` service, one `logs`). The `xray` form is used above. To avoid the question altogether, enable Transaction Search in the console: it writes the policy itself. This is a one-time account setting, so the console is the simpler route. Spans can take about ten minutes to appear after this is enabled.

### Step 2. Instrument the agent on Runtime

The agent is `main.py`, deployed to the `momentum_sense` runtime as a zip (direct code deployment) with the entry point `["main.py"]`. AWS documents this exact case in its guide for zip deployments in Python.

1. **Add the AWS OpenTelemetry package to the agent's zip.** When packaging, install `aws-opentelemetry-distro>=0.18.0` beside `bedrock-agentcore`, `strands-agents`, `mcp` and `requests`. Version 0.18.0 or later sends spans to the agent's own log group; earlier versions use the shared `aws/spans` group.
2. **Change the entry point** in the `update_agent_runtime` call, as the AWS example shows:
   ```python
   "runtime": "PYTHON_3_13",
   "entryPoint": ["opentelemetry-instrument", "main.py"]
   ```
   The entry point may have at most two items, so this is the whole of it. The package from point 1 must be in the zip, or the wrapper command does not exist and the runtime will not start.
3. **Check the runtime's execution role** has the statements AWS lists for it:

   | Actions | Resource |
   | --- | --- |
   | `logs:CreateLogGroup`, `logs:DescribeLogStreams` | `arn:aws:logs:us-west-2:<account-id>:log-group:/aws/bedrock-agentcore/runtimes/*` |
   | `logs:PutResourcePolicy` | `arn:aws:logs:us-west-2:<account-id>:log-group:/aws/bedrock-agentcore/runtimes/momentum_sense-*` |
   | `logs:DescribeLogGroups` | `arn:aws:logs:us-west-2:<account-id>:log-group:*` |
   | `logs:CreateLogStream`, `logs:PutLogEvents` | `arn:aws:logs:us-west-2:<account-id>:log-group:/aws/bedrock-agentcore/runtimes/*:log-stream:*` |
   | `xray:PutTraceSegments`, `xray:PutTelemetryRecords`, `xray:GetSamplingRules`, `xray:GetSamplingTargets` | `*` |
   | `cloudwatch:PutMetricData`, with the condition `cloudwatch:namespace` equals `bedrock-agentcore` | `*` |

4. **Redeploy** with `update_agent_runtime` and wait for `READY`.

No OpenTelemetry environment variables are needed on Runtime. The long list in the guide (`AGENT_OBSERVABILITY_ENABLED`, `OTEL_PYTHON_DISTRO`, `OTEL_EXPORTER_OTLP_*` and others) is for agents hosted outside AgentCore. Strands emits OpenTelemetry spans itself, so no change to `main.py` is needed for model calls and tool calls to appear.

**Do it safely.** The runtime is the live agent, so a bad deploy stops every run.

1. Keep the current zip and note the current runtime version before changing anything.
2. Try the wrapper locally first: `pip install "aws-opentelemetry-distro>=0.18.0"`, then `PORT=8090 opentelemetry-instrument python main.py`, and send one offer to `localhost:8090/invocations`. This proves the wrapper and `main.py` work together before AWS is touched.
3. Deploy, then run one pack offer that is already decided (the agent reads it and explains it, changing nothing).
4. If the status is not `READY` or the health check fails, call `update_agent_runtime` again with the old zip and `"entryPoint": ["main.py"]`.

### Step 3. Make each run a session

The inbox Lambda already passes a `runtimeSessionId` when it calls `invoke_agent_runtime` (a random id ending in `-ms-replay`). Observability groups a run's traces under that id.

To tie a trace back to an offer, change that id to include the offer id, for example `<uuid>-LIVE-SB-01`, keeping it at least 33 characters long. Then write the same id into the decision log entry, which closes the pending item "a session or trace id that ties an entry to an agent Runtime session".

### Step 4. Turn on logs and tracing for the Gateway and Memory

These are not delivered anywhere by default. For the Gateway `momentum-sense`, and for the Memory resource if one is in use:

1. In the AgentCore console, open the resource.
2. In the **Log delivery** pane, choose Add, pick a CloudWatch Logs group, log type `APPLICATION_LOGS`, and add.
3. In the **Tracing** pane, choose Edit, enable, and save. Gateway tracing needs step 1 to be done first.

The default log group is `/aws/vendedlogs/bedrock-agentcore/gateway/APPLICATION_LOGS/<gateway-id>`. The same can be done in code with the CloudWatch Logs calls `put_delivery_source`, `put_delivery_destination` and `create_delivery`, once for logs and once for traces.

Gateway tracing matters here because every tool call passes through the Gateway: with it on, a trace shows the agent's call, the Policy decision and the `ms-tools` Lambda as one chain.

### Step 5. The two Lambdas

AgentCore Observability does not cover `ms-tools` and `ms-inbox-api`; they are ordinary Lambdas.

- The quickest gain is the structured log lines from section 4.4.
- To have their work appear inside the same traces, add the AWS OpenTelemetry Lambda layer and set `AWS_LAMBDA_EXEC_WRAPPER=/opt/otel-instrument`. This is optional and can wait.

### Step 6. Check it works

1. Run one offer through the inbox.
2. Open CloudWatch, then **GenAI Observability**, or the **Observability** page of the AgentCore console. Both have Sessions, Traces and Spans views.
3. Find the session by its id. Expect one trace with the model calls and the tool calls (`ms___get_offer`, `ms___understand_offer`, and so on) in order, each with its duration.
4. Check the log group `/aws/bedrock-agentcore/runtimes/<agent-id>-<endpoint-name>` for the agent's own output, and the metric namespace `bedrock-agentcore` for metrics.

### What to do with it once it is on

- **An alarm** on agent errors and on run duration, so a failing or slow agent is noticed before a demo.
- **A dashboard** of runs per day, median duration, and tool error rate.
- **Failure diagnosis.** A live item that shows "the agent could not finish" can be opened by session id to see which call failed.

### Cautions

- Prompts and tool results appear in the spans. They include competitor text and Roast Republic's costs. Limit who can read the log groups, and note that the shared `aws/spans` group is visible to anyone with access to it.
- Indexing above 1% of traces is charged.
- Changing the span destination later does not move spans already written.

Sources: [Direct code deployment in Python](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-get-started-code-deploy-python.html), [CodeConfiguration API reference](https://docs.aws.amazon.com/bedrock-agentcore-control/latest/APIReference/API_CodeConfiguration.html), [Runtime permissions](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-permissions.html), [Add observability to your AgentCore resources](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/observability-configure.html), [Get started with AgentCore Observability](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/observability-get-started.html), [View observability data](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/observability-view.html).

## 6. After the demo

- **Narrow the token.** The current token carries ad management, page messaging and lead permissions. The feed needs only read access to the linked Instagram account. It was also shared in a chat. Create a new token with the minimum permissions and revoke this one.
- **Store it in Secrets Manager.** It is a plain Lambda environment variable today, visible to anyone who can read the function's configuration.
- **Renew before February 8, 2027,** or the Instagram half of the feed stops and the page shows news only.
- **Confirm the accounts.** The five Instagram usernames in `SOURCES` in `live_feed.py` were chosen by name and resolved; nobody has confirmed they are the official accounts.

## 7. Rollback

The feature is additive, so rolling back is safe at any point.

1. Check out the commit before the live feed, repackage `ms-tools` (step 4) and re-run `deploy_inbox.py`.
2. The two extra API routes can stay; without the code they return 404.
3. `LIVE` items and the `steps` in `WORK` items can stay in the table. Older code ignores them. Decisions for `LIVE-` offers will still list in the inbox; delete those items if they should not show.
