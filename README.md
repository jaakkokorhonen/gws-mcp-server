# Falko Device Onboarding & GWS Admin MCP Server

Tämä repositorio sisältää työkalut ja asetukset Falkon työasemien liittämiseksi pilvihallintaan sekä Google Workspace Admin MCP -palvelimen, joka pyörii Google Cloud Runissa.

---

## Automaattinen laiteasennus (Suositeltu)

```bash
curl -sSL https://raw.githubusercontent.com/jaakkokorhonen/falko-device-onboarding/main/onboarding.sh | bash
```

---

## Manuaalinen laiteasennus

### Vaihtoehto A: Kuvakkeesta (kaksoisklikkaus)
1. Kaksoisklikkaa tiedostoa `onboarding.command`.
2. Seuraa ruudun ohjeita.

### Vaihtoehto B: macOS Configuration Profile
1. Kaksoisklikkaa tiedostoa `ChromeEnrollment.mobileconfig`.
2. Avaa **System Settings → Privacy & Security → Profiles** ja asenna profiili.
3. Käynnistä Chrome uudelleen (`Cmd + Q`).

### Vaihtoehto C: Komentarivi (vain testikäyttöön)
```bash
defaults write com.google.Chrome CloudManagementEnrollmentToken "ca5a2a50-1653-4d1e-8610-7ed12ce3b365"
killall "Google Chrome" && open -a "Google Chrome" "chrome://policy"
```

---

## Google Workspace Admin MCP -palvelin

### Yleiskuvaus

Falko MCP Server on Model Context Protocol -palvelin, joka tarjoaa AI-assistenteille (Claude Desktop, Cursor jne.) työkalut Google Workspace -domainin hallintaan. Palvelin pyörii Google Cloud Runissa ja toteuttaa **per-admin OAuth -autentikoinnin**: jokainen admin käyttää omaa Google-tunnustaan, jolloin GWS:n normaali käyttöoikeushallinta (IAM) on voimassa ilman laajennettua service account -delegointia.

### Tuetut rajapinnat

| Alue | Työkalut |
|---|---|
| **Directory API** | `admin_list_users`, `admin_create_user`, `admin_update_user`, `admin_list_groups`, `admin_create_group`, `admin_add_group_member` |
| **Groups Settings API** | `admin_get_group_settings`, `admin_update_group_settings` |
| **License Manager API** | `licensing_list_user_licenses`, `licensing_assign_license`, `licensing_remove_license` |
| **Vault API** | `vault_list_matters`, `vault_create_matter` |
| **Org Units** | `admin_list_orgunits`, `admin_create_orgunit` |
| **Cloud Identity Devices** | `identity_list_devices`, `identity_update_device_status` |
| **Chrome Policy API** | `chrome_update_policy` |
| **Access Context Manager** | `accesscontext_list_policies`, `accesscontext_update_access_level` |
| **Cloud Identity Policies** | `identity_list_policies`, `identity_create_policy`, `identity_patch_policy`, `identity_delete_policy` |

---

## Arkkitehtuuri: per-admin OAuth Cloud Runissa

```
Admin (Claude Desktop / muu MCP-client)
  │
  │  Authorization: Bearer <Google Identity Token>   (1 h elinaika)
  ▼
Cloud Run — falko-admin-mcp  (--no-allow-unauthenticated)
  │
  ├─ get_caller_identity()     → verify Identity Token → {sub, email}
  ├─ get_user_credentials(sub) → Secret Manager: gws-token-{sub} → OAuth token
  ├─ tool executes             → Google Workspace APIs (käyttäjän omilla luvilla)
  └─ audit_log()               → Cloud Logging: gws-mcp-audit
  │
  ▼
Google Workspace APIs
```

### Miksi per-admin OAuth eikä Service Account + DWD?

| | Service Account + DWD | Per-admin OAuth (tämä toteutus) |
|---|---|---|
| **GWS-oikeudet** | Kaikki admineilla sama (super-admin) | Jokainen admin omilla luvilla |
| **Auditointi** | Kaikki toiminnot service accountin nimissä | Jokainen toiminto kirjataan oikealle henkilölle |
| **DWD-vaatimus** | Kyllä (jotkut organisaatiot kieltävät) | Ei tarvita |
| **Token-hallinta** | Automaattinen | Secret Manager per admin |

### Identiteetin vahvistus per pyyntö

Cloud Run vaatii `--no-allow-unauthenticated`-lipun, jolloin jokainen pyyntö sisältää Google Identity Tokenin (`Authorization: Bearer TOKEN`). Palvelin:

