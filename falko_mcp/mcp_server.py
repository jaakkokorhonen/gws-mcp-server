import os
import sys
import json
from functools import wraps
from mcp.server.fastmcp import FastMCP
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

# ---------------------------------------------------------------------------
# CLOUD RUN MULTI-ADMIN ARCHITECTURE
# ---------------------------------------------------------------------------
# Each admin authenticates with their own Google OAuth token, which is stored
# in Secret Manager under the key "gws-token-{google_sub}".
#
# Per-request flow:
#   1. MCP client sends Bearer token (Google Identity Token) in the
#      Authorization header.
#   2. get_caller_identity() verifies the token and extracts email + sub.
#   3. get_user_credentials(sub) fetches the admin's GWS OAuth token from
#      Secret Manager and refreshes it if expired.
#   4. The tool executes using that admin's own credentials, so GWS enforces
#      their personal IAM permissions — not a shared service account.
#   5. audit_log() writes a structured log entry to Cloud Logging with
#      caller email, tool name, parameters, and result summary.
#
# This means:
#   - Different admins have different GWS permissions (no shared super-admin).
#   - Every action is traceable to a specific person in Cloud Logging.
#   - No Domain-Wide Delegation (DWD) needed — each token is the real user.
#
# For local development (non-Cloud-Run), set env var FALKO_ENV=local.
# In local mode, get_credentials() falls back to the original InstalledAppFlow
# / token.json approach so the existing workflow still works.
# ---------------------------------------------------------------------------

SCOPES = [
    "https://www.googleapis.com/auth/admin.directory.user",
    "https://www.googleapis.com/auth/admin.directory.group",
    "https://www.googleapis.com/auth/apps.groups.settings",
    "https://www.googleapis.com/auth/apps.licensing",
    "https://www.googleapis.com/auth/ediscovery",
    "https://www.googleapis.com/auth/admin.directory.customer",
    "https://www.googleapis.com/auth/admin.directory.orgunit",
    "https://www.googleapis.com/auth/admin.directory.domain",
    # Narrowed from 'cloud-platform' (too broad — full GCP access).
    # Access Context Manager only needs this specific scope:
    "https://www.googleapis.com/auth/accesscontextmanager",
    "https://www.googleapis.com/auth/chrome.management.policy",
    "https://www.googleapis.com/auth/cloud-identity.policies"
]

IS_CLOUD_RUN = os.environ.get("FALKO_ENV") != "local"
GCP_PROJECT_ID = os.environ.get("GCP_PROJECT_ID", "")

mcp = FastMCP("falko-admin-mcp")

# ---------------------------------------------------------------------------
# CALLER IDENTITY
# ---------------------------------------------------------------------------

def get_caller_identity(bearer_token: str) -> dict:
    """Verify a Google Identity Token and return caller email + sub.

    The token is the value from the 'Authorization: Bearer ...' header that
    Cloud Run's --no-allow-unauthenticated enforcement requires on every
    inbound request. It is a short-lived OIDC token (1 h), not a GWS OAuth
    access token.

    Returns a dict with keys 'email' and 'sub' (stable unique Google account
    ID used as the Secret Manager key for this admin's GWS credentials).
    """
    from google.oauth2 import id_token as google_id_token
    import google.auth.transport.requests as google_requests

    request = google_requests.Request()
    payload = google_id_token.verify_oauth2_token(bearer_token, request)
    return {
        "sub": payload["sub"],      # stable ID — used as secret key suffix
        "email": payload["email"],  # human-readable — used in audit logs
    }

# ---------------------------------------------------------------------------
# PER-USER CREDENTIALS FROM SECRET MANAGER
# ---------------------------------------------------------------------------

# Module-level cache: avoids re-parsing JSON from Secret Manager on every call
# within the same Cloud Run instance. Keyed by sub.
_credentials_cache: dict = {}

