"""Authentication, credential management, and audit logging for Cloud Run deployment.

This module handles three responsibilities:
1. Verify the caller's identity from the Cloud Run Bearer token (Google Identity Token)
2. Fetch and refresh the caller's GWS OAuth token from Secret Manager
3. Write structured audit log entries to Cloud Logging

Design rationale:
- Each admin uses their own OAuth token stored in Secret Manager under
  the key gws-token-{google_sub}. This means GWS API calls are made with
  the caller's own permissions, not a shared service account. Admins cannot
  perform operations they are not authorised for in GWS.
- The Google Identity Token (Bearer) is issued by Cloud Run IAM and identifies
  the caller by their Google Account sub (stable unique ID) and email. This is
  used both to look up the correct GWS token and to populate the audit log.
- Audit entries are written to Cloud Logging under the logger 'gws-mcp-audit'
  and can be queried in Log Explorer by caller_email, tool name, or time range.
"""

import json
import os
from datetime import datetime, timezone
from functools import wraps

import google.auth.transport.requests
import google.cloud.logging
from google.cloud import secretmanager
from google.oauth2 import id_token
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# GCP project ID — injected via Cloud Run environment variable
GCP_PROJECT_ID = os.environ.get("GCP_PROJECT_ID", "")

# Secret Manager naming convention: gws-token-{google_sub}
# Each admin has their own secret populated by onboard_admin.py.
SECRET_PREFIX = "gws-token"

# Cloud Logging logger name — query with:
#   logName="projects/PROJECT_ID/logs/gws-mcp-audit"
AUDIT_LOGGER_NAME = "gws-mcp-audit"

# Google OAuth2 scopes — must match the scopes used during onboarding
SCOPES = [
    "https://www.googleapis.com/auth/admin.directory.user",
    "https://www.googleapis.com/auth/admin.directory.group",
    "https://www.googleapis.com/auth/apps.groups.settings",
    "https://www.googleapis.com/auth/apps.licensing",
    "https://www.googleapis.com/auth/ediscovery",
    "https://www.googleapis.com/auth/admin.directory.customer",
    "https://www.googleapis.com/auth/admin.directory.orgunit",
    "https://www.googleapis.com/auth/admin.directory.domain",
    "https://www.googleapis.com/auth/accesscontextmanager",   # narrowed from cloud-platform
    "https://www.googleapis.com/auth/chrome.management.policy",
    "https://www.googleapis.com/auth/cloud-identity.policies",
]

# ---------------------------------------------------------------------------
# Lazy-initialised clients (avoid initialising at import time in tests)
# ---------------------------------------------------------------------------

_sm_client = None
_log_client = None
_audit_logger = None


def _get_sm_client():
    global _sm_client
    if _sm_client is None:
        _sm_client = secretmanager.SecretManagerServiceClient()
    return _sm_client


def _get_audit_logger():
    global _log_client, _audit_logger
    if _audit_logger is None:
        _log_client = google.cloud.logging.Client(project=GCP_PROJECT_ID)
        _audit_logger = _log_client.logger(AUDIT_LOGGER_NAME)
    return _audit_logger


# ---------------------------------------------------------------------------
# Identity verification
# ---------------------------------------------------------------------------

def verify_identity_token(bearer_token: str) -> dict:
    """Verify a Google Identity Token and return caller identity.

    Cloud Run injects IAM authentication — every inbound request must carry
    a valid Google Identity Token as `Authorization: Bearer <token>`. This
    function verifies the token signature and extracts the caller's stable
    Google Account sub (used as the Secret Manager key) and email address
    (used in audit logs).

    Args:
        bearer_token: Raw token string, without the 'Bearer ' prefix.

    Returns:
        dict with keys:
          - sub: Stable Google Account unique ID (str)
          - email: Caller's Google Account email (str)

    Raises:
        ValueError: If the token is invalid, expired, or cannot be verified.
    """
    try:
        request = google.auth.transport.requests.Request()
        payload = id_token.verify_oauth2_token(bearer_token, request)
        return {
            "sub": payload["sub"],
            "email": payload["email"],
        }
    except Exception as e:
        raise ValueError(f"Identity token verification failed: {e}")


# ---------------------------------------------------------------------------
# Credential management
# ---------------------------------------------------------------------------

# Per-sub in-process cache to avoid Secret Manager round-trips on every call.
# Keys are google_sub strings; values are google.oauth2.credentials.Credentials.
# This cache lives for the lifetime of the Cloud Run instance.
_credentials_cache: dict = {}


