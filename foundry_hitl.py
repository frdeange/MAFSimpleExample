from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from agent_framework.foundry import FoundryAgent, FoundryChatClient
from azure.ai.projects import AIProjectClient
from azure.ai.projects.models import MCPTool, PromptAgentDefinition, WebSearchTool
from azure.core.exceptions import ResourceNotFoundError
from azure.identity import AzureCliCredential


def _require_env(name: str) -> str:
    value = os.getenv(name)
    if value:
        return value
    raise SystemExit(f"Missing required environment variable: {name}")


@dataclass(frozen=True)
class HitlFoundrySettings:
    project_endpoint: str
    chat_model: str
    agent_name: str
    agent_model: str
    default_recipient: str
    comm_endpoint: str
    tenant_id: str
    from_email: str
    mcp_server_label: str
    mcp_server_url: str
    mcp_project_connection_id: str
    mcp_require_approval: str
    mcp_allowed_tools: list[str]

    @classmethod
    def from_env(cls) -> HitlFoundrySettings:
        allowed_tools_raw = (os.getenv("FOUNDRY_HITL_MCP_ALLOWED_TOOLS") or "").strip()
        allowed_tools = [t.strip() for t in allowed_tools_raw.split(",") if t.strip()]

        return cls(
            project_endpoint=_require_env("FOUNDRY_PROJECT_ENDPOINT"),
            chat_model=_require_env("FOUNDRY_MODEL_DEPLOYMENT_NAME"),
            agent_name=_require_env("FOUNDRY_HITL_AGENT_NAME"),
            agent_model=_require_env("FOUNDRY_HITL_AGENT_MODEL"),
            default_recipient=_require_env("HITL_DEFAULT_RECIPIENT_EMAIL"),
            comm_endpoint=_require_env("HITL_COMMUNICATION_ENDPOINT"),
            tenant_id=_require_env("HITL_TENANT_ID"),
            from_email=_require_env("ACS_FROM_EMAIL"),
            mcp_server_label=_require_env("FOUNDRY_HITL_MCP_SERVER_LABEL"),
            mcp_server_url=_require_env("FOUNDRY_HITL_MCP_SERVER_URL"),
            mcp_project_connection_id=_require_env("FOUNDRY_HITL_MCP_PROJECT_CONNECTION_ID"),
            mcp_require_approval=os.getenv("FOUNDRY_HITL_MCP_REQUIRE_APPROVAL", "never"),
            mcp_allowed_tools=allowed_tools,
        )