def get_user_credentials(sub: str) -> Credentials:
    """Fetch and return the GWS OAuth credentials for a specific admin.

    The credentials are stored in Secret Manager as JSON under the secret ID
    'gws-token-{sub}'. If the access token is expired, it is refreshed
    automatically and the updated token is written back as a new secret
    version so the next invocation starts with a valid token.

    Raises ValueError if no secret exists for this sub (admin not onboarded).
    """
    global _credentials_cache

    cached = _credentials_cache.get(sub)
    if cached and cached.valid:
        return cached

    from google.cloud import secretmanager
    sm = secretmanager.SecretManagerServiceClient()
    secret_name = f"projects/{GCP_PROJECT_ID}/secrets/gws-token-{sub}/versions/latest"

    try:
        response = sm.access_secret_version(name=secret_name)
    except Exception as e:
        raise ValueError(
            f"No credentials found for sub={sub}. "
            f"Run the onboarding script for this admin. ({e})"
        )

    token_data = json.loads(response.payload.data.decode())
    creds = Credentials.from_authorized_user_info(token_data, SCOPES)

    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        # Write refreshed token back as a new secret version so the next
        # invocation does not need to refresh again.
        _update_secret(sm, sub, creds.to_json())

    _credentials_cache[sub] = creds
    return creds

def _update_secret(sm, sub: str, new_value: str):
    """Add a new version to the admin's Secret Manager secret.

    Secret Manager versions are immutable, so a refresh creates a new version
    rather than modifying the existing one. The Cloud Run service account
    needs roles/secretmanager.secretVersionAdder on these secrets.
    """
    parent = f"projects/{GCP_PROJECT_ID}/secrets/gws-token-{sub}"
    sm.add_secret_version(
        parent=parent,
        payload={"data": new_value.encode()}
    )

# ---------------------------------------------------------------------------
# LOCAL FALLBACK (InstalledAppFlow / token.json)
# ---------------------------------------------------------------------------

def get_local_credentials() -> Credentials:
    """Original OAuth flow for local development (FALKO_ENV=local).

    Uses InstalledAppFlow to open a browser for consent on first run, then
    caches the token in token.json next to mcp_server.py.
    This path is NOT executed in Cloud Run.
    """
    creds = None
    script_dir = os.path.dirname(os.path.abspath(__file__))
    token_path = os.path.join(script_dir, "token.json")

    if os.path.exists(token_path):
        try:
            creds = Credentials.from_authorized_user_file(token_path, SCOPES)
        except Exception:
            creds = None

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception:
                creds = None

        if not creds:
            client_secrets_path = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
            if not client_secrets_path:
                search_dirs = [script_dir, os.path.dirname(script_dir)]
                for d in search_dirs:
                    if not os.path.exists(d):
                        continue
                    for f in os.listdir(d):
                        if f.startswith("client_secret_") and f.endswith(".json"):
                            path = os.path.join(d, f)
                            try:
                                with open(path, "r") as fh:
                                    data = json.load(fh)
                                    if "installed" in data:
                                        client_secrets_path = path
                                        break
                            except Exception:
                                pass
                    if client_secrets_path:
                        break

                if not client_secrets_path:
                    for d in search_dirs:
                        if not os.path.exists(d):
                            continue
                        for f in os.listdir(d):
                            if f.startswith("client_secret_") and f.endswith(".json"):
                                client_secrets_path = os.path.join(d, f)
                                break
                        if client_secrets_path:
                            break

            if not client_secrets_path or not os.path.exists(client_secrets_path):
                raise ValueError(
                    "GOOGLE_APPLICATION_CREDENTIALS not set and no "
                    "client_secret_*.json found."
                )

            flow = InstalledAppFlow.from_client_secrets_file(
                client_secrets_path, SCOPES
            )
            creds = flow.run_local_server(port=0)

        with open(token_path, "w") as token:
            token.write(creds.to_json())

    return creds

# ---------------------------------------------------------------------------
# AUDIT LOGGING
# ---------------------------------------------------------------------------

