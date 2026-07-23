import os
import sys
import json
from mcp.server.fastmcp import FastMCP
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

# Määritetään vaadittavat OAuth-oikeusalueet (scopes) sisältäen kirjoitusoikeudet
SCOPES = [
    "https://www.googleapis.com/auth/admin.directory.user",
    "https://www.googleapis.com/auth/admin.directory.group",
    "https://www.googleapis.com/auth/apps.groups.settings",
    "https://www.googleapis.com/auth/apps.licensing",
    "https://www.googleapis.com/auth/ediscovery",
    "https://www.googleapis.com/auth/admin.directory.customer",
    "https://www.googleapis.com/auth/admin.directory.orgunit",
    "https://www.googleapis.com/auth/admin.directory.domain",
    # Uudet rajapinnat ja oikeudet:
    "https://www.googleapis.com/auth/cloud-platform",                # Access Context Manager API
    "https://www.googleapis.com/auth/chrome.management.policy",      # Chrome Policy API
    "https://www.googleapis.com/auth/cloud-identity.policies"        # Cloud Identity Policies API (DLP jne.)
]

mcp = FastMCP("falko-admin-mcp")

def get_credentials():
    creds = None
    script_dir = os.path.dirname(os.path.abspath(__file__))
    token_path = os.path.join(script_dir, "token.json")
    
    # Ladataan tallennettu tunnus jos se on olemassa
    if os.path.exists(token_path):
        try:
            creds = Credentials.from_authorized_user_file(token_path, SCOPES)
        except Exception:
            creds = None
        
    # Jos oikeuksia ei ole tai ne ovat vanhentuneet, suoritetaan todennus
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
                raise ValueError("GOOGLE_APPLICATION_CREDENTIALS-ympäristömuuttujaa ei ole asetettu, eikä client_secret-tiedostoa löytynyt.")
            
            flow = InstalledAppFlow.from_client_secrets_file(client_secrets_path, SCOPES)
            creds = flow.run_local_server(port=0)
            
        # Tallennetaan tunnus välimuistiin tulevia käynnistyksiä varten
        with open(token_path, "w") as token:
            token.write(creds.to_json())
            
    return creds

# === 1. KÄYTTÄJÄT (Directory API) ===

@mcp.tool()
def admin_list_users(max_results: int = 100) -> str:
    """List users in the Google Workspace domain using the Directory API."""
    creds = get_credentials()
    service = build("admin", "directory_v1", credentials=creds)
    results = service.users().list(customer="my_customer", maxResults=max_results, orderBy="email").execute()
    users = results.get("users", [])
    if not users:
        return "No users found."
    return "\n".join([f"{u['primaryEmail']} ({u['name']['fullName']})" for u in users])

@mcp.tool()
def admin_create_user(primary_email: str, given_name: str, family_name: str, password: str) -> str:
    """Create a new user account in Google Workspace."""
    creds = get_credentials()
    service = build("admin", "directory_v1", credentials=creds)
    body = {
        "primaryEmail": primary_email,
        "name": {
            "givenName": given_name,
            "familyName": family_name
        },
        "password": password
    }
    user = service.users().insert(body=body).execute()
    return f"Käyttäjä luotu onnistuneesti: {user['primaryEmail']} (ID: {user['id']})"

@mcp.tool()
def admin_update_user(user_email: str, suspended: bool = None, org_unit_path: str = None) -> str:
    """Update user account settings (suspend/resume, move to organizational unit)."""
    creds = get_credentials()
    service = build("admin", "directory_v1", credentials=creds)
    body = {}
    if suspended is not None:
        body["suspended"] = suspended
    if org_unit_path is not None:
        body["orgUnitPath"] = org_unit_path
        
    if not body:
        return "Ei päivitettäviä arvoja määritetty."
        
    user = service.users().patch(userKey=user_email, body=body).execute()
    return f"Käyttäjän {user_email} tiedot päivitetty: {json.dumps(body)}"

# === 2. RYHMÄT JA JÄSENET (Directory API & Groups Settings API) ===

