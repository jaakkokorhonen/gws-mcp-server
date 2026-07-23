"""One-time onboarding script for a new GWS admin.

Run this locally once per admin to authorise their Google Account for
GWS API access and store the resulting OAuth token in Secret Manager.
After onboarding the admin can use the Cloud Run MCP server immediately;
no further manual steps are required until the refresh token is revoked.

Usage:
    python onboard_admin.py --project PROJECT_ID [--secrets-file path/to/client_secret.json]

The script will:
  1. Run the local OAuth browser flow (InstalledAppFlow)
  2. Fetch the admin's Google Account sub via the OAuth2 userinfo endpoint
  3. Create or update the Secret Manager secret gws-token-{sub}
  4. Print the secret name for verification

Required IAM on the executing identity:
  - roles/secretmanager.admin (or secretVersionAdder + secretCreator)
"""

import argparse
import json
import os
import sys

import requests as http_requests
from google.cloud import secretmanager
from google_auth_oauthlib.flow import InstalledAppFlow

# Must match the SCOPES list in auth.py exactly.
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
    # openid + email needed to fetch sub and email from userinfo endpoint
    "openid",
    "email",
]


def _find_client_secrets(hint: str = None) -> str:
    """Locate client_secret_*.json in the current or parent directory."""
    if hint and os.path.exists(hint):
        return hint
    for directory in [".", ".."]:
        for fname in os.listdir(directory):
            if fname.startswith("client_secret_") and fname.endswith(".json"):
                return os.path.join(directory, fname)
    raise FileNotFoundError(
        "No client_secret_*.json found. "
        "Pass --secrets-file or place the file in the current directory."
    )


def _get_user_info(creds) -> dict:
    """Fetch sub and email from Google OAuth2 userinfo endpoint."""
    resp = http_requests.get(
        "https://www.googleapis.com/oauth2/v3/userinfo",
        headers={"Authorization": f"Bearer {creds.token}"},
    )
    resp.raise_for_status()
    return resp.json()  # contains 'sub' and 'email'


def _ensure_secret_exists(sm, project_id: str, secret_id: str) -> str:
    """Create the secret if it does not exist; return its resource name."""
    parent = f"projects/{project_id}"
    secret_name = f"{parent}/secrets/{secret_id}"
    try:
        sm.get_secret(name=secret_name)
    except Exception:
        sm.create_secret(
            parent=parent,
            secret_id=secret_id,
            secret={"replication": {"automatic": {}}},
        )
    return secret_name


def main():
    parser = argparse.ArgumentParser(description="Onboard a GWS admin to the MCP server")
    parser.add_argument("--project", required=True, help="GCP project ID")
    parser.add_argument("--secrets-file", help="Path to client_secret_*.json", default=None)
    args = parser.parse_args()

    secrets_file = _find_client_secrets(args.secrets_file)
    print(f"Using client secrets: {secrets_file}")

    # Step 1: Run OAuth browser flow
    print("Opening browser for Google authorisation...")
    flow = InstalledAppFlow.from_client_secrets_file(secrets_file, SCOPES)
    creds = flow.run_local_server(port=0)
    print("Authorisation successful.")

    # Step 2: Fetch sub and email from userinfo endpoint
    user_info = _get_user_info(creds)
    sub = user_info["sub"]
    email = user_info["email"]
    print(f"Admin identified: {email} (sub={sub})")

    # Step 3: Store token in Secret Manager under gws-token-{sub}
    sm = secretmanager.SecretManagerServiceClient()
    secret_id = f"gws-token-{sub}"
    secret_name = _ensure_secret_exists(sm, args.project, secret_id)
    sm.add_secret_version(
        parent=secret_name,
        payload={"data": creds.to_json().encode()},
    )

    print(f"Token stored in Secret Manager: {secret_name}")
    print(f"Admin {email} is ready to use the Cloud Run MCP server.")


if __name__ == "__main__":
    main()
