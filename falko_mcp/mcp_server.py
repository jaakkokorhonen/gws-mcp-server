import os
import sys
import json
from mcp.server.fastmcp import FastMCP
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

# Määritetään vaadittavat OAuth-oikeusalueet (scopes)
SCOPES = [
    "https://www.googleapis.com/auth/admin.directory.user.readonly",
    "https://www.googleapis.com/auth/admin.directory.group.readonly",
    "https://www.googleapis.com/auth/apps.groups.settings",
    "https://www.googleapis.com/auth/apps.licensing",
    "https://www.googleapis.com/auth/ediscovery.readonly",
    "https://www.googleapis.com/auth/cloud-identity.devices.readonly"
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
                # Etsitään client_secret-tiedostoa työtilan juuresta
                workspace_dir = os.path.dirname(script_dir)
                for f in os.listdir(workspace_dir):
                    if f.startswith("client_secret_") and f.endswith(".json"):
                        client_secrets_path = os.path.join(workspace_dir, f)
                        break
            
            if not client_secrets_path or not os.path.exists(client_secrets_path):
                raise ValueError("GOOGLE_APPLICATION_CREDENTIALS-ympäristömuuttujaa ei ole asetettu, eikä client_secret-tiedostoa löytynyt.")
            
            flow = InstalledAppFlow.from_client_secrets_file(client_secrets_path, SCOPES)
            creds = flow.run_local_server(port=0)
            
        # Tallennetaan tunnus välimuistiin tulevia käynnistyksiä varten
        with open(token_path, "w") as token:
            token.write(creds.to_json())
            
    return creds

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
def admin_get_group_settings(group_email: str) -> str:
    """Get the settings of a Google Workspace group using Groups Settings API."""
    creds = get_credentials()
    service = build("groupssettings", "v1", credentials=creds)
    results = service.groups().get(groupUniqueId=group_email).execute()
    return json.dumps(results, indent=2)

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

if __name__ == "__main__":
    mcp.run()