def get_user_credentials(caller: dict) -> Credentials:
    """Fetch and return the GWS OAuth credentials for the given caller.

    Looks up the caller's OAuth token from Secret Manager using their Google
    Account sub as the key (secret name: gws-token-{sub}). Refreshes the
    token if expired and writes the updated token back to Secret Manager as
    a new secret version.

    The in-process cache (_credentials_cache) avoids Secret Manager calls on
    every tool invocation within the same Cloud Run instance lifetime.

    Args:
        caller: dict with 'sub' and 'email' keys, as returned by
                verify_identity_token().

    Returns:
        Valid google.oauth2.credentials.Credentials for the caller.

    Raises:
        ValueError: If no secret exists for this caller (not onboarded),
                    or if the token is expired and cannot be refreshed
                    (requires re-onboarding).
    """
    sub = caller["sub"]
    email = caller["email"]

    # Return cached credentials if still valid
    cached = _credentials_cache.get(sub)
    if cached and cached.valid:
        return cached

    secret_name = f"projects/{GCP_PROJECT_ID}/secrets/{SECRET_PREFIX}-{sub}/versions/latest"
    sm = _get_sm_client()

    try:
        response = sm.access_secret_version(name=secret_name)
    except Exception as e:
        raise ValueError(
            f"No GWS token found for {email} (sub={sub}). "
            f"Run onboard_admin.py to authorise this admin. Error: {e}"
        )

    token_data = json.loads(response.payload.data.decode())
    creds = Credentials.from_authorized_user_info(token_data, SCOPES)

    if not creds.valid:
        if creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
                # Write refreshed token back to Secret Manager as a new version.
                # Cloud Run service account needs roles/secretmanager.secretVersionAdder.
                parent = f"projects/{GCP_PROJECT_ID}/secrets/{SECRET_PREFIX}-{sub}"
                sm.add_secret_version(
                    parent=parent,
                    payload={"data": creds.to_json().encode()},
                )
            except Exception as e:
                raise ValueError(
                    f"Token for {email} is expired and refresh failed. "
                    f"Re-run onboard_admin.py. Error: {e}"
                )
        else:
            raise ValueError(
                f"Token for {email} is invalid and has no refresh token. "
                f"Re-run onboard_admin.py."
            )

    _credentials_cache[sub] = creds
    return creds


# ---------------------------------------------------------------------------
# Audit logging
# ---------------------------------------------------------------------------

# Fields that must never appear in audit logs.
_SENSITIVE_PARAM_KEYS = {"password", "token", "secret", "credentials", "value_json"}


def _sanitise_params(params: dict) -> dict:
    """Remove sensitive keys from params before logging.

    Prevents passwords and token values from appearing in audit logs.
    Replacement value is a fixed placeholder so log consumers can see
    a sensitive field was present without seeing its value.
    """
    return {
        k: "[REDACTED]" if k in _SENSITIVE_PARAM_KEYS else v
        for k, v in params.items()
    }


def write_audit_log(caller: dict, tool_name: str, params: dict, result: str) -> None:
    """Write a structured audit log entry to Cloud Logging.

    Entries are written to the logger 'gws-mcp-audit' and are queryable
    in Google Cloud Log Explorer:
      logName="projects/PROJECT_ID/logs/gws-mcp-audit"
      jsonPayload.caller_email="admin@yourdomain.com"
      jsonPayload.tool="admin_create_user"

    Sensitive parameters (passwords, tokens) are redacted before logging.
    The result string is truncated to 500 characters.

    Args:
        caller: dict with 'sub' and 'email', from verify_identity_token().
        tool_name: Name of the MCP tool that was invoked.
        params: Tool call parameters (will be sanitised).
        result: Return value string from the tool.
    """
    logger = _get_audit_logger()
    logger.log_struct(
        {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "caller_email": caller["email"],
            "caller_sub": caller["sub"],
            "tool": tool_name,
            "params": _sanitise_params(params),
            "result_summary": result[:500],
        },
        severity="INFO",
    )


# ---------------------------------------------------------------------------
# Tool decorator
# ---------------------------------------------------------------------------

def gws_tool(fn):
    """Decorator that adds identity verification, credential injection, and audit logging.

    Wraps an MCP tool function with the full Cloud Run auth pipeline:
      1. Extracts the Bearer token from the 'x-bearer-token' kwarg
         (injected by the MCP server's request context).
      2. Verifies the caller identity via verify_identity_token().
      3. Fetches the caller's GWS credentials via get_user_credentials().
      4. Injects credentials as '_creds' kwarg into the wrapped function.
      5. Writes an audit log entry after the call completes.

    If identity verification or credential lookup fails, returns the error
    string to the MCP client instead of raising an exception.

    Usage:
        @mcp.tool()
        @gws_tool
        def admin_list_users(max_results: int = 100, _creds=None) -> str:
            service = build('admin', 'directory_v1', credentials=_creds)
            ...
    """
    @wraps(fn)
    def wrapper(*args, **kwargs):
        # Extract Bearer token passed via MCP request context.
        # In Cloud Run SSE mode the server middleware injects this kwarg.
        # In local stdio mode this key is absent — credentials fall back
        # to the local get_credentials() function in mcp_server.py.
        bearer_token = kwargs.pop("_bearer_token", None)

        if not bearer_token:
            # Local development fallback: no auth enforcement
            return fn(*args, **kwargs)

        try:
            caller = verify_identity_token(bearer_token)
        except ValueError as e:
            return f"Authentication error: {e}"

        try:
            creds = get_user_credentials(caller)
        except ValueError as e:
            return f"Credential error: {e}"

        kwargs["_creds"] = creds

        result = fn(*args, **kwargs)

        # Audit log is best-effort — do not fail the call if logging fails
        try:
            write_audit_log(caller, fn.__name__, kwargs, str(result))
        except Exception:
            pass

        return result

    return wrapper
