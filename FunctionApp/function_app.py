from __future__ import annotations

import html

import azure.functions as func

from approval_shared import enqueue_approval_decision, verify_signed_token


app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)


def _html_response(title: str, body: str, status_code: int = 200) -> func.HttpResponse:
    markup = (
        "<html><body style=\"font-family:Segoe UI, sans-serif; padding:24px;\">"
        f"<h2>{html.escape(title)}</h2>"
        f"<p>{html.escape(body)}</p>"
        "</body></html>"
    )
    return func.HttpResponse(markup, status_code=status_code, mimetype="text/html")


def _confirmation_page(expected_decision: str, token: str) -> func.HttpResponse:
    """
    Returns an interstitial HTML page with a POST form.

    This defeats email link scanners (Safe Links, Defender for Office 365, etc.) that
    automatically pre-fetch GET URLs to scan them, which would otherwise auto-trigger
    the approval before the recipient even sees the email.
    """
    is_approve = expected_decision == "APPROVED"
    title = "Confirm approval" if is_approve else "Confirm denial"
    button_label = "Approve request" if is_approve else "Deny request"
    button_color = "#0a7d2c" if is_approve else "#b00020"
    description = (
        "You are about to <strong>approve</strong> this change request."
        if is_approve
        else "You are about to <strong>deny</strong> this change request."
    )

    safe_token = html.escape(token, quote=True)
    markup = f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <meta name="robots" content="noindex,nofollow">
  <title>{html.escape(title)}</title>
  <style>
    body {{ font-family: Segoe UI, sans-serif; padding: 32px; max-width: 560px; margin: 0 auto; color: #1f1f1f; }}
    h2 {{ margin-top: 0; }}
    .card {{ border: 1px solid #e0e0e0; border-radius: 8px; padding: 24px; background: #fff; }}
    button {{ background: {button_color}; color: #fff; border: 0; padding: 12px 22px; border-radius: 6px; font-size: 15px; cursor: pointer; }}
    button:hover {{ filter: brightness(1.08); }}
    p {{ line-height: 1.5; }}
    .muted {{ color: #666; font-size: 12px; margin-top: 24px; }}
  </style>
</head>
<body>
  <div class="card">
    <h2>{html.escape(title)}</h2>
    <p>{description}</p>
    <p>Click the button below to record your decision. This step is required so automated email scanners do not submit on your behalf.</p>
    <form method="POST" action="/api/confirm">
      <input type="hidden" name="token" value="{safe_token}">
      <input type="hidden" name="decision" value="{html.escape(expected_decision)}">
      <button type="submit">{html.escape(button_label)}</button>
    </form>
    <p class="muted">If you did not initiate this request, simply close this page.</p>
  </div>
</body>
</html>"""
    return func.HttpResponse(markup, status_code=200, mimetype="text/html")


def _render_confirmation(request: func.HttpRequest, expected_decision: str) -> func.HttpResponse:
    token = request.params.get("token")
    if not token:
        return _html_response("Missing token", "The approval link is missing its token.", status_code=400)

    try:
        # Verify signature/decision/expiry up front to fail fast on tampered links,
        # but DO NOT enqueue anything until the human POSTs the confirmation form.
        verify_signed_token(token, expected_decision=expected_decision)
    except ValueError as exc:
        return _html_response("Invalid link", str(exc), status_code=400)

    return _confirmation_page(expected_decision=expected_decision, token=token)


@app.route(route="approve", methods=["GET"])
def approve(req: func.HttpRequest) -> func.HttpResponse:
    return _render_confirmation(req, expected_decision="APPROVED")


@app.route(route="deny", methods=["GET"])
def deny(req: func.HttpRequest) -> func.HttpResponse:
    return _render_confirmation(req, expected_decision="DENIED")


@app.route(route="confirm", methods=["POST"])
def confirm(req: func.HttpRequest) -> func.HttpResponse:
    try:
        form = req.form
    except Exception:
        form = {}

    token = (form.get("token") if form else None) or req.params.get("token")
    decision = (form.get("decision") if form else None) or req.params.get("decision")
    actor = req.params.get("actor", "email-recipient")

    if not token or decision not in ("APPROVED", "DENIED"):
        return _html_response("Invalid submission", "Missing or invalid token/decision.", status_code=400)

    try:
        payload = verify_signed_token(token, expected_decision=decision)
        message = enqueue_approval_decision(
            approval_id=payload["approval_id"],
            decision=payload["decision"],
            actor=actor,
        )
    except ValueError as exc:
        return _html_response("Invalid link", str(exc), status_code=400)
    except Exception as exc:
        return _html_response("Processing error", str(exc), status_code=500)

    title = "Request approved" if message["decision"] == "APPROVED" else "Request denied"
    body = f"Approval {message['approval_id']} recorded as {message['decision']}."
    return _html_response(title, body)