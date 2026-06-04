from __future__ import annotations

import os
import sys
import warnings
from pathlib import Path
from typing import Any

# Make shared approval helpers (used by DevUI and Azure Function) importable.
sys.path.insert(0, str(Path(__file__).parent / "FunctionApp"))

from agent_framework import Agent
from agent_framework.devui import serve
from agent_framework.orchestrations import SequentialBuilder
from dotenv import load_dotenv

from approval_shared import prepare_email_approval, wait_for_approval_decision
from foundry_hitl import build_foundry_chat_client, build_hitl_foundry_agent


# ---------------------------------------------------------------------------
# Local Python tools
# ---------------------------------------------------------------------------

def load_demo_context() -> dict[str, Any]:
    """Return a mock change-request context the planner will use."""
    return {
        "change_request": "Pause external outbound email campaigns while a "
                          "ransomware-related review is in progress.",
        "risk": "Medium operational impact, low patient-safety impact.",
        "requester": "incident.commander@eventoarrow.local",
        "approver_email": os.getenv("APPROVAL_RECIPIENT_EMAIL", "frdeange@microsoft.com"),
        "from_email": os.getenv("ACS_FROM_EMAIL", ""),
        "business_justification": (
            "The communications platform must not send non-essential traffic "
            "until the incident lead confirms that outbound messages are safe "
            "and compliant."
        ),
    }


def request_email_approval(subject: str, summary: str, recipient_email: str = "") -> dict[str, Any]:
    """Prepare a signed approval package (id, approve/deny URLs, HTML body).

    No email is sent here. The downstream Foundry HITL agent will pick up the
    returned fields and call its MCP email tool to deliver the message.
    """
    return prepare_email_approval(
        subject=subject,
        summary=summary,
        recipient_email=recipient_email or None,
    )


def wait_for_human_approval(approval_id: str, timeout_seconds: int = 900) -> dict[str, Any]:
    """Block until the human clicks Approve/Deny (poll Storage Queue)."""
    return wait_for_approval_decision(approval_id=approval_id, timeout_seconds=timeout_seconds)


# ---------------------------------------------------------------------------
# Workflow
# ---------------------------------------------------------------------------

def main() -> None:
    load_dotenv()

    chat_client = build_foundry_chat_client()
    hitl_agent = build_hitl_foundry_agent()

    planner_agent = Agent(
        name="Change Planner",
        client=chat_client,
        tools=[load_demo_context, request_email_approval],
        instructions=(
            "You are preparing a change proposal that requires human email approval.\n"
            "\n"
            "STEP 1 - Call load_demo_context() to get the change context.\n"
            "\n"
            "STEP 2 - Build a short proposal:\n"
            "  - SUBJECT: one-line title of the change\n"
            "  - SUMMARY: 1-3 sentences explaining what and why\n"
            "  - RECIPIENT_EMAIL: use approver_email from the context\n"
            "\n"
            "STEP 3 - Call request_email_approval(SUBJECT, SUMMARY, RECIPIENT_EMAIL).\n"
            "  It returns: approval_id, recipient_email, approve_url, deny_url, html_body, from_email.\n"
            "\n"
            "STEP 4 - Output a SINGLE JSON object (no prose, no markdown) with EXACTLY these keys:\n"
            "  {\n"
            "    \"subject\": \"<SUBJECT>\",\n"
            "    \"summary\": \"<SUMMARY>\",\n"
            "    \"approval_id\": \"<approval_id>\",\n"
            "    \"recipient_email\": \"<recipient_email>\",\n"
            "    \"from_email\": \"<from_email>\",\n"
            "    \"approve_url\": \"<approve_url>\",\n"
            "    \"deny_url\": \"<deny_url>\"\n"
            "  }\n"
            "Do NOT modify the URLs. Do NOT add any extra text outside the JSON."
        ),
    )

    waiter_agent = Agent(
        name="Approval Waiter",
        client=chat_client,
        tools=[wait_for_human_approval],
        instructions=(
            "Find the previous HITL agent output and recover the `approval_id`.\n"
            "If the HITL output also references the approval_id in a sent confirmation, "
            "use that value. Otherwise look back at the planner's JSON.\n"
            "\n"
            "Call wait_for_human_approval(approval_id) once.\n"
            "\n"
            "Output ONLY a compact JSON: {\"approval_id\": ..., \"decision\": ..., "
            "\"actor\": ..., \"resolved_at\": ...}"
        ),
    )

    executor_agent = Agent(
        name="Execution Agent",
        client=chat_client,
        tools=[],
        instructions=(
            "Read the waiter's JSON. "
            "If decision == 'APPROVED', output the next operational step in 3 bullets or fewer. "
            "If decision is 'DENIED' or 'TIMED_OUT', output a single line saying "
            "the workflow is stopped and no change is applied."
        ),
    )

    workflow = SequentialBuilder(
        participants=[planner_agent, hitl_agent, waiter_agent, executor_agent],
        output_from="all",
        chain_only_agent_responses=True,
    ).build()

    serve(
        entities=[workflow],
        auto_open=True,
        auth_enabled=False,
    )


if __name__ == "__main__":
    main()
