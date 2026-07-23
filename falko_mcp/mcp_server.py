import os
import sys
import json
from mcp.server.fastmcp import FastMCP
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

# ---------------------------------------------------------------------------
# OAuth scopes
# ---------------------------------------------------------------------------
# IMPORTANT: 'cloud-platform' has been replaced with the narrower
# 'accesscontextmanager' scope. 'cloud-platform' granted full read/write
# access to ALL GCP projects, which is far broader than needed.
# See cloud_run/auth.py for the canonical SCOPES list used in Cloud Run mode.
SCOPES = [
    "https://www.googleapis.com/auth/admin.directory.user",
    "https://www.googleapis.com/auth/admin.directory.group",
    "https://www.googleapis.com/auth/apps.groups.settings",
    "https://www.googleapis.com/auth/apps.licensing",
    "https://www.googleapis.com/auth/ediscovery",
    "https://www.googleapis.com/auth/admin.directory.customer",
    "https://www.googleapis.com/auth/admin.directory.orgunit",
    "https://www.googleapis.com/auth/admin.directory.domain",
    "https://www.googleapis.com/auth/accesscontextmanager",   # replaces cloud-platform
    "https://www.googleapis.com/auth/chrome.management.policy",
    "https://www.googleapis.com/auth/cloud-identity.policies",
]

mcp = FastMCP("falko-admin-mcp")

# ---------------------------------------------------------------------------
# Local credentials (stdio / development mode only)
# ---------------------------------------------------------------------------
# In Cloud Run (SSE mode) credentials are fetched per-caller from Secret
# Manager via cloud_run/auth.py. This function is only used when running
# locally with stdio transport.
#
# Module-level cache avoids re-reading token.json on every tool call.
_local_credentials_cache: Credentials | None = None


def get_credentials() -> Credentials:
    """Return cached local OAuth credentials, refreshing if expired.

    This is the local-development credential path. In Cloud Run the
    @gws_tool decorator in cloud_run/auth.py injects per-caller credentials
    via the _creds kwarg instead.
    """
    global _local_credentials_cache

    if _local_credentials_cache and _local_credentials_cache.valid:
        return _local_credentials_cache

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
                    "GOOGLE_APPLICATION_CREDENTIALS env var not set and no "
                    "client_secret_*.json found."
                )

            flow = InstalledAppFlow.from_client_secrets_file(client_secrets_path, SCOPES)
            creds = flow.run_local_server(port=0)

        with open(token_path, "w") as token:
            token.write(creds.to_json())

    _local_credentials_cache = creds
    return creds


# ---------------------------------------------------------------------------
# Helper: resolve credentials for a tool call
# ---------------------------------------------------------------------------
# Tools accept an optional _creds kwarg. In Cloud Run mode this is injected
# by the @gws_tool decorator with per-caller credentials from Secret Manager.
# In local mode _creds is None and we fall back to get_credentials().
def _resolve_creds(injected_creds: Credentials | None) -> Credentials:
    return injected_creds if injected_creds is not None else get_credentials()


# === 1. USERS (Directory API) ===

@mcp.tool()
def admin_list_users(max_results: int = 100, _creds=None) -> str:
    """List users in the Google Workspace domain using the Directory API."""
    # TODO(pagination): For domains with >500 users, loop with nextPageToken.
    # See admin_list_groups for the same pattern.
    creds = _resolve_creds(_creds)
    service = build("admin", "directory_v1", credentials=creds)
    try:
        results = service.users().list(
            customer="my_customer", maxResults=max_results, orderBy="email"
        ).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    users = results.get("users", [])
    if not users:
        return "No users found."
    return "\n".join([f"{u['primaryEmail']} ({u['name']['fullName']})" for u in users])