def audit_log(caller: dict, tool_name: str, params: dict, result: str):
    """Write a structured audit log entry to Cloud Logging.

    Each entry records:
      - caller_email: human-readable identity for audit reports
      - caller_sub:   stable Google account ID, survives email renames
      - tool:         MCP tool function name
      - params:       sanitised input parameters (passwords are redacted)
      - result_summary: first 300 chars of the return value

    Entries appear in Google Cloud Logging under the log name
    'gws-mcp-audit' and can be queried in Log Explorer or exported to
    BigQuery for compliance reporting.

    In local mode, logs are printed to stderr instead.
    """
    from datetime import datetime, timezone

    sanitised_params = {
        k: "[REDACTED]" if "password" in k.lower() else v
        for k, v in params.items()
    }

    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "caller_email": caller.get("email", "local"),
        "caller_sub": caller.get("sub", "local"),
        "tool": tool_name,
        "params": sanitised_params,
        "result_summary": result[:300],
    }

    if IS_CLOUD_RUN:
        import google.cloud.logging
        log_client = google.cloud.logging.Client()
        log_client.logger("gws-mcp-audit").log_struct(entry, severity="INFO")
    else:
        print(f"[AUDIT] {json.dumps(entry)}", file=sys.stderr)

# ---------------------------------------------------------------------------
# AUTH + AUDIT DECORATOR
# ---------------------------------------------------------------------------

def with_auth_and_audit(fn):
    """Decorator applied to every MCP tool.

    In Cloud Run mode:
      - Extracts and verifies the caller's Bearer token from the
        'X-Falko-Bearer' parameter (FastMCP does not expose raw HTTP headers,
        so the token is passed as a hidden parameter by the MCP client wrapper
        or a sidecar proxy that injects it).
      - Fetches the caller's GWS credentials from Secret Manager.
      - Passes credentials as '_creds' to the wrapped function.
      - Writes an audit log entry after the call.

    In local mode (FALKO_ENV=local):
      - Uses get_local_credentials() and a synthetic 'local' caller identity.
      - Audit entries are printed to stderr.

    NOTE: Until FastMCP exposes raw HTTP headers natively, the recommended
    approach is to deploy a lightweight Cloud Run sidecar or Cloud Endpoints
    proxy that validates the Identity Token and injects X-Falko-Sub and
    X-Falko-Email as trusted internal headers before forwarding to this
    server. Then replace get_caller_identity() with a header read.
    """
    @wraps(fn)
    def wrapper(*args, _bearer_token: str = "", **kwargs):
        if IS_CLOUD_RUN:
            if not _bearer_token:
                return "Error: missing _bearer_token. The MCP client must pass the Google Identity Token."
            try:
                caller = get_caller_identity(_bearer_token)
            except Exception as e:
                return f"Error: identity verification failed — {e}"
            try:
                creds = get_user_credentials(caller["sub"])
            except ValueError as e:
                return f"Error: {e}"
        else:
            caller = {"email": "local", "sub": "local"}
            creds = get_local_credentials()

        result = fn(*args, _creds=creds, **kwargs)
        audit_log(caller, fn.__name__, kwargs, str(result))
        return result

    return wrapper

# ---------------------------------------------------------------------------
# === 1. USERS (Directory API) ===
# ---------------------------------------------------------------------------

@mcp.tool()
@with_auth_and_audit
def admin_list_users(max_results: int = 100, _creds=None) -> str:
    """List users in the Google Workspace domain using the Directory API."""
    service = build("admin", "directory_v1", credentials=_creds)
    # TODO: Add full pagination via nextPageToken loop for domains > 500 users.
    try:
        results = service.users().list(
            customer="my_customer", maxResults=max_results, orderBy="email"
        ).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    users = results.get("users", [])
    if not users:
        return "No users found."
    return "\n".join(
        [f"{u['primaryEmail']} ({u['name']['fullName']})" for u in users]
    )

@mcp.tool()
@with_auth_and_audit
def admin_create_user(
    primary_email: str,
    given_name: str,
    family_name: str,
    password: str,
    _creds=None,
) -> str:
    """Create a new user account in Google Workspace."""
    import hashlib

    if len(password) < 8:
        return "Error: password must be at least 8 characters."

    service = build("admin", "directory_v1", credentials=_creds)
    body = {
        "primaryEmail": primary_email,
        "name": {"givenName": given_name, "familyName": family_name},
        # Hash before sending — do not transmit plaintext passwords.
        "password": hashlib.sha1(password.encode()).hexdigest(),
        "hashFunction": "SHA-1",
        # Force the new user to set their own password on first login.
        "changePasswordAtNextLogin": True,
    }
    try:
        user = service.users().insert(body=body).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    return f"User created: {user['primaryEmail']} (ID: {user['id']})"

