import os
import re
import sys
import json
import hashlib
import tempfile
import threading
from typing import Any
from mcp.server.fastmcp import FastMCP
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

# OAuth scopes — narrowed to least-privilege per API
SCOPES = [
    "https://www.googleapis.com/auth/admin.directory.user",
    "https://www.googleapis.com/auth/admin.directory.group",
    "https://www.googleapis.com/auth/apps.groups.settings",
    "https://www.googleapis.com/auth/apps.licensing",
    "https://www.googleapis.com/auth/ediscovery",
    "https://www.googleapis.com/auth/admin.directory.customer",
    "https://www.googleapis.com/auth/admin.directory.orgunit",
    "https://www.googleapis.com/auth/admin.directory.domain",
    "https://www.googleapis.com/auth/accesscontextmanager",
    "https://www.googleapis.com/auth/chrome.management.policy",
    "https://www.googleapis.com/auth/cloud-identity.policies",
]

mcp = FastMCP("falko-admin-mcp")

# ---------------------------------------------------------------------------
# Credentials — thread-safe cache + atomic token write
# ---------------------------------------------------------------------------
_credentials_lock = threading.Lock()
_credentials_cache: Credentials | None = None


def get_credentials() -> Credentials:
    """Return valid OAuth2 credentials, refreshing or re-authorising as needed.

    Thread-safe: concurrent tool calls share one lock so only one thread
    ever refreshes the token at a time.
    Token file is written atomically (tempfile + os.replace) to prevent
    corruption if the process is interrupted mid-write.
    """
    global _credentials_cache
    with _credentials_lock:
        if _credentials_cache and _credentials_cache.valid:
            return _credentials_cache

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
                        "GOOGLE_APPLICATION_CREDENTIALS env var not set and no client_secret file found."
                    )

                flow = InstalledAppFlow.from_client_secrets_file(client_secrets_path, SCOPES)
                creds = flow.run_local_server(port=0)

            # Atomic write: write to tmp then rename — readers always see a
            # complete token, never a partially-written one.
            with tempfile.NamedTemporaryFile(
                mode="w", dir=script_dir, suffix=".tmp", delete=False
            ) as tmp:
                tmp.write(creds.to_json())
                tmp_path = tmp.name
            os.replace(tmp_path, token_path)

        _credentials_cache = creds
        return creds


# ---------------------------------------------------------------------------
# Service cache — avoid rebuilding the Discovery client on every tool call
# ---------------------------------------------------------------------------
_service_cache: dict[str, Any] = {}


def get_service(api: str, version: str) -> Any:
    """Return a cached Google API client, building it on first use.

    The cache key is '<api>_<version>'. Credentials are fetched fresh on
    every call so a token refresh is reflected immediately.
    """
    key = f"{api}_{version}"
    creds = get_credentials()
    if key not in _service_cache:
        _service_cache[key] = build(api, version, credentials=creds)
    return _service_cache[key]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _parse_json(raw: str, field_name: str) -> tuple[dict | list | None, str | None]:
    """Parse a JSON string; return (parsed, None) or (None, error_message)."""
    try:
        return json.loads(raw), None
    except json.JSONDecodeError as e:
        return None, f"Invalid JSON in {field_name}: {e}"


# Allowlist for ID values interpolated into CEL queries — prevents injection.
_ID_PATTERN = re.compile(r"^[\w:/@.-]+$")


def _validate_id(value: str, field_name: str) -> str | None:
    """Return an error string if value contains characters unsafe for CEL interpolation."""
    if not _ID_PATTERN.match(value):
        return f"Invalid {field_name} format (unsafe characters): {value!r}"
    return None