@mcp.tool()
def admin_create_user(
    primary_email: str, given_name: str, family_name: str, password: str,
    _creds=None
) -> str:
    """Create a new user account in Google Workspace."""
    import hashlib

    if len(password) < 8:
        return "Error: password must be at least 8 characters."

    # Hash the password with SHA-1 before sending to the API.
    # Sending plaintext passwords over the wire is unnecessary — the API
    # accepts pre-hashed values when hashFunction is set.
    creds = _resolve_creds(_creds)
    service = build("admin", "directory_v1", credentials=creds)
    body = {
        "primaryEmail": primary_email,
        "name": {
            "givenName": given_name,
            "familyName": family_name,
        },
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
def admin_update_user(
    user_email: str, suspended: bool = None, org_unit_path: str = None,
    _creds=None
) -> str:
    """Update user account settings (suspend/resume, move to organizational unit)."""
    # TODO: Extend with further fields: name, recoveryEmail, recoveryPhone,
    # changePasswordAtNextLogin, phones, externalIds.
    creds = _resolve_creds(_creds)
    service = build("admin", "directory_v1", credentials=creds)
    body = {}
    if suspended is not None:
        body["suspended"] = suspended
    if org_unit_path is not None:
        body["orgUnitPath"] = org_unit_path
    if not body:
        return "No update values specified."
    try:
        service.users().patch(userKey=user_email, body=body).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    return f"User {user_email} updated: {json.dumps(body)}"


# === 2. GROUPS (Directory API & Groups Settings API) ===

@mcp.tool()
def admin_list_groups(max_results: int = 100, _creds=None) -> str:
    """List groups in the Google Workspace domain using the Directory API."""
    # TODO(pagination): Loop with nextPageToken for domains with many groups.
    creds = _resolve_creds(_creds)
    service = build("admin", "directory_v1", credentials=creds)
    try:
        results = service.groups().list(
            customer="my_customer", maxResults=max_results
        ).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    groups = results.get("groups", [])
    if not groups:
        return "No groups found."
    return "\n".join([f"{g['email']} ({g['name']}) - ID: {g['id']}" for g in groups])


@mcp.tool()
def admin_create_group(
    group_email: str, group_name: str, description: str = "", _creds=None
) -> str:
    """Create a new Google Workspace group."""
    creds = _resolve_creds(_creds)
    service = build("admin", "directory_v1", credentials=creds)
    body = {"email": group_email, "name": group_name, "description": description}
    try:
        group = service.groups().insert(body=body).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    return f"Group created: {group['email']} (ID: {group['id']})"


@mcp.tool()
def admin_add_group_member(
    group_email: str, member_email: str, role: str = "MEMBER", _creds=None
) -> str:
    """Add a new member to a Google Workspace group."""
    VALID_ROLES = {"MEMBER", "MANAGER", "OWNER"}
    if role not in VALID_ROLES:
        return f"Invalid role '{role}'. Must be one of: {', '.join(VALID_ROLES)}"
    creds = _resolve_creds(_creds)
    service = build("admin", "directory_v1", credentials=creds)
    body = {"email": member_email, "role": role}
    try:
        service.members().insert(groupKey=group_email, body=body).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    return f"Added {member_email} as {role} to group {group_email}"


@mcp.tool()
def admin_get_group_settings(group_email: str, _creds=None) -> str:
    """Get the settings of a Google Workspace group using Groups Settings API."""
    creds = _resolve_creds(_creds)
    service = build("groupssettings", "v1", credentials=creds)
    try:
        results = service.groups().get(groupUniqueId=group_email).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    return json.dumps(results, indent=2)


@mcp.tool()
def admin_update_group_settings(
    group_email: str, settings_json: str, _creds=None
) -> str:
    """Update settings of a Google Workspace group using Groups Settings API."""
    try:
        body = json.loads(settings_json)
    except json.JSONDecodeError as e:
        return f"Invalid JSON in settings_json: {e}"
    creds = _resolve_creds(_creds)
    service = build("groupssettings", "v1", credentials=creds)
    try:
        results = service.groups().patch(groupUniqueId=group_email, body=body).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    return f"Group {group_email} settings updated: {json.dumps(results, indent=2)}"


# === 3. LICENSES (License Manager API) ===

@mcp.tool()
def licensing_list_user_licenses(user_email: str, _creds=None) -> str:
    """List the license assignments for a specific user using Enterprise License Manager API."""
    # TODO: Add admin_list_skus() tool so the LLM can discover valid
    # productId/skuId values without requiring the caller to know them.
    creds = _resolve_creds(_creds)
    service = build("licensing", "v1", credentials=creds)
    try:
        results = service.licenseAssignments().listForUser(userId=user_email).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    assignments = results.get("items", [])
    if not assignments:
        return f"No license assignments found for user {user_email}."
    return json.dumps(assignments, indent=2)


@mcp.tool()
def licensing_assign_license(
    user_email: str, product_id: str, sku_id: str, _creds=None
) -> str:
    """Assign a license to a user in Google Workspace."""
    creds = _resolve_creds(_creds)
    service = build("licensing", "v1", credentials=creds)
    body = {"userId": user_email}
    try:
        assignment = service.licenseAssignments().insert(
            productId=product_id, skuId=sku_id, body=body
        ).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    return f"License assigned: {json.dumps(assignment, indent=2)}"


@mcp.tool()
def licensing_remove_license(
    user_email: str, product_id: str, sku_id: str, _creds=None
) -> str:
    """Remove a license assignment from a user."""
    creds = _resolve_creds(_creds)
    service = build("licensing", "v1", credentials=creds)
    try:
        service.licenseAssignments().delete(
            productId=product_id, skuId=sku_id, userId=user_email
        ).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    return f"License {sku_id} removed from {user_email}."


# === 4. VAULT (Vault API) ===

@mcp.tool()
def vault_list_matters(_creds=None) -> str:
    """List the matters in Google Vault using Google Cloud Vault API."""
    creds = _resolve_creds(_creds)
    service = build("vault", "v1", credentials=creds)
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
def vault_create_matter(name: str, description: str = "", _creds=None) -> str:
    """Create a new eDiscovery matter in Google Vault."""
    creds = _resolve_creds(_creds)
    service = build("vault", "v1", credentials=creds)
    body = {"name": name, "description": description}
    try:
        matter = service.matters().create(body=body).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    return f"Vault matter created: {matter['name']} (ID: {matter['matterId']})"


# === 5. ORGANIZATIONAL UNITS (Directory API) ===

@mcp.tool()
def admin_list_orgunits(type: str = "all", _creds=None) -> str:
    """List organizational units (OUs) in the Workspace domain."""
    creds = _resolve_creds(_creds)
    service = build("admin", "directory_v1", credentials=creds)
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
def admin_create_orgunit(
    name: str, parent_org_unit_path: str = "/", _creds=None
) -> str:
    """Create a new organizational unit (OU) under a parent OU."""
    creds = _resolve_creds(_creds)
    service = build("admin", "directory_v1", credentials=creds)
    body = {"name": name, "parentOrgUnitPath": parent_org_unit_path}
    try:
        ou = service.orgunits().insert(customerId="my_customer", body=body).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    return f"Org unit created: {ou['orgUnitPath']} (ID: {ou['orgUnitId']})"


# === 6. DEVICE MANAGEMENT (Cloud Identity Devices API) ===

@mcp.tool()
def identity_list_devices(customer: str = "my_customer", _creds=None) -> str:
    """List devices in Cloud Identity API."""
    # TODO(pagination): Add nextPageToken loop for large device fleets.
    creds = _resolve_creds(_creds)
    service = build("cloudidentity", "v1", credentials=creds)
    parent = f"customers/{customer}" if not customer.startswith("customers/") else customer
    try:
        results = service.devices().list(parent=parent).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    devices = results.get("devices", [])
    if not devices:
        return "No devices found."
    return json.dumps(devices, indent=2)


@mcp.tool()
def identity_update_device_status(
    device_name: str, action: str, device_user_name: str = "", _creds=None
) -> str:
    """Execute device action (approve, block, wipe) in Cloud Identity.

    device_name: Full resource name of the device,
                 e.g. 'customers/my_customer/devices/12345'
    action: 'approve', 'block', or 'wipe'
    device_user_name: Full resource name of the device user, required for
                      'approve' and 'block' actions,
                      e.g. 'customers/my_customer/devices/12345/deviceUsers/67890'
                      Use identity_list_devices() to find device names, then list
                      deviceUsers separately to get the device_user_name.
    """
    # FIXED: Previously 'approve' and 'block' used the hardcoded string
    # 'my_user' in the resource path, which is not a valid device user ID
    # and always returned 404. The caller must now supply device_user_name
    # explicitly for those actions.
    creds = _resolve_creds(_creds)
    service = build("cloudidentity", "v1", credentials=creds)
    device_user_service = service.devices().deviceUsers()

    try:
        if action == "approve":
            if not device_user_name:
                return "Error: 'approve' requires device_user_name parameter."
            result = device_user_service.approve(name=device_user_name, body={}).execute()
        elif action == "block":
            if not device_user_name:
                return "Error: 'block' requires device_user_name parameter."
            result = device_user_service.block(name=device_user_name, body={}).execute()
        elif action == "wipe":
            result = service.devices().wipe(name=device_name, body={}).execute()
        else:
            return f"Unknown device action: {action}. Valid actions: approve, block, wipe"
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"

    return f"Device action '{action}' executed: {json.dumps(result, indent=2)}"


# === 7. CHROME POLICIES (Chrome Policy API) ===

@mcp.tool()
def chrome_update_policy(
    policy_schema: str, org_unit_id: str, value_json: str, _creds=None
) -> str:
    """Update a Chrome policy for a specific Organizational Unit (OU).

    policy_schema: The schema name of the policy (e.g., 'chrome.users.BrowserSignin')
    org_unit_id: The ID of the target OU (e.g., 'orgunits/03ph8a2z36qachz')
    value_json: JSON string representing the policy value object
    """
    # TODO: Add chrome_list_policies() tool so the LLM can discover valid
    # policy_schema names without requiring the caller to know them upfront.
    try:
        value = json.loads(value_json)
    except json.JSONDecodeError as e:
        return f"Invalid JSON in value_json: {e}"
    creds = _resolve_creds(_creds)
    service = build("chromepolicy", "v1", credentials=creds)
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


# === 8. ACCESS CONTEXT MANAGER ===

@mcp.tool()
def accesscontext_list_policies(_creds=None) -> str:
    """List Access Context Manager access policies."""
    creds = _resolve_creds(_creds)
    service = build("accesscontextmanager", "v1", credentials=creds)
    try:
        results = service.accessPolicies().list().execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    policies = results.get("accessPolicies", [])
    if not policies:
        return "No Access Policies found."
    return json.dumps(policies, indent=2)


@mcp.tool()
def accesscontext_update_access_level(
    policy_id: str, access_level_name: str, title: str, conditions_json: str,
    _creds=None
) -> str:
    """Create or update a Context-Aware Access (CAA) access level.

    policy_id: The ID of the parent Access Policy (e.g. 'accessPolicies/123456789')
    access_level_name: Resource name of the access level
                       (e.g. 'accessPolicies/123/accessLevels/level_name').
                       Pass empty string to create a new access level.
    title: Short descriptive title
    conditions_json: JSON string representing the list of conditions
    """
    try:
        conditions = json.loads(conditions_json)
    except json.JSONDecodeError as e:
        return f"Invalid JSON in conditions_json: {e}"
    creds = _resolve_creds(_creds)
    service = build("accesscontextmanager", "v1", credentials=creds)
    body = {
        "title": title,
        "basic": {
            "combiningFunction": "AND",
            "conditions": conditions,
        },
    }
    try:
        if access_level_name:
            result = service.accessPolicies().accessLevels().patch(
                name=access_level_name, body=body, updateMask="title,basic"
            ).execute()
            return f"Access level updated: {json.dumps(result, indent=2)}"
        else:
            result = service.accessPolicies().accessLevels().create(
                parent=f"accessPolicies/{policy_id.split('/')[-1]}", body=body
            ).execute()
            return f"Access level created: {json.dumps(result, indent=2)}"
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"


# === 9. CLOUD IDENTITY POLICIES ===

@mcp.tool()
def identity_list_policies(filter: str = "", _creds=None) -> str:
    """List Cloud Identity policies (including Workspace DLP rules)."""
    creds = _resolve_creds(_creds)
    service = build("cloudidentity", "v1", credentials=creds)
    try:
        results = service.policies().list(filter=filter).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    return json.dumps(results, indent=2)


@mcp.tool()
def identity_create_policy(
    setting_type: str, value_json: str,
    org_unit_id: str = None, group_id: str = None,
    _creds=None
) -> str:
    """Create a Cloud Identity policy (DLP rule etc.) under customers/my_customer."""
    try:
        value = json.loads(value_json)
    except json.JSONDecodeError as e:
        return f"Invalid JSON in value_json: {e}"
    creds = _resolve_creds(_creds)
    service = build("cloudidentity", "v1", credentials=creds)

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
def identity_patch_policy(
    policy_name: str, value_json: str,
    update_mask: str = "setting.value",
    _creds=None
) -> str:
    """Patch/update an existing Cloud Identity policy."""
    try:
        value = json.loads(value_json)
    except json.JSONDecodeError as e:
        return f"Invalid JSON in value_json: {e}"
    creds = _resolve_creds(_creds)
    service = build("cloudidentity", "v1", credentials=creds)
    body = {"setting": {"value": value}}
    try:
        result = service.policies().patch(
            name=policy_name, body=body, updateMask=update_mask
        ).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    return f"Policy updated: {json.dumps(result, indent=2)}"


@mcp.tool()
def identity_delete_policy(policy_name: str, _creds=None) -> str:
    """Delete an existing Cloud Identity policy."""
    creds = _resolve_creds(_creds)
    service = build("cloudidentity", "v1", credentials=creds)
    try:
        service.policies().delete(name=policy_name).execute()
    except HttpError as e:
        return f"API error {e.status_code}: {e.reason}"
    return f"Policy deleted: {policy_name}"


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
# Transport selection:
#   - Local development (stdio): python mcp_server.py
#   - Cloud Run (SSE):           PORT env var is set by Cloud Run automatically
#
# In SSE mode each inbound request must carry:
#   Authorization: Bearer <Google Identity Token>
# The token is verified and the caller's GWS credentials are injected via
# the @gws_tool decorator in cloud_run/auth.py (to be wired in once
# FastMCP middleware support is confirmed for the deployed version).
if __name__ == "__main__":
    port = os.environ.get("PORT")
    if port:
        # Cloud Run mode: serve over SSE
        mcp.run(transport="sse", host="0.0.0.0", port=int(port))
    else:
        # Local development: stdio transport
        mcp.run()
