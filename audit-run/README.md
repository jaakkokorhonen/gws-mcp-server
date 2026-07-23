# Cloud Run Job: Google Workspace Configuration Auditor

This directory contains the code and setup instructions for the Cloud Run Job that fetches Google Workspace organization settings as raw data and writes them to the `audit-log/` directory of this repository.

## How it works

1. During execution, the script loads the administrator's OAuth credentials (`token.json`) from the `OAUTH_TOKEN_JSON` environment variable.
2. The script retrieves configurations from various Google Workspace APIs (Directory API, Domains, OrgUnits, Groups Settings, Vault, Access Context Manager).
3. The script clones this repository temporarily using the `GITHUB_TOKEN` secret (or local SSH/keychain authentication).
4. The script saves the configuration as raw data (JSON format) in the `audit-log/` folder, creates a git commit, and pushes the changes directly to GitHub.

---

## Important Findings and Troubleshooting

* **Google Vault**:
  - If Google Vault is not active in the Workspace organization, the script gracefully skips the error and proceeds with fetching other configurations.
  - *Activating Vault*: Requires a per-user license (included in Business Plus / Enterprise tiers, or purchased as an add-on) and turning the service ON in the Admin Console (`Apps > Google Workspace > Google Vault`).
* **Access Context Manager (Context-Aware Access)**:
  - This API requires a Google Cloud organization ID.
  - Set the `GCP_ORGANIZATION_ID` environment variable (e.g., `GCP_ORGANIZATION_ID=1234567890`) to retrieve the access levels. If not set, this step is skipped gracefully.
* **GitHub Authentication**:
  - When running the script locally in a development environment, you can set `GITHUB_TOKEN=local`. The script will fall back to using your locally configured Git credentials (SSH/keychain) instead of requiring an HTTPS token.

---

## Prerequisites

### 1. Enable Google APIs in GCP
Ensure the following APIs are enabled in your Google Cloud Project:
* **Admin SDK API** (`admin.googleapis.com`)
* **Google Vault API** (`vault.googleapis.com`)
* **Access Context Manager API** (`accesscontextmanager.googleapis.com`)
* **Chrome Policy API** (`chromepolicy.googleapis.com`)
* **Cloud Identity API** (`cloudidentity.googleapis.com`)

### 2. Configure OAuth Consent Screen & Scopes
When generating the initial `token.json` file, the administrator must authorize the following scopes. Ensure the OAuth client used has these scopes enabled:
* `https://www.googleapis.com/auth/admin.directory.user.readonly`
* `https://www.googleapis.com/auth/admin.directory.group.readonly`
* `https://www.googleapis.com/auth/apps.groups.settings`
* `https://www.googleapis.com/auth/apps.licensing`
* `https://www.googleapis.com/auth/ediscovery.readonly`
* `https://www.googleapis.com/auth/admin.directory.customer.readonly`
* `https://www.googleapis.com/auth/admin.directory.orgunit.readonly`
* `https://www.googleapis.com/auth/admin.directory.domain.readonly`
* `https://www.googleapis.com/auth/cloud-platform` (Access Context Manager API)
* `https://www.googleapis.com/auth/chrome.management.policy.readonly` (Chrome Policy API)
* `https://www.googleapis.com/auth/cloud-identity.policies` (DLP & Cloud Identity Policies API)

> [!IMPORTANT]
> If you add new scopes later, you must delete your local `token.json`, re-run the login flow to generate a new token, and upload the updated version to Secret Manager.

### 3. Other Requirements
* A Google Cloud project with the following services enabled:
  - Cloud Run
  - Artifact Registry
  - Secret Manager
  - Cloud Scheduler (for scheduled execution)
* A GitHub Personal Access Token (PAT) with write access to this repository (when running in the cloud).

---

## Deployment Instructions

### 1. Build and Publish the Docker Image

Run the following commands to build the Docker image and push it to your GCP project's Artifact Registry:

```bash
# Create an Artifact Registry repository (if not already created)
gcloud artifacts repositories create mcp-audit-repo \
    --repository-format=docker \
    --location=europe-north1 \
    --description="Workspace Audit Container Repository"

# Build and push the image using Cloud Build
gcloud builds submit --tag europe-north1-docker.pkg.dev/[PROJECT_ID]/mcp-audit-repo/workspace-auditor:latest .
```

### 2. Save Secrets to Secret Manager

Save the Workspace OAuth `token.json` content and your GitHub PAT token securely in Secret Manager.

#### Create Secrets (First-time setup)
```bash
# Save Google Workspace OAuth Token
echo -n "$(cat token.json)" | gcloud secrets create workspace-oauth-token --data-file=-

# Save GitHub Token (using active local token from GitHub CLI)
gh auth token | gcloud secrets create github-audit-token --data-file=-
```

#### Update Secrets (Add new version when tokens change/refresh)
If your Workspace login token expires or you need to update your GitHub token, add a new secret version:
```bash
# Update Google Workspace OAuth Token version
gcloud secrets versions add workspace-oauth-token --data-file=token.json

# Update GitHub Token version (using GitHub CLI)
gh auth token | gcloud secrets versions add github-audit-token --data-file=-
```

### 3. Create the Cloud Run Job

Create a new Cloud Run Job utilizing the created secrets and environment variables:

```bash
gcloud run jobs create workspace-audit-job \
    --image=europe-north1-docker.pkg.dev/[PROJECT_ID]/mcp-audit-repo/workspace-auditor:latest \
    --region=europe-north1 \
    --set-env-vars="GITHUB_REPO=jaakkokorhonen/cep,GCP_ORGANIZATION_ID=[ORGANIZATION_ID]" \
    --set-secrets="OAUTH_TOKEN_JSON=workspace-oauth-token:latest,GITHUB_TOKEN=github-audit-token:latest" \
    --max-retries=1
```

### 4. Schedule Execution with Cloud Scheduler (Once a week on Thursdays at 12:07)

Create a scheduler job that automatically runs the Cloud Run Job once a week on Thursdays at 12:07:

```bash
gcloud scheduler jobs create http workspace-audit-scheduler \
    --schedule="7 12 * * 4" \
    --location=europe-north1 \
    --uri="https://europe-north1-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/[PROJECT_ID]/jobs/workspace-audit-job:run" \
    --http-method=POST \
    --oauth-service-account-email="[SERVICE_ACCOUNT_EMAIL]"
```

*Note: Ensure that the Service Account used by the scheduler has the `Cloud Run Invoker` role on the job.*

### 5. Run the Job Manually

You can trigger the audit execution at any time from the command line:

```bash
gcloud run jobs execute workspace-audit-job --region=europe-north1
```

---

## Verifying Job Success & Understanding Git History

### 1. Check `audit_status.json` (Recommended)
This file is committed **on every run** because its timestamp changes. Inspect the file in the `audit-log/` folder on GitHub to verify the latest execution status:
* **`timestamp`**: The exact UTC time when the audit run started.
* **`status`**: Overall status (`SUCCESS` or `PARTIAL_SUCCESS`).
* **`apis`**: Status and potential error messages for each Workspace/GCP API queried.

### 2. Understand Git Commit History
* **Only changed configuration files will show new commits**: If an API's configuration (e.g. `domains.json`) hasn't changed since the last run, Git will see no differences (diff is empty).
* Consequently, Git does not update the commit timestamp for that file, and it will keep showing its last-changed date (e.g., "3 days ago"). This allows you to easily track when a specific configuration was actually modified.

### 3. Check Cloud Run Console
Go to **Cloud Run > Jobs > workspace-audit-job** in the Google Cloud Console. Under the **Executions** tab, you will see a green checkmark indicating successful runs.
