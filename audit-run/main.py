import os
import sys
import json
import shutil
from datetime import datetime, timezone
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from git import Repo

# Määritetään auditointiin vaadittavat OAuth-oikeudet (scopes)
SCOPES = [
    "https://www.googleapis.com/auth/admin.directory.user.readonly",
    "https://www.googleapis.com/auth/admin.directory.group.readonly",
    "https://www.googleapis.com/auth/apps.groups.settings",
    "https://www.googleapis.com/auth/apps.licensing",
    "https://www.googleapis.com/auth/ediscovery.readonly",
    "https://www.googleapis.com/auth/admin.directory.customer.readonly",
    "https://www.googleapis.com/auth/admin.directory.orgunit.readonly",
    "https://www.googleapis.com/auth/admin.directory.domain.readonly",
    "https://www.googleapis.com/auth/cloud-platform",
    "https://www.googleapis.com/auth/chrome.management.policy.readonly",
    "https://www.googleapis.com/auth/cloud-identity.policies"
]

def run_audit():
    """Suorittaa Google Workspace -organisaation asetusten auditoinnin ja tallentaa tulokset git-repositorioon."""
    
    # 1. Ladataan valtuustot ympäristömuuttujasta (Secret Managerista)
    token_json_str = os.environ.get("OAUTH_TOKEN_JSON")
    if not token_json_str:
        print("Virhe: Ympäristömuuttujaa OAUTH_TOKEN_JSON ei ole asetettu.", file=sys.stderr)
        sys.exit(1)
        
    try:
        token_info = json.loads(token_json_str)
        creds = Credentials.from_authorized_user_info(token_info, SCOPES)
    except Exception as e:
        print(f"Virhe OAuth-tunnistetietojen lataamisessa: {e}", file=sys.stderr)
        sys.exit(1)

    print("Käynnistetään Google Workspace -tietojen haku...")
    
    # Alustetaan sanakirjat tuloksille ja tiloille
    audit_data = {}
    api_status = {}
    has_failures = False

    # Alustetaan API-palvelut
    directory_service = build("admin", "directory_v1", credentials=creds)
    vault_service = build("vault", "v1", credentials=creds)
    ac_service = build("accesscontextmanager", "v1", credentials=creds)
    ci_service = build("cloudidentity", "v1", credentials=creds)

    # 2. HAETAAN TIEDOT RAJAPINNOISTA YKSITELLEN

    # -- Directory API: Asiakkaan tiedot --
    try:
        audit_data["customer"] = directory_service.customers().get(customerKey="my_customer").execute()
        api_status["customer"] = {"success": True}
    except Exception as e:
        has_failures = True
        error_msg = str(e)
        if isinstance(e, HttpError):
            error_msg = f"HTTP {e.resp.status}: {e.reason}"
        audit_data["customer"] = {"error": "Haku epäonnistui", "details": error_msg}
        api_status["customer"] = {"success": False, "error": error_msg}

    # -- Directory API: Verkkotunnukset --
    try:
        audit_data["domains"] = directory_service.domains().list(customer="my_customer").execute()
        api_status["domains"] = {"success": True}
    except Exception as e:
        has_failures = True
        error_msg = str(e)
        if isinstance(e, HttpError):
            error_msg = f"HTTP {e.resp.status}: {e.reason}"
        audit_data["domains"] = {"error": "Haku epäonnistui", "details": error_msg}
        api_status["domains"] = {"success": False, "error": error_msg}

    # -- Directory API: Organisaatioyksiköt (OUs) --
    try:
        audit_data["orgunits"] = directory_service.orgunits().list(customerId="my_customer", type="all").execute()
        api_status["orgunits"] = {"success": True}
    except Exception as e:
        has_failures = True
        error_msg = str(e)
        if isinstance(e, HttpError):
            error_msg = f"HTTP {e.resp.status}: {e.reason}"
        audit_data["orgunits"] = {"error": "Haku epäonnistui", "details": error_msg}
        api_status["orgunits"] = {"success": False, "error": error_msg}

    # -- Directory API: Käyttäjät --
    try:
        audit_data["users"] = directory_service.users().list(customer="my_customer").execute()
        api_status["users"] = {"success": True}
    except Exception as e:
        has_failures = True
        error_msg = str(e)
        if isinstance(e, HttpError):
            error_msg = f"HTTP {e.resp.status}: {e.reason}"
        audit_data["users"] = {"error": "Haku epäonnistui", "details": error_msg}
        api_status["users"] = {"success": False, "error": error_msg}

    # -- Directory API: Ryhmät --
    try:
        audit_data["groups"] = directory_service.groups().list(customer="my_customer").execute()
        api_status["groups"] = {"success": True}
    except Exception as e:
        has_failures = True
        error_msg = str(e)
        if isinstance(e, HttpError):
            error_msg = f"HTTP {e.resp.status}: {e.reason}"
        audit_data["groups"] = {"error": "Haku epäonnistui", "details": error_msg}
        api_status["groups"] = {"success": False, "error": error_msg}

    # -- Vault API: eDiscovery-asiat (Matters) --
    try:
        audit_data["vault_matters"] = vault_service.matters().list().execute()
        api_status["vault_matters"] = {"success": True}
    except Exception as e:
        has_failures = True
        error_msg = str(e)
        if isinstance(e, HttpError):
            error_msg = f"HTTP {e.resp.status}: {e.reason}"
        audit_data["vault_matters"] = {"error": "Haku epäonnistui", "details": error_msg}
        api_status["vault_matters"] = {"success": False, "error": error_msg}

    # -- Access Context Manager API: Pääsytasot (Access Levels) --
    try:
        org_id = os.environ.get("GCP_ORGANIZATION_ID")
        if org_id:
            parent_org = f"organizations/{org_id}"
            policies = ac_service.accessPolicies().list(parent=parent_org).execute().get("accessPolicies", [])
            audit_data["access_policies"] = policies
            access_levels = {}
            for policy in policies:
                levels = ac_service.accessPolicies().accessLevels().list(parent=policy["name"]).execute()
                access_levels[policy["name"]] = levels.get("accessLevels", [])
            audit_data["access_levels"] = access_levels
            api_status["access_context"] = {"success": True}
        else:
            raise ValueError("GCP_ORGANIZATION_ID-ympäristömuuttujaa ei ole asetettu.")
    except Exception as e:
        has_failures = True
        error_msg = str(e)
        if isinstance(e, HttpError):
            error_msg = f"HTTP {e.resp.status}: {e.reason}"
        audit_data["access_policies"] = {"error": "Haku epäonnistui", "details": error_msg}
        api_status["access_context"] = {"success": False, "error": error_msg}

    # -- Cloud Identity API: Käytännöt (Policies, esim. DLP-säännöt) --
    try:
        audit_data["identity_policies"] = ci_service.policies().list(filter='customer == "customers/my_customer"').execute()
        api_status["identity_policies"] = {"success": True}
    except Exception as e:
        has_failures = True
        error_msg = str(e)
        if isinstance(e, HttpError):
            error_msg = f"HTTP {e.resp.status}: {e.reason}"
        audit_data["identity_policies"] = {"error": "Haku epäonnistui", "details": error_msg}
        api_status["identity_policies"] = {"success": False, "error": error_msg}

    # 3. KIRJOITETAAN TULOKSET JA TILATIEDOSTO

    # Luodaan ajo-tila (audit_status.json)
    audit_status = {
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "status": "PARTIAL_SUCCESS" if has_failures else "SUCCESS",
        "exit_code": 0,
        "apis": api_status
    }

    # Git-asetukset
    github_token = os.environ.get("GITHUB_TOKEN")
    repo_url = os.environ.get("GITHUB_REPO", "jaakkokorhonen/cep")
    
    temp_repo_dir = "/tmp/cep_repo"
    if os.path.exists(temp_repo_dir):
        shutil.rmtree(temp_repo_dir)

    print(f"Kloonataan repositori {repo_url}...")
    if github_token and github_token != "local":
        authenticated_url = f"https://{github_token}@github.com/{repo_url}.git"
    else:
        # Käytetään paikallista git-autentikointia (SSH/keychain)
        authenticated_url = f"https://github.com/{repo_url}.git"
    
    try:
        repo = Repo.clone_from(authenticated_url, temp_repo_dir)
        audit_log_dir = os.path.join(temp_repo_dir, "audit-log")
        os.makedirs(audit_log_dir, exist_ok=True)
        
        # Kirjoitetaan kunkin rajapinnan tulos (raakadata tai virhe) suoraan omaan JSON-tiedostoonsa
        for key, val in audit_data.items():
            file_path = os.path.join(audit_log_dir, f"{key}.json")
            with open(file_path, "w") as f:
                json.dump(val, f, indent=2)
                
        # Kirjoitetaan myös yleinen ajon tila lokikansioon
        status_file_path = os.path.join(audit_log_dir, "audit_status.json")
        with open(status_file_path, "w") as f:
            json.dump(audit_status, f, indent=2)
            
        print("Audit-lokitiedostot kirjoitettu paikallisesti.")

        # Commitoidaan ja pushataan muutokset GitHubiin
        if repo.is_dirty(untracked_files=True):
            repo.git.add("audit-log/")
            commit_message = f"chore: update Workspace configuration audit logs ({audit_status['status']}) [skip ci]"
            repo.index.commit(commit_message)
            print("Pushetaan muutokset GitHubiin...")
            repo.remotes.origin.push()
            print("Auditointiloki päivitetty GitHubiin onnistuneesti.")
        else:
            print("Ei muutoksia asetuksissa. Mitään ei päivitetty.")
            
    except Exception as e:
        print(f"Virhe git-operaatioiden suorittamisessa: {e}", file=sys.stderr)
        sys.exit(2)

if __name__ == "__main__":
    run_audit()