@mcp.tool()
def admin_list_groups(max_results: int = 100) -> str:
    """List groups in the Google Workspace domain using the Directory API."""
    creds = get_credentials()
    service = build("admin", "directory_v1", credentials=creds)
    results = service.groups().list(customer="my_customer", maxResults=max_results).execute()
    groups = results.get("groups", [])
    if not groups:
        return "No groups found."
    return "\n".join([f"{g['email']} ({g['name']}) - ID: {g['id']}" for g in groups])

@mcp.tool()
def admin_create_group(group_email: str, group_name: str, description: str = "") -> str:
    """Create a new Google Workspace group."""
    creds = get_credentials()
    service = build("admin", "directory_v1", credentials=creds)
    body = {
        "email": group_email,
        "name": group_name,
        "description": description
    }
    group = service.groups().insert(body=body).execute()
    return f"Ryhmä luotu: {group['email']} (ID: {group['id']})"

@mcp.tool()
def admin_add_group_member(group_email: str, member_email: str, role: str = "MEMBER") -> str:
    """Add a new member to a Google Workspace group."""
    creds = get_credentials()
    service = build("admin", "directory_v1", credentials=creds)
    body = {
        "email": member_email,
        "role": role
    }
    member = service.members().insert(groupKey=group_email, body=body).execute()
    return f"Lisätty jäsen {member_email} roolilla {role} ryhmään {group_email}"

@mcp.tool()
def admin_get_group_settings(group_email: str) -> str:
    """Get the settings of a Google Workspace group using Groups Settings API."""
    creds = get_credentials()
    service = build("groupssettings", "v1", credentials=creds)
    results = service.groups().get(groupUniqueId=group_email).execute()
    return json.dumps(results, indent=2)

@mcp.tool()
def admin_update_group_settings(group_email: str, settings_json: str) -> str:
    """Update settings of a Google Workspace group using Groups Settings API."""
    creds = get_credentials()
    service = build("groupssettings", "v1", credentials=creds)
    body = json.loads(settings_json)
    results = service.groups().patch(groupUniqueId=group_email, body=body).execute()
    return f"Ryhmän {group_email} asetukset päivitetty: {json.dumps(results, indent=2)}"

# === 3. LISENSSIT (License Manager API) ===

@mcp.tool()
def licensing_list_user_licenses(user_email: str) -> str:
    """List the license assignments for a specific user using Enterprise License Manager API."""
    creds = get_credentials()
    service = build("licensing", "v1", credentials=creds)
    results = service.licenseAssignments().listForUser(userId=user_email).execute()
    assignments = results.get("items", [])
    if not assignments:
        return f"No license assignments found for user {user_email}."
    return json.dumps(assignments, indent=2)

@mcp.tool()
def licensing_assign_license(user_email: str, product_id: str, sku_id: str) -> str:
    """Assign a license to a user in Google Workspace."""
    creds = get_credentials()
    service = build("licensing", "v1", credentials=creds)
    body = {
        "userId": user_email
    }
    assignment = service.licenseAssignments().insert(productId=product_id, skuId=sku_id, body=body).execute()
    return f"Lisenssi määritetty käyttäjälle: {json.dumps(assignment, indent=2)}"

@mcp.tool()
def licensing_remove_license(user_email: str, product_id: str, sku_id: str) -> str:
    """Remove a license assignment from a user."""
    creds = get_credentials()
    service = build("licensing", "v1", credentials=creds)
    service.licenseAssignments().delete(productId=product_id, skuId=sku_id, userId=user_email).execute()
    return f"Lisenssi {sku_id} poistettu käyttäjältä {user_email}."

# === 4. VAULT (Vault API) ===

@mcp.tool()
def vault_list_matters() -> str:
    """List the matters in Google Vault using Google Cloud Vault API."""
    creds = get_credentials()
    service = build("vault", "v1", credentials=creds)
    results = service.matters().list().execute()
    matters = results.get("matters", [])
    if not matters:
        return "No matters found in Vault."
    return "\n".join([f"Matter Name: {m['name']} (ID: {m['matterId']}) - State: {m['state']}" for m in matters])

@mcp.tool()
def vault_create_matter(name: str, description: str = "") -> str:
    """Create a new eDiscovery matter in Google Vault."""
    creds = get_credentials()
    service = build("vault", "v1", credentials=creds)
    body = {
        "name": name,
        "description": description
    }
    matter = service.matters().create(body=body).execute()
    return f"Vault-asia luotu: {matter['name']} (ID: {matter['matterId']})"

