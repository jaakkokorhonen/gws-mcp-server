import os
import sys
import json
from mcp.server.fastmcp import FastMCP
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

# TODO(cloud-run-design): This server currently assumes a single local desktop user
# and stdio-style execution. To run this in Cloud Run for multiple admins, the
# authentication and transport model must change.
#
# Target design:
# 1. Transport: run FastMCP over HTTP/SSE instead of local stdio.
# 2. Identity: authenticate each incoming caller separately.
# 3. Authorization: execute Google Workspace API calls with that caller's own
#    OAuth token so the effective permissions match the admin's real privileges.
# 4. Auditability: record who invoked which tool with which parameters.
#
# Why this is needed:
# - Different admins have different delegated privileges in Google Workspace.
# - A shared service account would flatten permissions and make user-level
#   attribution harder.
# - The caller's own OAuth token preserves both effective permissions and audit
#   context.

SCOPES = [
    "https://www.googleapis.com/auth/admin.directory.user",
    "https://www.googleapis.com/auth/admin.directory.group",
    "https://www.googleapis.com/auth/apps.groups.settings",
    "https://www.googleapis.com/auth/apps.licensing",
    "https://www.googleapis.com/auth/ediscovery",
    "https://www.googleapis.com/auth/admin.directory.customer",
    "https://www.googleapis.com/auth/admin.directory.orgunit",
    "https://www.googleapis.com/auth/admin.directory.domain",
    "https://www.googleapis.com/auth/cloud-platform",
    "https://www.googleapis.com/auth/chrome.management.policy",
    "https://www.googleapis.com/auth/cloud-identity.policies"
]

mcp = FastMCP("falko-admin-mcp")

# TODO(cloud-run-design): Introduce a request-scoped credential resolver.
# Proposed shape:
#
#   def get_credentials_for_caller(caller_id: str) -> Credentials:
#       # 1. Resolve caller identity from inbound bearer token / IAP / proxy header
#       # 2. Load the caller's stored OAuth token from Secret Manager
#       # 3. Refresh access token when expired using refresh_token
#       # 4. Persist refreshed token back to Secret Manager
#       # 5. Return caller-bound Credentials
#
# Each MCP tool should use caller-bound credentials, not a single shared token.

def get_credentials():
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
                raise ValueError("GOOGLE_APPLICATION_CREDENTIALS-ympäristömuuttujaa ei ole asetettu, eikä client_secret-tiedostoa löytynyt.")

            flow = InstalledAppFlow.from_client_secrets_file(client_secrets_path, SCOPES)
            creds = flow.run_local_server(port=0)

        with open(token_path, "w") as token:
            token.write(creds.to_json())

    return creds

# TODO(cloud-run-design): For Cloud Run, replace get_credentials() with a model
# like this:
#
#   1. Incoming request is authenticated.
#   2. Extract stable caller identity, e.g. caller_sub + caller_email.
#   3. Read caller-specific OAuth token from Secret Manager:
#        secret: gws-token-{caller_sub}
#   4. Construct Credentials.from_authorized_user_info(...)
#   5. Refresh if needed and write new token version back to Secret Manager.
#
# This preserves per-admin authorization boundaries.
#
# Audit model:
# - caller_sub: stable unique principal id
# - caller_email: human-readable audit field
# - tool_name
# - tool_parameters (redacted where needed)
# - timestamp
# - result status / failure reason
#
# Write audit events to Cloud Logging as structured logs.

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

if __name__ == "__main__":
    mcp.run()