1. Verifioi tokenin `google.oauth2.id_token.verify_oauth2_token()`:lla.
2. Poimii `sub` (pysyvä, uniikki tili-ID) ja `email` (audit-lokia varten).
3. Hakee kyseisen adminin GWS OAuth -tokenin Secret Managerista avaimella `gws-token-{sub}`.
4. Ajaa tool-kutsun käyttäjän omilla credentialeilla.
5. Kirjaa audit-lokimerkin Cloud Loggingiin.

### Audit-loki

Jokainen tool-kutsu tuottaa strukturoidun loki-entryn Cloud Loggingin `gws-mcp-audit`-lokiin:

```json
{
  "timestamp": "2026-07-23T17:30:00.000Z",
  "caller_email": "admin@yourdomain.com",
  "caller_sub": "123456789012345678901",
  "tool": "admin_create_user",
  "params": {
    "primary_email": "newuser@yourdomain.com",
    "given_name": "New",
    "family_name": "User",
    "password": "[REDACTED]"
  },
  "result_summary": "User created: newuser@yourdomain.com (ID: 12345)"
}
```

Lokeja voi hakea Log Explorerista tai viedä BigQueryyn compliance-raportointia varten.

---

## Käyttöönotto

### 1. GCP-esivalmistelut

```bash
# Ota tarvittavat API:t käyttöön
gcloud services enable \
  run.googleapis.com \
  secretmanager.googleapis.com \
  logging.googleapis.com \
  admin.googleapis.com
```

### 2. Admin-onboarding (kerran per admin)

Jokainen admin suorittaa tämän kerran paikallisella koneella. Skripti avaa selaimen OAuth-hyväksyntää varten ja tallettaa tokenin Secret Manageriin.

```bash
pip install google-auth-oauthlib google-cloud-secret-manager

python scripts/onboard_admin.py \
  --project-id YOUR_GCP_PROJECT_ID \
  --client-secrets path/to/client_secret_*.json
```

Myönnä Cloud Run -service accountille oikeus secretiin:

```bash
gcloud secrets add-iam-policy-binding gws-token-{SUB} \
  --member='serviceAccount:CR_SA@PROJECT.iam.gserviceaccount.com' \
  --role='roles/secretmanager.secretVersionManager'
```

### 3. Imagen build ja deploy

```bash
# Build
gcloud builds submit --tag gcr.io/PROJECT_ID/gws-mcp-server

# Deploy
gcloud run deploy gws-mcp-server \
  --image gcr.io/PROJECT_ID/gws-mcp-server \
  --region europe-north1 \
  --no-allow-unauthenticated \
  --set-env-vars GCP_PROJECT_ID=YOUR_PROJECT_ID \
  --memory 512Mi \
  --timeout 60
```

### 4. MCP-clientin konfiguraatio

Claude Desktop tai muu SSE-pohjainen MCP-client:

```json
{
  "mcpServers": {
    "gws-admin": {
      "url": "https://gws-mcp-server-HASH-ew.a.run.app/sse",
      "headers": {
        "Authorization": "Bearer TOKEN"
      }
    }
  }
}
```

Token haetaan komennolla:
```bash
gcloud auth print-identity-token
```
Token on voimassa 1 tunnin. Automatisoi uusiminen tarpeen mukaan.

---

## Paikallinen kehitys

```bash
export FALKO_ENV=local
export GOOGLE_APPLICATION_CREDENTIALS=path/to/client_secret_*.json

cd falko_mcp
pip install -r requirements.txt
python mcp_server.py
```

Paikallisessa tilassa (`FALKO_ENV=local`) palvelin käyttää `stdio`-transportia ja alkuperäistä `InstalledAppFlow`/`token.json`-autentikointia — Cloud Run- tai Secret Manager -riippuvuuksia ei tarvita.

---

## Tietoturvahuomiot

- **`cloud-platform`-scope poistettu** — korvattu tarkkarajaisella `accesscontextmanager`-scopella.
- **Salasanoja ei lähetetä plaintextinä** — `admin_create_user` hashaa SHA-1:llä ja pakottaa `changePasswordAtNextLogin`.
- **Kaikki API-virheet käsitellään** — `HttpError` palautetaan stringinä eikä propagoidu raakana exceptionina.
- **Salasanat redaktoidaan audit-lokeista** automaattisesti ennen kirjausta.
- **Refresh token -vanheneminen**: jos admin revokoi oikeuden tai salasana vaihtuu, Secret Managerin token invalidoituu ja onboarding-skripti täytyy ajaa uudelleen.