@mcp.tool()
@with_auth_and_audit
def admin_update_user(
    user_email: str,
    suspended: bool = None,
    org_unit_path: str = None,
    _creds=None,
) -> str:
    """Update user account settings (suspend/resume, move to organizational unit)."""
    service = build("admin", "directory_v1", credentials=_creds)
    body = {}
    if suspended is not None:
        body["suspended"] = suspended
    if org_unit_path is not None:
        body["orgUnitPath"] = org_unit_path
    # TODO: Extend with name, recoveryEmail, recoveryPhone, changePasswordAtNextLogin.
    if not body:
        return "No update values specified."
    try:
        user = service.users().patch(userKey=user_email, body=body).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    return f"User {user_email} updated: {json.dumps(body)}"

# ---------------------------------------------------------------------------
# === 2. GROUPS (Directory API & Groups Settings API) ===
# ---------------------------------------------------------------------------

@mcp.tool()
@with_auth_and_audit
def admin_list_groups(max_results: int = 100, _creds=None) -> str:
    """List groups in the Google Workspace domain using the Directory API."""
    service = build("admin", "directory_v1", credentials=_creds)
    # TODO: Add full pagination via nextPageToken loop.
    try:
        results = service.groups().list(
            customer="my_customer", maxResults=max_results
        ).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    groups = results.get("groups", [])
    if not groups:
        return "No groups found."
    return "\n".join(
        [f"{g['email']} ({g['name']}) - ID: {g['id']}" for g in groups]
    )

@mcp.tool()
@with_auth_and_audit
def admin_create_group(
    group_email: str, group_name: str, description: str = "", _creds=None
) -> str:
    """Create a new Google Workspace group."""
    service = build("admin", "directory_v1", credentials=_creds)
    body = {"email": group_email, "name": group_name, "description": description}
    try:
        group = service.groups().insert(body=body).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    return f"Group created: {group['email']} (ID: {group['id']})"

@mcp.tool()
@with_auth_and_audit
def admin_add_group_member(
    group_email: str, member_email: str, role: str = "MEMBER", _creds=None
) -> str:
    """Add a new member to a Google Workspace group."""
    VALID_ROLES = {"MEMBER", "MANAGER", "OWNER"}
    if role not in VALID_ROLES:
        return f"Invalid role '{role}'. Must be one of: {', '.join(sorted(VALID_ROLES))}"

    service = build("admin", "directory_v1", credentials=_creds)
    body = {"email": member_email, "role": role}
    try:
        member = service.members().insert(groupKey=group_email, body=body).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    return f"Added {member_email} as {role} to group {group_email}"

@mcp.tool()
@with_auth_and_audit
def admin_get_group_settings(group_email: str, _creds=None) -> str:
    """Get the settings of a Google Workspace group using Groups Settings API."""
    service = build("groupssettings", "v1", credentials=_creds)
    try:
        results = service.groups().get(groupUniqueId=group_email).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    return json.dumps(results, indent=2)

@mcp.tool()
@with_auth_and_audit
def admin_update_group_settings(
    group_email: str, settings_json: str, _creds=None
) -> str:
    """Update settings of a Google Workspace group using Groups Settings API."""
    try:
        body = json.loads(settings_json)
    except json.JSONDecodeError as e:
        return f"Invalid JSON in settings_json: {e}"

    service = build("groupssettings", "v1", credentials=_creds)
    try:
        results = service.groups().patch(
            groupUniqueId=group_email, body=body
        ).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    return f"Group {group_email} settings updated: {json.dumps(results, indent=2)}"

# ---------------------------------------------------------------------------
# === 3. LICENSES (License Manager API) ===
# ---------------------------------------------------------------------------