# Known Google Workspace license products (License Manager API has no products.list endpoint).
# Source: https://developers.google.com/admin-sdk/licensing/v1/how-tos/products
KNOWN_GWS_PRODUCTS: dict[str, dict] = {
    "Google-Apps": {
        "name": "Google Workspace",
        "skus": {
            "1010020020": "Business Starter",
            "1010020025": "Business Standard",
            "1010020026": "Business Plus",
            "1010060001": "Enterprise Essentials",
            "1010060003": "Enterprise Standard",
            "1010060004": "Enterprise Plus",
            "1010020028": "Essentials Starter",
        },
    },
    "Google-Drive-storage": {
        "name": "Google Drive Storage",
        "skus": {
            "Google-Drive-storage-20gb": "20 GB",
            "Google-Drive-storage-50gb": "50 GB",
            "Google-Drive-storage-200gb": "200 GB",
            "Google-Drive-storage-400gb": "400 GB",
            "Google-Drive-storage-1tb": "1 TB",
            "Google-Drive-storage-2tb": "2 TB",
            "Google-Drive-storage-4tb": "4 TB",
            "Google-Drive-storage-8tb": "8 TB",
            "Google-Drive-storage-16tb": "16 TB",
        },
    },
    "Google-Vault": {
        "name": "Google Vault",
        "skus": {"Google-Vault": "Vault", "Google-Vault-Former-Employee": "Vault Former Employee"},
    },
    "Google-Chrome-Device-Management": {
        "name": "Chrome Device Management",
        "skus": {"Google-Chrome-Device-Management": "Chrome Device Management"},
    },
}


# === 1. USERS (Directory API) ===

@mcp.tool()
def admin_list_users(max_results: int = 0) -> str:
    """List users in the Google Workspace domain.

    max_results: Maximum number of users to return (0 = all users, paginated automatically).
    """
    service = get_service("admin", "directory_v1")
    try:
        all_users = []
        page_token = None
        while True:
            kwargs = dict(customer="my_customer", orderBy="email", pageToken=page_token)
            if max_results > 0:
                kwargs["maxResults"] = min(max_results - len(all_users), 500)
            else:
                kwargs["maxResults"] = 500
            results = service.users().list(**kwargs).execute()
            all_users.extend(results.get("users", []))
            page_token = results.get("nextPageToken")
            if not page_token or (max_results > 0 and len(all_users) >= max_results):
                break
        if not all_users:
            return "No users found."
        return "\n".join([f"{u['primaryEmail']} ({u['name']['fullName']})" for u in all_users])
    except HttpError as e:
        return f"API error {e.resp.status}: {e._get_reason()}"


@mcp.tool()
def admin_create_user(primary_email: str, given_name: str, family_name: str, password: str) -> str:
    """Create a new user account in Google Workspace.

    Security note: the password is transmitted as plaintext over TLS (HTTPS).
    SHA-1 hashing is intentionally avoided because it provides no meaningful
    security benefit here — the hash of a short/common password is trivially
    rainbow-table-reversible.  TLS protects the value in transit, and
    changePasswordAtNextLogin: True minimises exposure.
    """
    if len(password) < 8:
        return "Password must be at least 8 characters (Google requirement)."
    service = get_service("admin", "directory_v1")
    body = {
        "primaryEmail": primary_email,
        "name": {"givenName": given_name, "familyName": family_name},
        "password": password,
        "changePasswordAtNextLogin": True,
    }
    try:
        user = service.users().insert(body=body).execute()
        return f"User created: {user['primaryEmail']} (ID: {user['id']})"
    except HttpError as e:
        return f"API error {e.resp.status}: {e._get_reason()}"


@mcp.tool()
def admin_update_user(
    user_email: str,
    suspended: bool = None,
    org_unit_path: str = None,
    given_name: str = None,
    family_name: str = None,
    recovery_email: str = None,
    change_password_at_next_login: bool = None,
) -> str:
    """Update user account settings.

    Supported fields: suspended, org_unit_path, given_name, family_name,
    recovery_email, change_password_at_next_login.

    When updating only givenName or only familyName the current value of the
    other sub-field is fetched first so the patch does not accidentally clear it.
    """
    service = get_service("admin", "directory_v1")
    body: dict = {}
    if suspended is not None:
        body["suspended"] = suspended
    if org_unit_path is not None:
        body["orgUnitPath"] = org_unit_path
    if given_name is not None or family_name is not None:
        # Fetch current name to avoid clearing the untouched sub-field.
        try:
            current = service.users().get(userKey=user_email, fields="name").execute()
            body["name"] = dict(current.get("name", {}))
        except HttpError as e:
            return f"API error {e.resp.status}: {e._get_reason()}"
        if given_name is not None:
            body["name"]["givenName"] = given_name
        if family_name is not None:
            body["name"]["familyName"] = family_name
    if recovery_email is not None:
        body["recoveryEmail"] = recovery_email
    if change_password_at_next_login is not None:
        body["changePasswordAtNextLogin"] = change_password_at_next_login
    if not body:
        return "No update values specified."
    try:
        service.users().patch(userKey=user_email, body=body).execute()
        return f"User {user_email} updated: {json.dumps(body)}"
    except HttpError as e:
        return f"API error {e.resp.status}: {e._get_reason()}"


