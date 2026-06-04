from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
import uuid
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

from azure.identity import DefaultAzureCredential
from azure.core.exceptions import ResourceExistsError
from azure.storage.queue import QueueClient


def _env_first(*names: str) -> str | None:
    for name in names:
        value = os.getenv(name)
        if value:
            return value
    return None


def _require_env(*names: str) -> str:
    value = _env_first(*names)
    if not value:
        joined = ", ".join(names)
        raise RuntimeError(f"Missing required environment variable. Set one of: {joined}")
    return value


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _utc_now_iso() -> str:
    return _utc_now().replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _token_secret() -> bytes:
    return _require_env("APPROVAL_HMAC_SECRET").encode("utf-8")


def _encode_token(payload: dict[str, Any]) -> str:
    encoded_payload = base64.urlsafe_b64encode(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).decode("utf-8").rstrip("=")
    signature = hmac.new(_token_secret(), encoded_payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{encoded_payload}.{signature}"


def _decode_payload(encoded_payload: str) -> dict[str, Any]:
    padding = "=" * (-len(encoded_payload) % 4)
    raw = base64.urlsafe_b64decode(f"{encoded_payload}{padding}".encode("utf-8"))
    return json.loads(raw.decode("utf-8"))


def create_signed_token(approval_id: str, decision: str, expires_in_seconds: int = 900) -> str:
    expires_at = int(time.time()) + expires_in_seconds
    payload = {
        "approval_id": approval_id,
        "decision": decision,
        "expires_at": expires_at,
    }
    return _encode_token(payload)


def verify_signed_token(token: str, expected_decision: str | None = None) -> dict[str, Any]:
    try:
        encoded_payload, signature = token.split(".", maxsplit=1)
    except ValueError as exc:
        raise ValueError("Malformed token.") from exc

    expected_signature = hmac.new(
        _token_secret(),
        encoded_payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(signature, expected_signature):
        raise ValueError("Invalid token signature.")

    payload = _decode_payload(encoded_payload)
    expires_at = int(payload["expires_at"])
    if expires_at < int(time.time()):
        raise ValueError("Token expired.")

    if expected_decision and payload.get("decision") != expected_decision:
        raise ValueError("Unexpected decision in token.")
    return payload


def build_approval_links(approval_id: str, expires_in_seconds: int = 900) -> dict[str, str]:
    base_url = _require_env("APPROVAL_FUNCTION_BASE_URL").rstrip("/")
    approve_token = create_signed_token(approval_id=approval_id, decision="APPROVED", expires_in_seconds=expires_in_seconds)
    deny_token = create_signed_token(approval_id=approval_id, decision="DENIED", expires_in_seconds=expires_in_seconds)
    return {
        "approve_url": f"{base_url}/api/approve?token={quote(approve_token)}",
        "deny_url": f"{base_url}/api/deny?token={quote(deny_token)}",
    }


def _build_queue_client() -> QueueClient:
    queue_name = os.getenv("APPROVAL_QUEUE_NAME", "approval-decisions")
    queue_service_uri = os.getenv("APPROVAL_QUEUE_SERVICE_URI") or os.getenv("AzureWebJobsStorage__queueServiceUri")
    if queue_service_uri:
        client = QueueClient(
            account_url=queue_service_uri,
            queue_name=queue_name,
            credential=DefaultAzureCredential(),
        )
    else:
        connection_string = _require_env("APPROVAL_QUEUE_CONNECTION_STRING", "AzureWebJobsStorage")
        client = QueueClient.from_connection_string(connection_string, queue_name)
    try:
        client.create_queue()
    except ResourceExistsError:
        pass
    return client


def enqueue_approval_decision(approval_id: str, decision: str, actor: str = "email-link") -> dict[str, Any]:
    message = {
        "approval_id": approval_id,
        "decision": decision,
        "actor": actor,
        "resolved_at": _utc_now_iso(),
    }
    client = _build_queue_client()
    client.send_message(json.dumps(message))
    return message


def prepare_email_approval(
    subject: str,
    summary: str,
    recipient_email: str | None = None,
    expires_in_seconds: int = 900,
) -> dict[str, Any]:
    """Build an approval package (id + signed URLs + ready-to-send html body).

    NOTE: This function does NOT actually send the email. The MAF agent is
    expected to take the returned ``html`` body and call the Azure MCP
    ``communication`` tool to deliver it via Azure Communication Services.
    """
    approval_id = str(uuid.uuid4())
    recipient = recipient_email or _require_env("APPROVAL_RECIPIENT_EMAIL")
    links = build_approval_links(approval_id=approval_id, expires_in_seconds=expires_in_seconds)
    html_body = (
        "<html><body style=\"font-family:Segoe UI, sans-serif;\">"
        f"<h2>{subject}</h2>"
        f"<p>{summary}</p>"
        f"<p style=\"margin-top:24px;\">"
        f"<a href=\"{links['approve_url']}\" style=\"background:#107c10;color:#fff;padding:10px 18px;border-radius:4px;text-decoration:none;margin-right:8px;\">Approve</a>"
        f"<a href=\"{links['deny_url']}\" style=\"background:#d13438;color:#fff;padding:10px 18px;border-radius:4px;text-decoration:none;\">Deny</a>"
        "</p>"
        f"<p style=\"color:#666;font-size:12px;margin-top:24px;\">Approval id: {approval_id}</p>"
        "</body></html>"
    )
    return {
        "approval_id": approval_id,
        "recipient_email": recipient,
        "from_email": os.getenv("ACS_FROM_EMAIL", ""),
        "subject": subject,
        "summary": summary,
        "approve_url": links["approve_url"],
        "deny_url": links["deny_url"],
        "html_body": html_body,
        "expires_at": int(time.time()) + expires_in_seconds,
    }


def wait_for_approval_decision(approval_id: str, timeout_seconds: int = 900, poll_interval_seconds: int = 5) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_seconds
    client = _build_queue_client()

    while time.monotonic() < deadline:
        messages = list(client.receive_messages(messages_per_page=1, visibility_timeout=30))
        if not messages:
            time.sleep(poll_interval_seconds)
            continue

        message = messages[0]
        payload = json.loads(message.content)
        client.delete_message(message.id, message.pop_receipt)
        if payload.get("approval_id") == approval_id:
            return payload

    return {
        "approval_id": approval_id,
        "decision": "TIMED_OUT",
        "actor": "system",
        "resolved_at": _utc_now_iso(),
    }