@mcp.tool()
@with_auth_and_audit
def licensing_list_user_licenses(user_email: str, _creds=None) -> str:
    """List the license assignments for a specific user using Enterprise License Manager API."""
    service = build("licensing", "v1", credentials=_creds)
    # TODO: Add admin_list_skus() discovery tool so the LLM can look up
    # valid productId/skuId values without requiring the caller to know them.
    try:
        results = service.licenseAssignments().listForUser(
            userId=user_email
        ).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    assignments = results.get("items", [])
    if not assignments:
        return f"No license assignments found for user {user_email}."
    return json.dumps(assignments, indent=2)

@mcp.tool()
@with_auth_and_audit
def licensing_assign_license(
    user_email: str, product_id: str, sku_id: str, _creds=None
) -> str:
    """Assign a license to a user in Google Workspace."""
    service = build("licensing", "v1", credentials=_creds)
    body = {"userId": user_email}
    try:
        assignment = service.licenseAssignments().insert(
            productId=product_id, skuId=sku_id, body=body
        ).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    return f"License assigned: {json.dumps(assignment, indent=2)}"

@mcp.tool()
@with_auth_and_audit
def licensing_remove_license(
    user_email: str, product_id: str, sku_id: str, _creds=None
) -> str:
    """Remove a license assignment from a user."""
    service = build("licensing", "v1", credentials=_creds)
    try:
        service.licenseAssignments().delete(
            productId=product_id, skuId=sku_id, userId=user_email
        ).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    return f"License {sku_id} removed from {user_email}."

# ---------------------------------------------------------------------------
# === 4. VAULT (Vault API) ===
# ---------------------------------------------------------------------------

@mcp.tool()
@with_auth_and_audit
def vault_list_matters(_creds=None) -> str:
    """List the matters in Google Vault using Google Cloud Vault API."""
    service = build("vault", "v1", credentials=_creds)
    try:
        results = service.matters().list().execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    matters = results.get("matters", [])
    if not matters:
        return "No matters found in Vault."
    return "\n".join(
        [f"Matter Name: {m['name']} (ID: {m['matterId']}) - State: {m['state']}" for m in matters]
    )

@mcp.tool()
@with_auth_and_audit
def vault_create_matter(name: str, description: str = "", _creds=None) -> str:
    """Create a new eDiscovery matter in Google Vault."""
    service = build("vault", "v1", credentials=_creds)
    body = {"name": name, "description": description}
    try:
        matter = service.matters().create(body=body).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    return f"Vault matter created: {matter['name']} (ID: {matter['matterId']})"

# ---------------------------------------------------------------------------
# === 5. ORGANIZATIONAL UNITS (Directory API) ===
# ---------------------------------------------------------------------------

@mcp.tool()
@with_auth_and_audit
def admin_list_orgunits(type: str = "all", _creds=None) -> str:
    """List organizational units (OUs) in the Workspace domain."""
    service = build("admin", "directory_v1", credentials=_creds)
    try:
        results = service.orgunits().list(
            customerId="my_customer", type=type
        ).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    units = results.get("organizationUnits", [])
    if not units:
        return "No organizational units found."
    return json.dumps(units, indent=2)

@mcp.tool()
@with_auth_and_audit
def admin_create_orgunit(
    name: str, parent_org_unit_path: str = "/", _creds=None
) -> str:
    """Create a new organizational unit (OU) under a parent OU."""
    service = build("admin", "directory_v1", credentials=_creds)
    body = {"name": name, "parentOrgUnitPath": parent_org_unit_path}
    try:
        ou = service.orgunits().insert(
            customerId="my_customer", body=body
        ).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    return f"Org unit created: {ou['orgUnitPath']} (ID: {ou['orgUnitId']})"

# ---------------------------------------------------------------------------
# === 6. DEVICE MANAGEMENT (Cloud Identity Devices API) ===
# ---------------------------------------------------------------------------

@mcp.tool()
@with_auth_and_audit
def identity_list_devices(customer: str = "my_customer", _creds=None) -> str:
    """List devices in Cloud Identity API."""
    service = build("cloudidentity", "v1", credentials=_creds)
    parent = (
        f"customers/{customer}"
        if not customer.startswith("customers/")
        else customer
    )
    # TODO: Add pagination — large fleets will be truncated without nextPageToken loop.
    try:
        results = service.devices().list(parent=parent).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    devices = results.get("devices", [])
    if not devices:
        return "No devices found."
    return json.dumps(devices, indent=2)

