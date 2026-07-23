import os
import sys
import json
import shutil
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from git import Repo

# Määritetään vaadittavat oikeudet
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
    "https://www.googleapis.com/auth/chrome.management.policy.readonly"
]

def run_audit():
    # 1. Ladataan valtuustot ympäristömuuttujasta (määritetty Secret Managerissa)
    token_json_str = os.environ.get("OAUTH_TOKEN_JSON")
    if not token_json_str:
        print("Virhe: Ympäristömuuttujaa OAUTH_TOKEN_JSON ei ole asetettu.")
        sys.exit(1)
        
    try:
        token_info = json.loads(token_json_str)
        creds = Credentials.from_authorized_user_info(token_info, SCOPES)
    except Exception as e:
        print(f"Virhe OAuth-tunnistetietojen lataamisessa: {e}")
        sys.exit(1)

    print("Käynnistetään Google Workspace -tietojen haku...")
    audit_data = {}

    # 2. Haetaan asetukset eri rajapinnoista
    # Directory API
    try:
        directory_service = build("admin", "directory_v1", credentials=creds)
        audit_data["customer"] = directory_service.customers().get(customerKey="my_customer").execute()
        audit_data["domains"] = directory_service.domains().list(customer="my_customer").execute()
        audit_data["orgunits"] = directory_service.orgunits().list(customerId="my_customer", type="all").execute()
        audit_data["users"] = directory_service.users().list(customer="my_customer").execute()
        audit_data["groups"] = directory_service.groups().list(customer="my_customer").execute()
        print("Directory API:n tiedot haettu onnistuneesti.")
    except Exception as e:
        print(f"Virhe haettaessa Directory-tietoja: {e}")
        audit_data["directory_error"] = str(e)

    # Vault API
    try:
        vault_service = build("vault", "v1", credentials=creds)
        audit_data["vault_matters"] = vault_service.matters().list().execute()
        print("Vault API:n tiedot haettu onnistuneesti.")
    except Exception as e:
        print(f"Virhe haettaessa Vault-tietoja: {e}")
        audit_data["vault_error"] = str(e)

    # Access Context Manager API
    try:
        ac_service = build("accesscontextmanager", "v1", credentials=creds)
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
            print("Access Context Manager -tiedot haettu onnistuneesti.")
        else:
            print("Access Context Manager: GCP_ORGANIZATION_ID ei asetettu, ohitetaan haku.")
    except Exception as e:
        print(f"Virhe haettaessa Access Context Manager -tietoja: {e}")
        audit_data["accesscontext_error"] = str(e)

    # 3. Tallennetaan ja viedään tiedot git-repositorioon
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
        
        # Kirjoitetaan raakadata erillisiin JSON-tiedostoihin
        for key, val in audit_data.items():
            file_path = os.path.join(audit_log_dir, f"{key}.json")
            with open(file_path, "w") as f:
                json.dump(val, f, indent=2)
                
        print("Audit-lokitiedostot kirjoitettu paikallisesti.")

        # Tarkistetaan onko muutoksia tehty
        if repo.is_dirty(untracked_files=True):
            repo.git.add("audit-log/")
            repo.index.commit("chore: update Workspace configuration audit logs [skip ci]")
            print("Pushetaan muutokset GitHubiin...")
            repo.remotes.origin.push()
            print("Auditointiloki päivitetty GitHubiin onnistuneesti.")
        else:
            print("Ei muutoksia asetuksissa. Mitään ei päivitetty.")
            
    except Exception as e:
        print(f"Virhe git-operaatioiden suorittamisessa: {e}")
        sys.exit(1)

if __name__ == "__main__":
    run_audit()