# === 2. GROUPS (Directory API & Groups Settings API) ===

@mcp.tool()
def admin_list_groups(max_results: int = 0) -> str:
    """List groups in the Google Workspace domain.

    max_results: Maximum number of groups to return (0 = all, paginated automatically).
    """
    service = get_service("admin", "directory_v1")
    try:
        all_groups = []
        page_token = None
        while True:
            per_page = 200
            if max_results > 0:
                per_page = min(max_results - len(all_groups), 200)
            kwargs = dict(customer="my_customer", maxResults=per_page, pageToken=page_token)
            results = service.groups().list(**kwargs).execute()
            all_groups.extend(results.get("groups", []))
            page_token = results.get("nextPageToken")
            if not page_token or (max_results > 0 and len(all_groups) >= max_results):
                break
        if not all_groups:
            return "No groups found."
        return "\n".join([f"{g['email']} ({g['name']}) - ID: {g['id']}" for g in all_groups])
    except HttpError as e:
        return f"API error {e.resp.status}: {e._get_reason()}"


@mcp.tool()
def admin_create_group(group_email: str, group_name: str, description: str = "") -> str:
    """Create a new Google Workspace group."""
    service = get_service("admin", "directory_v1")
    body = {"email": group_email, "name": group_name, "description": description}
    try:
        group = service.groups().insert(body=body).execute()
        return f"Group created: {group['email']} (ID: {group['id']})"
    except HttpError as e:
        return f"API error {e.resp.status}: {e._get_reason()}"


VALID_GROUP_ROLES = {"MEMBER", "MANAGER", "OWNER"}


@mcp.tool()
def admin_add_group_member(group_email: str, member_email: str, role: str = "MEMBER") -> str:
    """Add a new member to a Google Workspace group.

    role: MEMBER (default), MANAGER, or OWNER.
    """
    if role not in VALID_GROUP_ROLES:
        return f"Invalid role '{role}'. Must be one of: {', '.join(sorted(VALID_GROUP_ROLES))}"
    service = get_service("admin", "directory_v1")
    body = {"email": member_email, "role": role}
    try:
        service.members().insert(groupKey=group_email, body=body).execute()
        return f"Added {member_email} as {role} to group {group_email}"
    except HttpError as e:
        return f"API error {e.resp.status}: {e._get_reason()}"


@mcp.tool()
def admin_get_group_settings(group_email: str) -> str:
    """Get the settings of a Google Workspace group using Groups Settings API."""
    service = get_service("groupssettings", "v1")
    try:
        results = service.groups().get(groupUniqueId=group_email).execute()
        return json.dumps(results, indent=2)
    except HttpError as e:
        return f"API error {e.resp.status}: {e._get_reason()}"


@mcp.tool()
def admin_update_group_settings(group_email: str, settings_json: str) -> str:
    """Update settings of a Google Workspace group using Groups Settings API.

    settings_json: JSON string of group settings fields to update.
    """
    body, err = _parse_json(settings_json, "settings_json")
    if err:
        return err
    service = get_service("groupssettings", "v1")
    try:
        results = service.groups().patch(groupUniqueId=group_email, body=body).execute()
        return f"Group {group_email} settings updated: {json.dumps(results, indent=2)}"
    except HttpError as e:
        return f"API error {e.resp.status}: {e._get_reason()}"


# === 3. LICENSES (License Manager API) ===

@mcp.tool()
def admin_list_skus() -> str:
    """List available Google Workspace license products and SKUs.

    Returns a static catalogue of known GWS products and SKU IDs.
    The Enterprise License Manager API does not expose a products.list endpoint;
    the authoritative list is maintained at:
    https://developers.google.com/admin-sdk/licensing/v1/how-tos/products

    Use the returned productId and skuId values with licensing_assign_license
    and licensing_remove_license.
    """
    return json.dumps(KNOWN_GWS_PRODUCTS, indent=2)