@mcp.tool()
@with_auth_and_audit
def identity_update_device_status(
    device_name: str, action: str, device_user_name: str = "", _creds=None
) -> str:
    """Execute device action (approve, block, wipe) in Cloud Identity.

    device_name: Full resource name of the device,
                 e.g. 'customers/my_customer/devices/12345'
    action:      One of 'approve', 'block', 'wipe'.
    device_user_name: Required for 'approve' and 'block'. Full resource name
                 of the deviceUser, e.g.
                 'customers/my_customer/devices/12345/deviceUsers/67890'.
                 Use identity_list_devices() to find device names, then call
                 the Cloud Identity deviceUsers.list endpoint to find the
                 deviceUser name.
    """
    service = build("cloudidentity", "v1", credentials=_creds)
    device_user_service = service.devices().deviceUsers()

    try:
        if action == "approve":
            if not device_user_name:
                return "Error: device_user_name is required for action 'approve'."
            result = device_user_service.approve(
                name=device_user_name, body={}
            ).execute()
        elif action == "block":
            if not device_user_name:
                return "Error: device_user_name is required for action 'block'."
            result = device_user_service.block(
                name=device_user_name, body={}
            ).execute()
        elif action == "wipe":
            result = service.devices().wipe(
                name=device_name, body={}
            ).execute()
        else:
            return f"Unknown device action: {action}. Valid: approve, block, wipe."
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"

    return f"Device action '{action}' executed: {json.dumps(result, indent=2)}"

# ---------------------------------------------------------------------------
# === 7. CHROME POLICIES (Chrome Policy API) ===
# ---------------------------------------------------------------------------

@mcp.tool()
@with_auth_and_audit
def chrome_update_policy(
    policy_schema: str, org_unit_id: str, value_json: str, _creds=None
) -> str:
    """Update a Chrome policy for a specific Organizational Unit (OU).

    policy_schema: The schema name of the policy
                  (e.g. 'chrome.users.BrowserSignin')
    org_unit_id:   The ID of the target OU
                   (e.g. 'orgunits/03ph8a2z36qachz')
    value_json:    JSON string representing the policy value object
    """
    try:
        value = json.loads(value_json)
    except json.JSONDecodeError as e:
        return f"Invalid JSON in value_json: {e}"

    service = build("chromepolicy", "v1", credentials=_creds)
    # TODO: Add chrome_list_policies() discovery tool so the LLM can find
    # valid policy_schema names without requiring the caller to know them.
    body = {
        "requests": [
            {
                "policyTargetKey": {
                    "targetResource": f"orgunits/{org_unit_id.split('/')[-1]}"
                },
                "policyValue": {
                    "policySchema": policy_schema,
                    "value": value,
                },
                "updateMaskObject": {"paths": ["value"]},
            }
        ]
    }
    try:
        result = service.customers().policies().orgunits().batchModify(
            customer="customers/my_customer", body=body
        ).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    return f"Chrome policy {policy_schema} updated for OU {org_unit_id}: {json.dumps(result, indent=2)}"

# ---------------------------------------------------------------------------
# === 8. ACCESS CONTEXT MANAGER ===
# ---------------------------------------------------------------------------

@mcp.tool()
@with_auth_and_audit
def accesscontext_list_policies(_creds=None) -> str:
    """List Access Context Manager access policies."""
    service = build("accesscontextmanager", "v1", credentials=_creds)
    try:
        results = service.accessPolicies().list().execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    policies = results.get("accessPolicies", [])
    if not policies:
        return "No Access Policies found."
    return json.dumps(policies, indent=2)

