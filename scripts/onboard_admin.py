#!/usr/bin/env python3
"""Onboard a new admin to the Falko MCP server.

Runs the OAuth InstalledAppFlow locally, retrieves the user's stable 'sub'
identifier from Google's userinfo endpoint, and stores the resulting token
in Secret Manager under the key 'gws-token-{sub}'.

This script is run ONCE per admin on a local machine — not in Cloud Run.

Usage:
    python scripts/onboard_admin.py \\
        --project-id YOUR_GCP_PROJECT_ID \\
        --client-secrets path/to/client_secret_*.json

Prerequisites:
    pip install google-auth-oauthlib google-cloud-secret-manager
    gcloud auth application-default login  (for Secret Manager write access)

Required IAM on the Cloud Run service account (set separately):
    roles/secretmanager.secretVersionAdder  -- to write refreshed tokens
    roles/secretmanager.secretAccessor      -- to read tokens per request
"""

import argparse
import json
import sys

from google.cloud import secretmanager
from google_auth_oauthlib.flow import InstalledAppFlow
import requests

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
    # Needed here to read the sub from userinfo:
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
]


def get_sub_and_email(creds) -> tuple[str, str]:
    """Fetch the stable 'sub' and email from Google's userinfo endpoint."""
    resp = requests.get(
        "https://www.googleapis.com/oauth2/v3/userinfo",
        headers={"Authorization": f"Bearer {creds.token}"},
    )
    resp.raise_for_status()
    data = resp.json()
    return data["sub"], data["email"]


def store_token(project_id: str, sub: str, token_json: str):
    """Create or update the Secret Manager secret for this admin."""
    sm = secretmanager.SecretManagerServiceClient()
    parent = f"projects/{project_id}"
    secret_id = f"gws-token-{sub}"
    secret_path = f"{parent}/secrets/{secret_id}"

    # Create the secret if it does not exist yet.
    try:
        sm.get_secret(name=secret_path)
        print(f"Secret {secret_id} already exists — adding new version.")
    except Exception:
        sm.create_secret(
            parent=parent,
            secret_id=secret_id,
            secret={"replication": {"automatic": {}}},
        )
        print(f"Created secret {secret_id}.")

    sm.add_secret_version(
        parent=secret_path,
        payload={"data": token_json.encode()},
    )
    print(f"Token stored in Secret Manager as {secret_id}.")


def main():
    parser = argparse.ArgumentParser(description="Onboard an admin to Falko MCP.")
    parser.add_argument("--project-id", required=True, help="GCP project ID")
    parser.add_argument(
        "--client-secrets",
        required=True,
        help="Path to OAuth client_secret_*.json (Desktop app type)",
    )
    args = parser.parse_args()

    print("Starting OAuth flow — a browser window will open for consent...")
    flow = InstalledAppFlow.from_client_secrets_file(args.client_secrets, SCOPES)
    creds = flow.run_local_server(port=0)

    sub, email = get_sub_and_email(creds)
    print(f"Authenticated as: {email} (sub={sub})")

    store_token(args.project_id, sub, creds.to_json())
    print(f"Onboarding complete for {email}.")
    print()
    print("Next steps:")
    print(f"  Ensure the Cloud Run service account has access to secret gws-token-{sub}:")
    print(f"  gcloud secrets add-iam-policy-binding gws-token-{sub} \\")
    print(f"    --member='serviceAccount:YOUR_CR_SA@YOUR_PROJECT.iam.gserviceaccount.com' \\")
    print(f"    --role='roles/secretmanager.secretVersionManager'")


if __name__ == "__main__":
    sys.exit(main())