@mcp.tool()
def licensing_list_user_licenses(user_email: str) -> str:
    """List the license assignments for a specific user using Enterprise License Manager API."""
    service = get_service("licensing", "v1")
    try:
        results = service.licenseAssignments().listForUser(userId=user_email).execute()
        assignments = results.get("items", [])
        if not assignments:
            return f"No license assignments found for user {user_email}."
        return json.dumps(assignments, indent=2)
    except HttpError as e:
        return f"API error {e.resp.status}: {e._get_reason()}"


@mcp.tool()
def licensing_assign_license(user_email: str, product_id: str, sku_id: str) -> str:
    """Assign a license to a user in Google Workspace.

    Use admin_list_skus() to discover valid product_id and sku_id values.
    """
    service = get_service("licensing", "v1")
    body = {"userId": user_email}
    try:
        assignment = service.licenseAssignments().insert(
            productId=product_id, skuId=sku_id, body=body
        ).execute()
        return f"License assigned: {json.dumps(assignment, indent=2)}"
    except HttpError as e:
        return f"API error {e.resp.status}: {e._get_reason()}"


@mcp.tool()
def licensing_remove_license(user_email: str, product_id: str, sku_id: str) -> str:
    """Remove a license assignment from a user."""
    service = get_service("licensing", "v1")
    try:
        service.licenseAssignments().delete(
            productId=product_id, skuId=sku_id, userId=user_email
        ).execute()
        return f"License {sku_id} removed from {user_email}."
    except HttpError as e:
        return f"API error {e.resp.status}: {e._get_reason()}"


# === 4. VAULT (Vault API) ===

@mcp.tool()
def vault_list_matters() -> str:
    """List the matters in Google Vault using Google Cloud Vault API."""
    service = get_service("vault", "v1")
    try:
        results = service.matters().list().execute()
        matters = results.get("matters", [])
        if not matters:
            return "No matters found in Vault."
        return "\n".join(
            [f"Matter Name: {m['name']} (ID: {m['matterId']}) - State: {m['state']}" for m in matters]
        )
    except HttpError as e:
        return f"API error {e.resp.status}: {e._get_reason()}"


@mcp.tool()
def vault_create_matter(name: str, description: str = "") -> str:
    """Create a new eDiscovery matter in Google Vault."""
    service = get_service("vault", "v1")
    body = {"name": name, "description": description}
    try:
        matter = service.matters().create(body=body).execute()
        return f"Vault matter created: {matter['name']} (ID: {matter['matterId']})"
    except HttpError as e:
        return f"API error {e.resp.status}: {e._get_reason()}"


# === 5. ORGANIZATIONAL UNITS (Directory API) ===

@mcp.tool()
def admin_list_orgunits(type: str = "all") -> str:
    """List organizational units (OUs) in the Workspace domain."""
    service = get_service("admin", "directory_v1")
    try:
        results = service.orgunits().list(customerId="my_customer", type=type).execute()
        units = results.get("organizationUnits", [])
        if not units:
            return "No organizational units found."
        return json.dumps(units, indent=2)
    except HttpError as e:
        return f"API error {e.resp.status}: {e._get_reason()}"


@mcp.tool()
def admin_create_orgunit(name: str, parent_org_unit_path: str = "/") -> str:
    """Create a new organizational unit (OU) under a parent OU."""
    service = get_service("admin", "directory_v1")
    body = {"name": name, "parentOrgUnitPath": parent_org_unit_path}
    try:
        ou = service.orgunits().insert(customerId="my_customer", body=body).execute()
        return f"Org unit created: {ou['orgUnitPath']} (ID: {ou['orgUnitId']})"
    except HttpError as e:
        return f"API error {e.resp.status}: {e._get_reason()}"


# === 6. DEVICE MANAGEMENT (Cloud Identity Devices API) ===

@mcp.tool()
def identity_list_devices(customer: str = "my_customer") -> str:
    """List devices in Cloud Identity API (all pages)."""
    service = get_service("cloudidentity", "v1")
    parent = f"customers/{customer}" if not customer.startswith("customers/") else customer
    try:
        all_devices = []
        page_token = None
        while True:
            kwargs = dict(parent=parent)
            if page_token:
                kwargs["pageToken"] = page_token
            results = service.devices().list(**kwargs).execute()
            all_devices.extend(results.get("devices", []))
            page_token = results.get("nextPageToken")
            if not page_token:
                break
        if not all_devices:
            return "No devices found."
        return json.dumps(all_devices, indent=2)
    except HttpError as e:
        return f"API error {e.resp.status}: {e._get_reason()}"


