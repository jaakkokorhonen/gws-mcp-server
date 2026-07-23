# Cloud Run Job: Google Workspace Configuration Auditor

Tämä hakemisto sisältää koodin ja ohjeet Cloud Run Job -työlle, joka lukee Google Workspace -organisaation asetukset raakadatana ja kirjoittaa ne repositorion `audit-log/` -kansioon.

## Toimintaperiaate

1. Suorituksen aikana skripti lataa ylläpitäjän OAuth-todennustiedot (`token.json`) ympäristömuuttujasta `OAUTH_TOKEN_JSON`.
2. Skripti lukee asetukset eri Google Workspace -rajapinnoista (Directory API, Domains, OrgUnits, Groups Settings, Vault, Access Context Manager).
3. Skripti kloonaa tämän repositorion väliaikaisesti hyödyntäen `GITHUB_TOKEN` -avainta (tai paikallista SSH/keychain-todennusta).
4. Skripti tallentaa asetukset raakadatana (JSON) kansioon `audit-log/`, tekee git-commitin ja pushaa muutokset suoraan GitHubiin.

---

## Tärkeät havainnot ja vianmääritys

* **Google Vault (Arkisto)**:
  - Jos Workspace-organisaatiossa ei ole Vaultia aktivoitu, skripti ohittaa sen virheen ja jatkaa muiden tietojen hakua.
  - *Vaultin aktivointi*: Vaatii käyttäjäkohtaisen lisenssin (mukana mm. Business Plus / Enterprise -tasoilla tai erillisenä add-onina) ja palvelun kytkemisen päälle Admin-paneelista (`Apps > Google Workspace > Google Vault`).
* **Access Context Manager (Context-Aware Access)**:
  - Rajapinta vaatii Google Cloud -organisaatiotunnuksen.
  - Aseta ympäristömuuttuja `GCP_ORGANIZATION_ID` (esim. `GCP_ORGANIZATION_ID=1234567890`), jotta pääsytasot voidaan hakea. Jos muuttujaa ei aseteta, haku ohitetaan siististi.
* **GitHub-kirjautuminen**:
  - Jos suoritat skriptiä paikallisesti kehitysympäristössä, voit asettaa `GITHUB_TOKEN=local`, jolloin skripti käyttää koneesi valmiiksi todennettuja git-avaimia (SSH/keychain) HTTPS-tokenien sijasta.

---

## Vaatimukset

* Google Cloud -projekti, jossa on aktivoitu:
  - Cloud Run
  - Artifact Registry
  - Secret Manager
  - Cloud Scheduler (ajastettuja ajoja varten)
* GitHub Personal Access Token (PAT), jolla on oikeus lukea ja kirjoittaa tähän repositorioon (kun ajetaan pilvessä).

---

## Käyttöönotto-ohjeet

### 1. Rakenna ja julkaise Docker-kuva

Suorita seuraavat komennot rakentaaksesi Docker-kuvan ja työntääksesi sen oman GCP-projektisi Artifact Registryyn:

```bash
# Luo Artifact Registry -säiliö (jos ei jo luotu)
gcloud artifacts repositories create mcp-audit-repo \
    --repository-format=docker \
    --location=europe-north1 \
    --description="Workspace Audit Container Repository"

# Rakenna ja pushaa kuva Cloud Buildin avulla
gcloud builds submit --tag europe-north1-docker.pkg.dev/[PROJECT_ID]/mcp-audit-repo/workspace-auditor:latest .
```

### 2. Tallenna salaisuudet Secret Manageriin

Tallenna Workspace OAuth `token.json` -sisältö ja GitHub PAT -tunnus turvallisesti Secret Manageriin:

```bash
# Tallenna Google Workspace OAuth Token
echo -n "$(cat token.json)" | gcloud secrets create workspace-oauth-token --data-file=-

# Tallenna GitHub PAT Token
echo -n "github_pat_..." | gcloud secrets create github-audit-token --data-file=-
```

### 3. Luo Cloud Run Job

Luo uusi Cloud Run Job hyödyntäen luotuja salaisuuksia ja ympäristömuuttujia:

```bash
gcloud run jobs create workspace-audit-job \
    --image=europe-north1-docker.pkg.dev/[PROJECT_ID]/mcp-audit-repo/workspace-auditor:latest \
    --region=europe-north1 \
    --set-env-vars="GITHUB_REPO=jaakkokorhonen/cep,GCP_ORGANIZATION_ID=[ORGANIZATION_ID]" \
    --set-secrets="OAUTH_TOKEN_JSON=workspace-oauth-token:latest,GITHUB_TOKEN=github-audit-token:latest" \
    --max-retries=1
```

### 4. Ajasta suoritus Cloud Schedulerilla (Kerran viikossa torstaisin klo 12:07)

Luo ajastin, joka suorittaa Cloud Run Jobin automaattisesti kerran viikossa torstaisin klo 12:07:

```bash
gcloud scheduler jobs create http workspace-audit-scheduler \
    --schedule="7 12 * * 4" \
    --location=europe-north1 \
    --uri="https://europe-north1-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/[PROJECT_ID]/jobs/workspace-audit-job:run" \
    --http-method=POST \
    --oauth-service-account-email="[SERVICE_ACCOUNT_EMAIL]"
```

*Huom: Varmista, että ajastimen käyttämällä palvelutunnuksella (Service Account) on `Cloud Run Invoker` -rooli jobille.*

### 5. Käynnistä työ manuaalisesti

Voit suorittaa auditoinnin milloin tahansa komentoriviltä odottamatta ajastusta:

```bash
gcloud run jobs execute workspace-audit-job --region=europe-north1
```