# === 5. ORGANISAATIOYKSIKÖT (Directory API) ===

@mcp.tool()
def admin_list_orgunits(type: str = "all") -> str:
    """List organizational units (OUs) in the Workspace domain."""
    creds = get_credentials()
    service = build("admin", "directory_v1", credentials=creds)
    results = service.orgunits().list(customerId="my_customer", type=type).execute()
    units = results.get("organizationUnits", [])
    if not units:
        return "No organizational units found."
    return json.dumps(units, indent=2)

@mcp.tool()
def admin_create_orgunit(name: str, parent_org_unit_path: str = "/") -> str:
    """Create a new organizational unit (OU) under a parent OU."""
    creds = get_credentials()
    service = build("admin", "directory_v1", credentials=creds)
    body = {
        "name": name,
        "parentOrgUnitPath": parent_org_unit_path
    }
    ou = service.orgunits().insert(customerId="my_customer", body=body).execute()
    return f"Organisaatioyksikkö luotu: {ou['orgUnitPath']} (ID: {ou['orgUnitId']})"

# === 6. LAITEHALLINTA (Cloud Identity Devices API) ===

@mcp.tool()
def identity_list_devices(customer: str = "my_customer") -> str:
    """List devices in Cloud Identity API."""
    creds = get_credentials()
    service = build("cloudidentity", "v1", credentials=creds)
    parent = f"customers/{customer}" if not customer.startswith("customers/") else customer
    results = service.devices().list(parent=parent).execute()
    devices = results.get("devices", [])
    if not devices:
        return "No devices found."
    return json.dumps(devices, indent=2)

@mcp.tool()
def identity_update_device_status(device_name: str, action: str) -> str:
    """Execute device action (e.g. approve, block, wipe) in Cloud Identity.
    
    device_name: Resource name of the device (e.g. customers/my_customer/devices/12345)
    action: The action to perform: 'approve', 'block', 'wipe', 'cancel_wipe'
    """
    creds = get_credentials()
    service = build("cloudidentity", "v1", credentials=creds)
    device_user_service = service.devices().deviceUsers()
    
    # Cloud Identity API käyttää operaatioita tai erillisiä päätepisteitä toiminnoille
    if action == "approve":
        result = device_user_service.approve(name=f"{device_name}/deviceUsers/my_user", body={}).execute()
    elif action == "block":
        result = device_user_service.block(name=f"{device_name}/deviceUsers/my_user", body={}).execute()
    elif action == "wipe":
        result = service.devices().wipe(name=device_name, body={}).execute()
    else:
        return f"Tuntematon laitekomento: {action}"
        
    return f"Laiteoperaatio {action} suoritettu: {json.dumps(result, indent=2)}"

# === 7. CHROME-KÄYTÄNNÖT (Chrome Policy API) ===

@mcp.tool()
def chrome_update_policy(policy_schema: str, org_unit_id: str, value_json: str) -> str:
    """Update a Chrome policy for a specific Organizational Unit (OU).
    
    policy_schema: The schema name of the policy (e.g., 'chrome.users.BrowserSignin')
    org_unit_id: The ID of the target OU (e.g., 'orgunits/03ph8a2z36qachz')
    value_json: JSON string representing the policy value object
    """
    creds = get_credentials()
    service = build("chromepolicy", "v1", credentials=creds)
    body = {
        "requests": [
            {
                "policyTargetKey": {
                    "targetResource": f"orgunits/{org_unit_id.split('/')[-1]}"
                },
                "policyValue": {
                    "policySchema": policy_schema,
                    "value": json.loads(value_json)
                },
                "updateMaskObject": {
                    "paths": ["value"]
                }
            }
        ]
    }
    result = service.customers().policies().orgunits().batchModify(customer="customers/my_customer", body=body).execute()
    return f"Chrome-käytäntö {policy_schema} päivitetty organisaatioyksikölle {org_unit_id}: {json.dumps(result, indent=2)}"

# === 8. ACCESS CONTEXT MANAGER (Access Context Manager API) ===