@mcp.tool()
def identity_update_device_status(device_name: str, action: str, device_user_name: str = "") -> str:
    """Execute device action (approve, block, wipe) in Cloud Identity.

    device_name: Resource name of the device
                 (e.g. 'customers/my_customer/devices/12345')
    action: 'approve', 'block', 'wipe', or 'cancel_wipe'
    device_user_name: Full resource name of the device user, required for approve/block
                      (e.g. 'customers/my_customer/devices/12345/deviceUsers/67890').
                      If omitted, the first device user is resolved automatically.
    """
    service = get_service("cloudidentity", "v1")

    try:
        if action in ("approve", "block"):
            if not device_user_name:
                users_resp = service.devices().deviceUsers().list(parent=device_name).execute()
                device_users = users_resp.get("deviceUsers", [])
                if not device_users:
                    return f"No device users found for device {device_name}."
                device_user_name = device_users[0]["name"]

            device_user_service = service.devices().deviceUsers()
            if action == "approve":
                result = device_user_service.approve(name=device_user_name, body={}).execute()
            else:
                result = device_user_service.block(name=device_user_name, body={}).execute()

        elif action == "wipe":
            result = service.devices().wipe(name=device_name, body={}).execute()
        elif action == "cancel_wipe":
            result = service.devices().cancelWipe(name=device_name, body={}).execute()
        else:
            return f"Unknown device action: '{action}'. Valid actions: approve, block, wipe, cancel_wipe"

        return f"Device action '{action}' executed: {json.dumps(result, indent=2)}"
    except HttpError as e:
        return f"API error {e.resp.status}: {e._get_reason()}"


# === 7. CHROME POLICIES (Chrome Policy API) ===

@mcp.tool()
def chrome_list_policy_schemas(filter: str = "", page_size: int = 100) -> str:
    """List available Chrome Policy schemas (all pages).

    Use the returned 'name' values as policy_schema in chrome_update_policy.
    filter: Optional filter string (e.g. 'chrome.users' to narrow results).
    page_size: Number of schemas per API page (default 100, max 1000).
    """
    service = get_service("chromepolicy", "v1")
    try:
        all_schemas = []
        page_token = None
        while True:
            results = service.customers().policySchemas().list(
                parent="customers/my_customer",
                filter=filter,
                pageSize=page_size,
                pageToken=page_token,
            ).execute()
            all_schemas.extend(results.get("policySchemas", []))
            page_token = results.get("nextPageToken")
            if not page_token:
                break
        if not all_schemas:
            return "No policy schemas found."
        return json.dumps(
            [{"name": s.get("name"), "description": s.get("policyDescription")} for s in all_schemas],
            indent=2,
        )
    except HttpError as e:
        return f"API error {e.resp.status}: {e._get_reason()}"


@mcp.tool()
def chrome_update_policy(policy_schema: str, org_unit_id: str, value_json: str) -> str:
    """Update a Chrome policy for a specific Organizational Unit (OU).

    policy_schema: The schema name of the policy (e.g. 'chrome.users.BrowserSignin').
                   Use chrome_list_policy_schemas() to discover valid names.
    org_unit_id: The ID of the target OU (e.g. 'orgunits/03ph8a2z36qachz').
    value_json: JSON string representing the policy value object.

    The update uses a field-level updateMask derived from the top-level keys
    of value_json so only the specified fields are overwritten.
    """
    value, err = _parse_json(value_json, "value_json")
    if err:
        return err
    if not isinstance(value, dict):
        return "value_json must be a JSON object (dict), not an array or scalar."

    # Derive update mask from the keys provided in value_json.
    update_mask = ",".join(value.keys()) if value else "value"

    service = get_service("chromepolicy", "v1")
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
                "updateMask": update_mask,
            }
        ]
    }
    try:
        result = service.customers().policies().orgunits().batchModify(
            customer="customers/my_customer", body=body
        ).execute()
        return f"Chrome policy {policy_schema} updated for OU {org_unit_id}: {json.dumps(result, indent=2)}"
    except HttpError as e:
        return f"API error {e.resp.status}: {e._get_reason()}"


# === 8. ACCESS CONTEXT MANAGER ===

