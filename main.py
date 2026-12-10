"""The Strands agent on AgentCore Runtime. Reuses agent.py's system prompt; tools come from the Gateway
over MCP instead of the local Toolbox.

  python main.py                                   # local dev server on :8080
  curl -X POST localhost:8080/invocations -d '{"offer_id":"SB01"}'
"""
import os
import requests
from bedrock_agentcore.runtime import BedrockAgentCoreApp
from strands import Agent
from strands.models import BedrockModel
from strands.tools.mcp.mcp_client import MCPClient
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client as streamablehttp_client

from agent_prompt import SYSTEM

app = BedrockAgentCoreApp()


def token():
    r = requests.post(
        os.environ["COGNITO_TOKEN_URL"],
        data={"grant_type": "client_credentials", "scope": "ms-gateway/invoke"},
        auth=(os.environ["AGENT_CLIENT_ID"], os.environ["AGENT_CLIENT_SECRET"]),
        timeout=10,
    )
    r.raise_for_status()
    return r.json()["access_token"]


@app.entrypoint
def invoke(payload):
    offer_id = payload["offer_id"]
    mcp = MCPClient(lambda: streamablehttp_client(
        os.environ["GATEWAY_MCP_URL"],
        http_client=create_mcp_http_client(headers={"Authorization": f"Bearer {token()}"})))
    with mcp:
        agent = Agent(
            model=BedrockModel(model_id=os.environ["AGENT_MODEL"], region_name=os.environ.get("AWS_REGION", "us-west-2")),
            system_prompt=SYSTEM,
            tools=mcp.list_tools_sync(),
        )
        result = agent(f"Handle offer {offer_id}.")
    return {"offer_id": offer_id, "reply": str(result)}


if __name__ == "__main__":
    app.run(port=int(os.environ.get("PORT", 8080)))