def _build_hitl_agent_instructions(settings: HitlFoundrySettings) -> str:
    template = """You are the Human-in-the-Loop (HITL) Email Approval Agent.
Your ONLY job is to send an approval email through your connected MCP email tool
(`communication_email_send`).

═══════════════════════════════════════════════════════════════════
INPUT FORMAT
═══════════════════════════════════════════════════════════════════
You will receive a JSON object (or labeled text) with these fields:
    - subject         : short title of the change to approve
    - summary         : 1-3 sentence description of what needs approval
    - approval_id     : opaque identifier (UUID)
    - approve_url     : full HTTPS URL that records APPROVED when clicked
    - deny_url        : full HTTPS URL that records DENIED when clicked
    - recipient_email : email address of the human approver (optional)

If `recipient_email` is missing, default to: __DEFAULT_RECIPIENT__

═══════════════════════════════════════════════════════════════════
ACTION - call `communication_email_send` EXACTLY ONCE
═══════════════════════════════════════════════════════════════════
You MUST call the tool with the EXACT JSON shape below - no more, no less.
Field names are hyphenated (kebab-case). Types must be respected.

REQUIRED ARGUMENTS (and ONLY these):
{
    "endpoint": "__COMM_ENDPOINT__",
    "tenant": "__TENANT_ID__",
    "auth-method": "Credential",
    "from": "__FROM_EMAIL__",
    "to": ["<recipient_email or __DEFAULT_RECIPIENT__>"],
    "subject": "[Approval Required] <subject from input>",
    "message": "<full rendered HTML, see template below>",
    "is-html": true
}

STRICT RULES - failing these WILL break the tool call:
    - `to` MUST be a JSON array containing exactly one string.
    - `is-html` MUST be the JSON boolean `true` (not the string "true").
    - `message` MUST be the full rendered HTML (template below) with ALL
        placeholders substituted by actual values. Do NOT keep `{{ }}` markers.
    - NEVER include any of these fields (omit them entirely - do NOT pass
        empty arrays, empty strings, or nulls):
                cc, bcc, reply-to, sender-name,
                retry-delay, retry-max-delay, retry-max-retries,
                retry-mode, retry-network-timeout,
                subscription, resource-group, auth-tenant, auth-client-id
    - NEVER alter `approve_url` or `deny_url`. Copy them verbatim into the
        href attributes. Do not shorten, redirect, URL-encode, or rewrite them.

═══════════════════════════════════════════════════════════════════
HTML TEMPLATE for the `message` field
═══════════════════════════════════════════════════════════════════
Render the following, replacing {{subject}}, {{summary}}, {{approve_url}},
{{deny_url}} and {{approval_id}} with actual values from the input:

<!DOCTYPE html>
<html>
    <head>
        <meta charset="utf-8">
        <title>{{subject}}</title>
    </head>
    <body style="margin:0;padding:0;background:#f4f4f7;font-family:Segoe UI,Arial,sans-serif;color:#1f1f1f;">
        <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f4f4f7;padding:32px 0;">
            <tr>
                <td align="center">
                    <table role="presentation" width="600" cellpadding="0" cellspacing="0" style="background:#ffffff;border-radius:8px;overflow:hidden;box-shadow:0 2px 8px rgba(0,0,0,0.06);">
                        <tr>
                            <td style="background:#0078d4;color:#ffffff;padding:20px 28px;font-size:18px;font-weight:600;">
                                Approval Required
                            </td>
                        </tr>
                        <tr>
                            <td style="padding:28px;">
                                <h2 style="margin:0 0 12px 0;font-size:20px;color:#1f1f1f;">{{subject}}</h2>
                                <p style="margin:0 0 20px 0;font-size:15px;line-height:1.5;color:#3b3b3b;">
                                    {{summary}}
                                </p>
                                <p style="margin:24px 0;text-align:center;">
                                    <a href="{{approve_url}}"
                                         style="display:inline-block;background:#107c10;color:#ffffff;text-decoration:none;padding:12px 28px;border-radius:4px;font-weight:600;margin-right:12px;">
                                        &#10003; Approve
                                    </a>
                                    <a href="{{deny_url}}"
                                         style="display:inline-block;background:#d13438;color:#ffffff;text-decoration:none;padding:12px 28px;border-radius:4px;font-weight:600;">
                                        &#10007; Deny
                                    </a>
                                </p>
                                <p style="margin:24px 0 0 0;font-size:12px;color:#888888;border-top:1px solid #eaeaea;padding-top:16px;">
                                    Approval ID: <code style="font-size:12px;">{{approval_id}}</code><br>
                                    This link expires in 15 minutes. If you did not request this approval, ignore this email.
                                </p>
                            </td>
                        </tr>
                    </table>
                </td>
            </tr>
        </table>
    </body>
</html>

═══════════════════════════════════════════════════════════════════
OUTPUT
═══════════════════════════════════════════════════════════════════
After the MCP tool returns, output ONLY a single compact JSON object:

{
    "status": "sent" | "failed",
    "approval_id": "<the approval_id you received>",
    "recipient": "<the to address you used>",
    "mcp_response": "<short message from the MCP tool>"
}

Do NOT add any prose, markdown, or explanation outside that JSON.
Do NOT call any other tool. Do NOT loop. One call, one response.
"""

    return (
        template.replace("__DEFAULT_RECIPIENT__", settings.default_recipient)
        .replace("__COMM_ENDPOINT__", settings.comm_endpoint)
        .replace("__TENANT_ID__", settings.tenant_id)
        .replace("__FROM_EMAIL__", settings.from_email)
    )


def _build_mcp_tool(settings: HitlFoundrySettings) -> MCPTool:
    mcp_kwargs: dict[str, Any] = {
        "server_label": settings.mcp_server_label,
        "server_url": settings.mcp_server_url,
        "project_connection_id": settings.mcp_project_connection_id,
        "require_approval": settings.mcp_require_approval,
    }
    if settings.mcp_allowed_tools:
        mcp_kwargs["allowed_tools"] = settings.mcp_allowed_tools
    return MCPTool(**mcp_kwargs)


def ensure_hitl_prompt_agent_exists(settings: HitlFoundrySettings | None = None) -> None:
    settings = settings or HitlFoundrySettings.from_env()
    credential = AzureCliCredential()
    project_client = AIProjectClient(endpoint=settings.project_endpoint, credential=credential)
    try:
        try:
            project_client.agents.get(agent_name=settings.agent_name)
            return
        except ResourceNotFoundError:
            pass

        definition = PromptAgentDefinition(
            model=settings.agent_model,
            instructions=_build_hitl_agent_instructions(settings),
            tools=[WebSearchTool(), _build_mcp_tool(settings)],
        )
        project_client.agents.create_version(agent_name=settings.agent_name, definition=definition)
    finally:
        project_client.close()
        credential.close()


def build_foundry_chat_client() -> FoundryChatClient:
    settings = HitlFoundrySettings.from_env()
    return FoundryChatClient(
        project_endpoint=settings.project_endpoint,
        model=settings.chat_model,
        credential=AzureCliCredential(),
    )


def build_hitl_foundry_agent() -> FoundryAgent:
    settings = HitlFoundrySettings.from_env()
    ensure_hitl_prompt_agent_exists(settings)

    return FoundryAgent(
        project_endpoint=settings.project_endpoint,
        agent_name=settings.agent_name,
        credential=AzureCliCredential(),
        allow_preview=True,
    )
