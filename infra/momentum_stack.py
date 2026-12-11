"""The whole Momentum Sense deployment as one CloudFormation stack.

Creates, in dependency order, everything the AgentCore deployment guide set up by hand or by script:
S3 (data, frontend), DynamoDB, Cognito, the tools and inbox Lambdas, the HTTP API, AgentCore Gateway +
target + Cedar Policy, AgentCore Runtime (main.py), AgentCore Memory, a scheduled live-ingest Lambda with a
dead-letter queue and alarms, and CloudFront for frontend/. Each resource's address reaches the next one as
an environment variable, so nothing is copied into .env.agentcore by hand.

Bedrock needs no resource: the stack grants bedrock:InvokeModel (when it owns the role) and passes the
model ids from the config file as environment variables.
"""
from __future__ import annotations

import ast
import os
from pathlib import Path

from aws_cdk import (
    CfnOutput, Duration, RemovalPolicy, Stack, Tags,
    aws_apigatewayv2 as apigw,
    aws_apigatewayv2_authorizers as apigw_auth,
    aws_apigatewayv2_integrations as apigw_int,
    aws_bedrockagentcore as agentcore,
    aws_cloudfront as cloudfront,
    aws_cloudfront_origins as origins,
    aws_cloudwatch as cw,
    aws_cloudwatch_actions as cw_actions,
    aws_cognito as cognito,
    aws_dynamodb as dynamodb,
    aws_events as events,
    aws_events_targets as targets,
    aws_iam as iam,
    aws_lambda as lambda_,
    aws_s3 as s3,
    aws_s3_assets as s3_assets,
    aws_s3_deployment as s3deploy,
    aws_sns as sns,
    aws_sns_subscriptions as subs,
    aws_sqs as sqs,
    SecretValue,
)
from constructs import Construct

ROOT = Path(__file__).resolve().parent.parent

# Every route ms-inbox-api serves; same list as scripts/deploy_inbox.py.
INBOX_ROUTES = [
    ("GET", "/decisions"), ("GET", "/decisions/{offer_id}"), ("POST", "/decisions/{offer_id}/approval"),
    ("POST", "/decisions/{offer_id}/signoffs/{signoff_id}"), ("GET", "/log"), ("GET", "/summary"),
    ("GET", "/reference"), ("POST", "/replay"), ("GET", "/feed"), ("POST", "/feed/run"),
]
GATEWAY_TARGET = "ms"           # the agent sees each tool as ms___<tool>
GATEWAY_SCOPE = "ms-gateway/invoke"


def tool_specs():
    """SPECS from src/tools.py, read with ast so synth does not import the app (and load data/)."""
    tree = ast.parse((ROOT / "src" / "tools.py").read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "SPECS" for t in node.targets):
            return ast.literal_eval(node.value)
    raise RuntimeError("SPECS not found in src/tools.py")


def tool_definitions():
    out = []
    for name, description, params in tool_specs():
        props, required = {}, []
        for pname, ptype in params.items():
            optional = ptype.endswith("?")
            props[pname] = agentcore.CfnGatewayTarget.SchemaDefinitionProperty(type=ptype.rstrip("?"))
            if not optional:
                required.append(pname)
        out.append(agentcore.CfnGatewayTarget.ToolDefinitionProperty(
            name=name, description=description,
            input_schema=agentcore.CfnGatewayTarget.SchemaDefinitionProperty(
                type="object", properties=props, required=required or None)))
    return out


def agentcore_name(prefix, suffix):
    """Runtime, Memory and Policy names allow letters, digits and underscores only."""
    return f"{prefix}_{suffix}".replace("-", "_")


class MomentumSenseStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, *, cfg: dict, build_dir: Path, **kwargs):
        super().__init__(scope, construct_id, **kwargs)
        prefix = cfg["prefix"]
        Tags.of(self).add("project", "momentum-sense")
        removal = RemovalPolicy.RETAIN if cfg.get("retain_data", True) else RemovalPolicy.DESTROY

        # ---- execution role ------------------------------------------------------------------------
        # The sandbox only allows nxt-hack-app-role, so it is imported read-only: CDK adds no policies
        # to it and creates no role of its own. With execution_role_name null the stack owns the role
        # and grants exactly what each part needs.
        if cfg.get("execution_role_name"):
            role = iam.Role.from_role_name(self, "ExecRole", cfg["execution_role_name"], mutable=False)
        else:
            role = iam.Role(self, "ExecRole", assumed_by=iam.CompositePrincipal(
                iam.ServicePrincipal("lambda.amazonaws.com"), iam.ServicePrincipal("bedrock-agentcore.amazonaws.com")),
                managed_policies=[iam.ManagedPolicy.from_aws_managed_policy_name("service-role/AWSLambdaBasicExecutionRole")])
            role.add_to_policy(iam.PolicyStatement(
                actions=["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
                resources=["arn:aws:bedrock:*::foundation-model/*", f"arn:aws:bedrock:*:{self.account}:inference-profile/*"]))
            role.add_to_policy(iam.PolicyStatement(
                actions=["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams",
                         "logs:DescribeLogGroups", "xray:PutTraceSegments", "xray:PutTelemetryRecords",
                         "cloudwatch:PutMetricData", "bedrock-agentcore:GetWorkloadAccessToken*"],
                resources=["*"]))
        self.role = role

        # ---- storage ---------------------------------------------------------------------------------
        data_bucket = s3.Bucket(self, "DataStore", removal_policy=removal, enforce_ssl=True,
                                block_public_access=s3.BlockPublicAccess.BLOCK_ALL, encryption=s3.BucketEncryption.S3_MANAGED)
        data_bucket.grant_read_write(role)
        data_upload = s3deploy.BucketDeployment(
            self, "DataUpload", destination_bucket=data_bucket, destination_key_prefix="data/",
            sources=[s3deploy.Source.asset(str(ROOT / "data"), exclude=["state/**", "eval/**", ".DS_Store"])],
            role=role, prune=False, memory_limit=512)

        table = dynamodb.Table(self, "StateTable", partition_key=dynamodb.Attribute(name="pk", type=dynamodb.AttributeType.STRING),
                               sort_key=dynamodb.Attribute(name="sk", type=dynamodb.AttributeType.STRING),
                               billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST, removal_policy=removal,
                               point_in_time_recovery_specification=dynamodb.PointInTimeRecoverySpecification(
                                   point_in_time_recovery_enabled=True))
        table.grant_read_write_data(role)

        # ---- Cognito: one pool for the inbox (people) and the Gateway (the agent) ---------------------
        pool = cognito.UserPool(self, "UserPool", self_sign_up_enabled=False, removal_policy=removal,
                                sign_in_aliases=cognito.SignInAliases(username=True),
                                custom_attributes={"role": cognito.StringAttribute(mutable=True)},
                                password_policy=cognito.PasswordPolicy(min_length=12, require_symbols=True, require_digits=True,
                                                                       require_lowercase=True, require_uppercase=True))
        domain = pool.add_domain("Domain", cognito_domain=cognito.CognitoDomainOptions(
            domain_prefix=cfg.get("cognito_domain_prefix") or f"{prefix}-{self.account}"))
        scope_invoke = cognito.ResourceServerScope(scope_name="invoke", scope_description="Call the Momentum Sense tools")
        server = pool.add_resource_server("GatewayScopes", identifier="ms-gateway", scopes=[scope_invoke])
        agent_client = pool.add_client("AgentClient", generate_secret=True, auth_flows=cognito.AuthFlow(),
                                       o_auth=cognito.OAuthSettings(flows=cognito.OAuthFlows(client_credentials=True),
                                                                    scopes=[cognito.OAuthScope.resource_server(server, scope_invoke)]))
        inbox_client = pool.add_client("InboxClient", generate_secret=False,
                                       auth_flows=cognito.AuthFlow(user_password=True, admin_user_password=True),
                                       read_attributes=cognito.ClientAttributes().with_custom_attributes("role")
                                       .with_standard_attributes(email=True, fullname=True))
        agent_secret = agent_client.node.default_child.attr_client_secret
        discovery_url = f"https://cognito-idp.{self.region}.amazonaws.com/{pool.user_pool_id}/.well-known/openid-configuration"
        token_url = f"{domain.base_url()}/oauth2/token"

        # ---- AgentCore Memory (optional) -------------------------------------------------------------
        memory_id = None
        if cfg.get("memory_enabled", True):
            memory = agentcore.CfnMemory(self, "Memory", name=agentcore_name(prefix, "lessons"), event_expiry_duration=365,
                                         description="One lesson line per approval outcome, keyed by trigger id.",
                                         memory_execution_role_arn=role.role_arn,
                                         memory_strategies=[agentcore.CfnMemory.MemoryStrategyProperty(
                                             semantic_memory_strategy=agentcore.CfnMemory.SemanticMemoryStrategyProperty(
                                                 name="lessons", namespaces=["/lessons/{actorId}"]))])
            memory_id = memory.attr_memory_id
            role.add_to_principal_policy(iam.PolicyStatement(actions=["bedrock-agentcore:*Event*", "bedrock-agentcore:*MemoryRecord*",
                                                                      "bedrock-agentcore:RetrieveMemoryRecords"],
                                                             resources=[memory.attr_memory_arn]))

        common_env = {"MS_BUCKET": data_bucket.bucket_name, "MS_BUCKET_PREFIX": "data/", "MS_DATA_DIR": "/tmp/data",
                      "MS_TABLE": table.table_name}
        if memory_id:
            common_env["MS_MEMORY_ID"] = memory_id
        live_env = {}
        if cfg.get("instagram_secret_name"):
            live_env["IG_ACCESS_TOKEN"] = SecretValue.secrets_manager(cfg["instagram_secret_name"]).unsafe_unwrap()
        elif os.environ.get("IG_ACCESS_TOKEN"):
            # No Secrets Manager: infra/deploy.py passes the token from the git-ignored .env.agentcore.
            live_env["IG_ACCESS_TOKEN"] = os.environ["IG_ACCESS_TOKEN"]

        def zip_asset(name):
            path = build_dir / f"{name}.zip"
            if not path.exists():
                raise FileNotFoundError(f"{path} is missing; run `python infra/build.py` first")
            return lambda_.Code.from_asset(str(path))

        fn_arn = lambda name: f"arn:aws:lambda:{self.region}:{self.account}:function:{name}"

        def function(cid, name, handler, code, env, timeout, memory_mb, **kw):
            fn = lambda_.Function(self, cid, function_name=name, runtime=lambda_.Runtime.PYTHON_3_13, architecture=lambda_.Architecture.ARM_64,
                                  handler=handler, code=code, role=role, environment=env, timeout=Duration.seconds(timeout),
                                  memory_size=memory_mb, **kw)
            fn.node.add_dependency(data_upload)          # the cold start syncs data/ from S3
            return fn

        # ---- tools Lambda: the six tools behind the Gateway ------------------------------------------
        tool_env = {**common_env, "MS_PROVIDER": "bedrock"}
        for role_name, model in (cfg.get("tool_models") or {}).items():
            tool_env[f"MS_{role_name.upper()}_MODEL"] = model
        if cfg.get("agent_cost_cap_inr"):
            tool_env["MS_AGENT_COST_CAP_INR"] = str(cfg["agent_cost_cap_inr"])
        tools_fn = function("ToolsFn", f"{prefix}-tools", "lambda_tools.handler", zip_asset("tools"), tool_env, 120, 1024)

        # ---- AgentCore Gateway + target + Cedar Policy -----------------------------------------------
        engine = agentcore.CfnPolicyEngine(self, "PolicyEngine", name=agentcore_name(prefix, "policy"),
                                           description="Limits on the agent's tools")
        gateway = agentcore.CfnGateway(
            self, "Gateway", name=f"{prefix}-gateway", protocol_type="MCP", role_arn=role.role_arn,
            authorizer_type="CUSTOM_JWT",
            authorizer_configuration=agentcore.CfnGateway.AuthorizerConfigurationProperty(
                custom_jwt_authorizer=agentcore.CfnGateway.CustomJWTAuthorizerConfigurationProperty(
                    discovery_url=discovery_url, allowed_clients=[agent_client.user_pool_client_id])),
            policy_engine_configuration=agentcore.CfnGateway.GatewayPolicyEngineConfigurationProperty(
                arn=engine.attr_policy_engine_arn, mode=cfg.get("policy_mode", "ENFORCE")))
        target = agentcore.CfnGatewayTarget(
            self, "GatewayTarget", gateway_identifier=gateway.attr_gateway_identifier, name=GATEWAY_TARGET,
            target_configuration=agentcore.CfnGatewayTarget.TargetConfigurationProperty(
                mcp=agentcore.CfnGatewayTarget.McpTargetConfigurationProperty(
                    lambda_=agentcore.CfnGatewayTarget.McpLambdaTargetConfigurationProperty(
                        lambda_arn=tools_fn.function_arn,
                        tool_schema=agentcore.CfnGatewayTarget.ToolSchemaProperty(inline_payload=tool_definitions())))),
            credential_provider_configurations=[agentcore.CfnGatewayTarget.CredentialProviderConfigurationProperty(
                credential_provider_type="GATEWAY_IAM_ROLE")])
        # IAM statements on the role use string ARNs: referencing the function or Runtime objects would make the
        # role's policy depend on resources that themselves depend on the role (a CloudFormation cycle).
        role.add_to_principal_policy(iam.PolicyStatement(actions=["lambda:InvokeFunction"],
                                                         resources=[fn_arn(f"{prefix}-tools"), fn_arn(f"{prefix}-inbox-api")]))
        tools_fn.add_permission("GatewayInvoke", principal=iam.ServicePrincipal("bedrock-agentcore.amazonaws.com"),
                                source_arn=gateway.attr_gateway_arn)

        cap = int(cfg.get("policy_cost_cap_inr", 2500000))
        for name, _, _ in tool_specs():
            when = f" when {{ context.input.cost_inr <= {cap} }}" if name == "propose_action" else ""
            statement = (f'permit(principal is AgentCore::OAuthUser, action == AgentCore::Action::"{GATEWAY_TARGET}___{name}", '
                         f'resource == AgentCore::Gateway::"{gateway.attr_gateway_arn}"){when};')
            policy = agentcore.CfnPolicy(self, f"Allow_{name}", name=agentcore_name(prefix, f"allow_{name}"), policy_engine_id=engine.attr_policy_engine_id,
                                         # A per-tool permit is intentionally broad (the Gateway's JWT authorizer limits
                                         # callers); the validator flags that as "Overly Permissive" and fails creation.
                                         validation_mode="IGNORE_ALL_FINDINGS",
                                         definition=agentcore.CfnPolicy.PolicyDefinitionProperty(
                                             cedar=agentcore.CfnPolicy.CedarPolicyProperty(statement=statement)))
            policy.node.add_dependency(target)            # policies are validated against the Gateway's tool schema

        # ---- AgentCore Runtime: main.py ---------------------------------------------------------------
        runtime_zip = build_dir / "runtime.zip"
        if not runtime_zip.exists():
            raise FileNotFoundError(f"{runtime_zip} is missing; run `python infra/build.py` first")
        runtime_asset = s3_assets.Asset(self, "RuntimeCode", path=str(runtime_zip))
        runtime_asset.grant_read(role)
        runtime = agentcore.CfnRuntime(
            self, "Runtime", agent_runtime_name=agentcore_name(prefix, "agent"), role_arn=role.role_arn,
            agent_runtime_artifact=agentcore.CfnRuntime.AgentRuntimeArtifactProperty(
                code_configuration=agentcore.CfnRuntime.CodeConfigurationProperty(
                    code=agentcore.CfnRuntime.CodeProperty(s3=agentcore.CfnRuntime.S3LocationProperty(
                        bucket=runtime_asset.s3_bucket_name, prefix=runtime_asset.s3_object_key)),
                    runtime="PYTHON_3_13", entry_point=["main.py"])),
            network_configuration=agentcore.CfnRuntime.NetworkConfigurationProperty(network_mode="PUBLIC"),
            environment_variables={"GATEWAY_MCP_URL": gateway.attr_gateway_url, "AGENT_MODEL": cfg["agent_model"],
                                   "COGNITO_TOKEN_URL": token_url, "AGENT_CLIENT_ID": agent_client.user_pool_client_id,
                                   "AGENT_CLIENT_SECRET": agent_secret, "AWS_REGION": self.region})
        runtime.node.add_dependency(target)

        # ---- inbox API Lambda + HTTP API ----------------------------------------------------------------
        inbox_fn = function("InboxFn", f"{prefix}-inbox-api", "inbox_api.handler", zip_asset("inbox"),
                            {**common_env, **live_env, "AGENT_RUNTIME_ARN": runtime.attr_agent_runtime_arn}, 300, 512,
                            retry_attempts=0)       # /replay's async self-invoke must not double-run an offer
        # /replay and /feed/run invoke this same function asynchronously.
        inbox_fn.add_permission("SelfInvoke", principal=iam.AccountPrincipal(self.account))
        runtime_arns = f"arn:aws:bedrock-agentcore:{self.region}:{self.account}:runtime/{agentcore_name(prefix, 'agent')}-*"
        role.add_to_principal_policy(iam.PolicyStatement(actions=["bedrock-agentcore:InvokeAgentRuntime"],
                                                         resources=[runtime_arns, f"{runtime_arns}/*"]))

        http_api = apigw.HttpApi(self, "InboxApi", api_name=f"{prefix}-inbox",
                                 cors_preflight=apigw.CorsPreflightOptions(
                                     allow_origins=["*"], allow_headers=["authorization", "content-type"],
                                     allow_methods=[apigw.CorsHttpMethod.GET, apigw.CorsHttpMethod.POST,
                                                    apigw.CorsHttpMethod.OPTIONS]))
        authorizer = apigw_auth.HttpJwtAuthorizer("Cognito", f"https://cognito-idp.{self.region}.amazonaws.com/{pool.user_pool_id}",
                                                  jwt_audience=[inbox_client.user_pool_client_id], authorizer_name="ms-cognito")
        integration = apigw_int.HttpLambdaIntegration("InboxIntegration", inbox_fn)
        for method, path in INBOX_ROUTES:
            http_api.add_routes(path=path, methods=[apigw.HttpMethod(method)], integration=integration, authorizer=authorizer)

        # ---- alarms -----------------------------------------------------------------------------------
        topic = None
        if cfg.get("alert_email"):
            topic = sns.Topic(self, "Alerts")
            topic.add_subscription(subs.EmailSubscription(cfg["alert_email"]))

        def alarm(cid, metric, description):
            a = cw.Alarm(self, cid, metric=metric, threshold=1, evaluation_periods=1, alarm_description=description,
                         comparison_operator=cw.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
                         treat_missing_data=cw.TreatMissingData.NOT_BREACHING)
            if topic:
                a.add_alarm_action(cw_actions.SnsAction(topic))

        alarm("ToolsErrors", tools_fn.metric_errors(period=Duration.minutes(5)), "A Momentum Sense tool call failed")
        alarm("InboxErrors", inbox_fn.metric_errors(period=Duration.minutes(5)), "The inbox API failed")

        # ---- scheduled live ingest ---------------------------------------------------------------------
        ingest = cfg.get("live_ingest") or {}
        if ingest.get("enabled"):
            ingest_fn = function("LiveIngestFn", f"{prefix}-live-ingest", "live_ingest.handler", zip_asset("inbox"),
                                 {**common_env, **live_env, "LIVE_INGEST_LIMIT": str(ingest.get("limit", 5))}, 120, 512)
            dlq = sqs.Queue(self, "LiveIngestDLQ", retention_period=Duration.days(14), enforce_ssl=True)
            # A scheduled rule, not EventBridge Scheduler: the rule invokes through the function's resource
            # policy, while Scheduler needs a role scheduler.amazonaws.com can assume (the sandbox has none).
            events.Rule(self, "LiveIngestSchedule",
                        schedule=events.Schedule.rate(Duration.minutes(int(ingest.get("schedule_minutes", 30)))),
                        targets=[targets.LambdaFunction(ingest_fn, dead_letter_queue=dlq, retry_attempts=2,
                                                        max_event_age=Duration.hours(1))])
            alarm("LiveIngestErrors", ingest_fn.metric_errors(period=Duration.minutes(30)),
                  "Live ingest failed: check source authentication and quotas")
            alarm("LiveIngestDLQDepth", dlq.metric_approximate_number_of_messages_visible(), "Live ingest events reached the DLQ")

        # ---- frontend: S3 + CloudFront (files are uploaded by infra/deploy.py after the build) --------
        web_bucket = s3.Bucket(self, "WebStore", removal_policy=RemovalPolicy.DESTROY, enforce_ssl=True,
                               block_public_access=s3.BlockPublicAccess.BLOCK_ALL, encryption=s3.BucketEncryption.S3_MANAGED)
        spa = [cloudfront.ErrorResponse(http_status=code, response_http_status=200, response_page_path="/index.html")
               for code in (403, 404)]
        distribution = cloudfront.Distribution(
            self, "Web", default_root_object="index.html", error_responses=spa,
            default_behavior=cloudfront.BehaviorOptions(origin=origins.S3BucketOrigin.with_origin_access_control(web_bucket),
                                                        viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS))

        # ---- outputs (read by infra/deploy.py) ---------------------------------------------------------
        outputs = {
            "Region": self.region, "DataBucket": data_bucket.bucket_name, "TableName": table.table_name,
            "UserPoolId": pool.user_pool_id, "InboxClientId": inbox_client.user_pool_client_id,
            "AgentClientId": agent_client.user_pool_client_id, "TokenUrl": token_url,
            "ApiUrl": http_api.api_endpoint, "GatewayUrl": gateway.attr_gateway_url,
            "RuntimeArn": runtime.attr_agent_runtime_arn, "ToolsFunction": tools_fn.function_name,
            "InboxFunction": inbox_fn.function_name, "WebBucket": web_bucket.bucket_name,
            "DistributionId": distribution.distribution_id, "WebUrl": f"https://{distribution.distribution_domain_name}",
        }
        if memory_id:
            outputs["MemoryId"] = memory_id
        for key, value in outputs.items():
            CfnOutput(self, key, value=value)