@mcp.tool()
@with_auth_and_audit
def accesscontext_update_access_level(
    policy_id: str,
    access_level_name: str,
    title: str,
    conditions_json: str,
    _creds=None,
) -> str:
    """Create or update a Context-Aware Access (CAA) access level.

    policy_id:         The ID of the parent Access Policy
                       (e.g. 'accessPolicies/123456789')
    access_level_name: Resource name for update, empty string to create new.
    title:             Short descriptive title.
    conditions_json:   JSON string representing the list of conditions.
    """
    try:
        conditions = json.loads(conditions_json)
    except json.JSONDecodeError as e:
        return f"Invalid JSON in conditions_json: {e}"

    service = build("accesscontextmanager", "v1", credentials=_creds)
    body = {
        "title": title,
        "basic": {"combiningFunction": "AND", "conditions": conditions},
    }
    try:
        if access_level_name:
            result = service.accessPolicies().accessLevels().patch(
                name=access_level_name, body=body, updateMask="title,basic"
            ).execute()
            return f"Access level updated: {json.dumps(result, indent=2)}"
        else:
            result = service.accessPolicies().accessLevels().create(
                parent=f"accessPolicies/{policy_id.split('/')[-1]}",
                body=body,
            ).execute()
            return f"Access level created: {json.dumps(result, indent=2)}"
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"

# ---------------------------------------------------------------------------
# === 9. CLOUD IDENTITY POLICIES ===
# ---------------------------------------------------------------------------

@mcp.tool()
@with_auth_and_audit
def identity_list_policies(filter: str = "", _creds=None) -> str:
    """List Cloud Identity policies (including Workspace DLP rules)."""
    service = build("cloudidentity", "v1", credentials=_creds)
    try:
        results = service.policies().list(filter=filter).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    return json.dumps(results, indent=2)

@mcp.tool()
@with_auth_and_audit
def identity_create_policy(
    setting_type: str,
    value_json: str,
    org_unit_id: str = None,
    group_id: str = None,
    _creds=None,
) -> str:
    """Create a Cloud Identity policy (DLP rule etc.) under customers/my_customer."""
    try:
        value = json.loads(value_json)
    except json.JSONDecodeError as e:
        return f"Invalid JSON in value_json: {e}"

    service = build("cloudidentity", "v1", credentials=_creds)

    query_clauses = []
    if org_unit_id:
        query_clauses.append(
            f"entity.org_units.exists(org_unit, org_unit.org_unit_id == orgUnitId('{org_unit_id}'))"
        )
    if group_id:
        query_clauses.append(
            f"entity.groups.exists(group, group.group_id == groupId('{group_id}'))"
        )
    cel_query = " && ".join(query_clauses) if query_clauses else "true"

    body = {
        "customer": "customers/my_customer",
        "policyQuery": {"query": cel_query},
        "setting": {"type": setting_type, "value": value},
    }
    if org_unit_id:
        body["policyQuery"]["orgUnit"] = f"orgunits/{org_unit_id}"
    if group_id:
        body["policyQuery"]["group"] = f"groups/{group_id}"

    try:
        result = service.policies().create(body=body).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    return f"Policy created: {json.dumps(result, indent=2)}"

@mcp.tool()
@with_auth_and_audit
def identity_patch_policy(
    policy_name: str,
    value_json: str,
    update_mask: str = "setting.value",
    _creds=None,
) -> str:
    """Patch/update an existing Cloud Identity policy."""
    try:
        value = json.loads(value_json)
    except json.JSONDecodeError as e:
        return f"Invalid JSON in value_json: {e}"

    service = build("cloudidentity", "v1", credentials=_creds)
    body = {"setting": {"value": value}}
    try:
        result = service.policies().patch(
            name=policy_name, body=body, updateMask=update_mask
        ).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    return f"Policy updated: {json.dumps(result, indent=2)}"

@mcp.tool()
@with_auth_and_audit
def identity_delete_policy(policy_name: str, _creds=None) -> str:
    """Delete an existing Cloud Identity policy."""
    service = build("cloudidentity", "v1", credentials=_creds)
    try:
        service.policies().delete(name=policy_name).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    return f"Policy deleted: {policy_name}"

# ---------------------------------------------------------------------------
# ENTRYPOINT
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    if IS_CLOUD_RUN:
        # Cloud Run injects PORT as an environment variable.
        # SSE transport makes the server accessible over HTTP.
        port = int(os.environ.get("PORT", 8080))
        mcp.run(transport="sse", host="0.0.0.0", port=port)
    else:
        # Local development: stdio transport, compatible with Claude Desktop
        # and other MCP clients that launch the server as a subprocess.
        mcp.run()