@mcp.tool()
def accesscontext_list_policies() -> str:
    """List Access Context Manager access policies."""
    service = get_service("accesscontextmanager", "v1")
    try:
        results = service.accessPolicies().list().execute()
        policies = results.get("accessPolicies", [])
        if not policies:
            return "No Access Policies found."
        return json.dumps(policies, indent=2)
    except HttpError as e:
        return f"API error {e.resp.status}: {e._get_reason()}"


@mcp.tool()
def accesscontext_update_access_level(
    policy_id: str, access_level_name: str, title: str, conditions_json: str
) -> str:
    """Create or update a Context-Aware Access (CAA) access level.

    policy_id: The ID of the parent Access Policy (e.g. 'accessPolicies/123456789').
    access_level_name: Resource name of the access level to update, or empty string to create new.
    title: Short descriptive title.
    conditions_json: JSON string representing the list of conditions.
    """
    conditions, err = _parse_json(conditions_json, "conditions_json")
    if err:
        return err
    service = get_service("accesscontextmanager", "v1")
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
                name=access_level_name,
                body=body,
                updateMask="title,basic",
            ).execute()
            return f"Access level updated: {json.dumps(result, indent=2)}"
        else:
            result = service.accessPolicies().accessLevels().create(
                parent=f"accessPolicies/{policy_id.split('/')[-1]}",
                body=body,
            ).execute()
            return f"Access level created: {json.dumps(result, indent=2)}"
    except HttpError as e:
        return f"API error {e.resp.status}: {e._get_reason()}"


# === 9. CLOUD IDENTITY POLICIES ===

@mcp.tool()
def identity_list_policies(filter: str = "") -> str:
    """List Cloud Identity policies (including Workspace DLP rules)."""
    service = get_service("cloudidentity", "v1")
    try:
        results = service.policies().list(filter=filter).execute()
        return json.dumps(results, indent=2)
    except HttpError as e:
        return f"API error {e.resp.status}: {e._get_reason()}"


@mcp.tool()
def identity_create_policy(
    setting_type: str,
    value_json: str,
    org_unit_id: str = None,
    group_id: str = None,
) -> str:
    """Create a Cloud Identity policy (DLP rule etc.) under customers/my_customer.

    org_unit_id / group_id: optional scope.  Values are validated against a
    character allowlist before being used to build the structured API request
    (no string interpolation into CEL queries).
    """
    value, err = _parse_json(value_json, "value_json")
    if err:
        return err

    # Validate IDs — they are used in structured fields but an allowlist
    # prevents unexpected characters from slipping through.
    if org_unit_id:
        if err := _validate_id(org_unit_id, "org_unit_id"):
            return err
    if group_id:
        if err := _validate_id(group_id, "group_id"):
            return err

    service = get_service("cloudidentity", "v1")

    # Use structured policyQuery fields only — no CEL string interpolation.
    body: dict = {
        "customer": "customers/my_customer",
        "policyQuery": {"query": "true"},
        "setting": {"type": setting_type, "value": value},
    }
    if org_unit_id:
        body["policyQuery"]["orgUnit"] = f"orgunits/{org_unit_id}"
    if group_id:
        body["policyQuery"]["group"] = f"groups/{group_id}"

    try:
        result = service.policies().create(body=body).execute()
        return f"Policy created: {json.dumps(result, indent=2)}"
    except HttpError as e:
        return f"API error {e.resp.status}: {e._get_reason()}"


@mcp.tool()
def identity_patch_policy(
    policy_name: str, value_json: str, update_mask: str = "setting.value"
) -> str:
    """Patch/update an existing Cloud Identity policy."""
    value, err = _parse_json(value_json, "value_json")
    if err:
        return err
    service = get_service("cloudidentity", "v1")
    body = {"setting": {"value": value}}
    try:
        result = service.policies().patch(
            name=policy_name, body=body, updateMask=update_mask
        ).execute()
        return f"Policy updated: {json.dumps(result, indent=2)}"
    except HttpError as e:
        return f"API error {e.resp.status}: {e._get_reason()}"


@mcp.tool()
def identity_delete_policy(policy_name: str) -> str:
    """Delete an existing Cloud Identity policy."""
    service = get_service("cloudidentity", "v1")
    try:
        service.policies().delete(name=policy_name).execute()
        return f"Policy deleted: {policy_name}"
    except HttpError as e:
        return f"API error {e.resp.status}: {e._get_reason()}"


if __name__ == "__main__":
    mcp.run()