@mcp.tool()
def accesscontext_list_policies() -> str:
    """List Access Context Manager access policies."""
    creds = get_credentials()
    service = build("accesscontextmanager", "v1", credentials=creds)
    results = service.accessPolicies().list().execute()
    policies = results.get("accessPolicies", [])
    if not policies:
        return "No Access Policies found."
    return json.dumps(policies, indent=2)

@mcp.tool()
def accesscontext_update_access_level(policy_id: str, access_level_name: str, title: str, conditions_json: str) -> str:
    """Create or update a Context-Aware Access (CAA) access level under an access policy.
    
    policy_id: The ID of the parent Access Policy (e.g. 'accessPolicies/123456789')
    access_level_name: Resource name of the access level (e.g. 'accessPolicies/123/accessLevels/level_name')
    title: Short descriptive title
    conditions_json: JSON string representing the list of conditions
    """
    creds = get_credentials()
    service = build("accesscontextmanager", "v1", credentials=creds)
    
    body = {
        "title": title,
        "basic": {
            "combiningFunction": "AND",
            "conditions": json.loads(conditions_json)
        }
    }
    
    if access_level_name:
        # Päivitetään olemassa oleva pääsytaso
        result = service.accessPolicies().accessLevels().patch(
            name=access_level_name,
            body=body,
            updateMask="title,basic"
        ).execute()
        return f"Pääsytaso päivitetty: {json.dumps(result, indent=2)}"
    else:
        # Luodaan uusi pääsytaso
        result = service.accessPolicies().accessLevels().create(
            parent=f"accessPolicies/{policy_id.split('/')[-1]}",
            body=body
        ).execute()
        return f"Pääsytaso luotu: {json.dumps(result, indent=2)}"

# === 9. CLOUD IDENTITY POLICIES (Workspace Policy / DLP API) ===

@mcp.tool()
def identity_list_policies(filter: str = "") -> str:
    """List Cloud Identity policies (including Workspace DLP rules)."""
    creds = get_credentials()
    service = build("cloudidentity", "v1", credentials=creds)
    results = service.policies().list(filter=filter).execute()
    return json.dumps(results, indent=2)

@mcp.tool()
def identity_create_policy(setting_type: str, value_json: str, org_unit_id: str = None, group_id: str = None) -> str:
    """Create a Cloud Identity policy (DLP rule etc.) under customers/my_customer."""
    creds = get_credentials()
    service = build("cloudidentity", "v1", credentials=creds)
    
    # Rakennetaan CEL-kysely
    query_clauses = []
    if org_unit_id:
        query_clauses.append(f"entity.org_units.exists(org_unit, org_unit.org_unit_id == orgUnitId('{org_unit_id}'))")
    if group_id:
        query_clauses.append(f"entity.groups.exists(group, group.group_id == groupId('{group_id}'))")
    
    cel_query = " && ".join(query_clauses) if query_clauses else "true"
    
    body = {
        "customer": "customers/my_customer",
        "policyQuery": {
            "query": cel_query
        },
        "setting": {
            "type": setting_type,
            "value": json.loads(value_json)
        }
    }
    if org_unit_id:
        body["policyQuery"]["orgUnit"] = f"orgunits/{org_unit_id}"
    if group_id:
        body["policyQuery"]["group"] = f"groups/{group_id}"
        
    result = service.policies().create(body=body).execute()
    return f"Politiikka luotu: {json.dumps(result, indent=2)}"

@mcp.tool()
def identity_patch_policy(policy_name: str, value_json: str, update_mask: str = "setting.value") -> str:
    """Patch/update an existing Cloud Identity policy."""
    creds = get_credentials()
    service = build("cloudidentity", "v1", credentials=creds)
    body = {
        "setting": {
            "value": json.loads(value_json)
        }
    }
    result = service.policies().patch(name=policy_name, body=body, updateMask=update_mask).execute()
    return f"Politiikka päivitetty: {json.dumps(result, indent=2)}"

@mcp.tool()
def identity_delete_policy(policy_name: str) -> str:
    """Delete an existing Cloud Identity policy."""
    creds = get_credentials()
    service = build("cloudidentity", "v1", credentials=creds)
    service.policies().delete(name=policy_name).execute()
    return f"Politiikka poistettu: {policy_name}"

if __name__ == "__main__":
    mcp.run()
