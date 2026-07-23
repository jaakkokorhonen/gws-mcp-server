# Falko Device Onboarding & GWS Admin MCP Server

Tämä repositorio sisältää työkalut ja asetukset Falkon työasemien liittämiseksi pilvihallintaan sekä Google Workspace Admin MCP -palvelimen.

---

## Automaattinen asennus (Suositeltu)

Voit ajaa koko asennuksen yhdellä terminaalikomennolla suoraan verkosta:

```bash
curl -sSL https://raw.githubusercontent.com/jaakkokorhonen/falko-device-onboarding/main/onboarding.sh | bash
```

---

## Manuaalinen asennus kansion kautta

Jos olet ladannut tai kloonannut tämän repositorion koneellesi, voit käyttää seuraavia tiedostoja:

### Vaihtoehto A: Asennus kuvakkeesta (Kaksoisklikkaus)
1. Kaksoisklikkaa repositoriosta löytyvää tiedostoa `onboarding.command`.
2. macOS avaa terminaalin ja suorittaa asennuksen puolestasi.
3. Seuraa ruudulle tulevia ohjeita profiilin asentamiseksi loppuun.

### Vaihtoehto B: macOS Configuration Profile (.mobileconfig)
1. Kaksoisklikkaa tiedostoa `ChromeEnrollment.mobileconfig`.
2. Avaa **System Settings** -> **Privacy & Security** -> **Profiles** ja asenna *Chrome Browser Cloud Management Enrollment* -profiili.
3. Käynnistä Chrome uudelleen (`Cmd + Q`).

### Vaihtoehto C: Komentarivi (Vain testikäyttöön)
Suorita seuraava komento terminaalissa asettaaksesi Enrollment Tokenin nykyiselle käyttäjälle:
```bash
defaults write com.google.Chrome CloudManagementEnrollmentToken "ca5a2a50-1653-4d1e-8610-7ed12ce3b365"
```
Käynnistä sen jälkeen Chrome uudelleen:
```bash
killall "Google Chrome" && open -a "Google Chrome" "chrome://policy"
```

---

## Google Workspace Admin MCP -palvelin

Tämä repositorio sisältää mukautetun Model Context Protocol (MCP) -palvelimen hallinnollisten Google Workspace -rajapintojen käyttöön.

### Rajapinnat ja ominaisuudet

Palvelin tukee seuraavia rajapintoja ja työkaluja:

* **Directory API**: Käyttäjien ja ryhmien hallinta (`admin_list_users`, `admin_list_groups`, `admin_create_user`, `admin_update_user`, `admin_create_group`, `admin_add_group_member`)
* **Groups Settings API**: Ryhmän asetusten haku ja päivitys (`admin_get_group_settings`, `admin_update_group_settings`)
* **License Manager API**: Käyttölisenssien hallinta (`licensing_list_user_licenses`, `licensing_assign_license`, `licensing_remove_license`)
* **Vault API**: eDiscovery-asioiden hallinta (`vault_list_matters`, `vault_create_matter`)
* **Cloud Identity API**: Laiterekisterin hallinta (`identity_list_devices`, `identity_update_device_status`)
* **Chrome Policy API**: Chrome-käytäntöjen hallinta (`chrome_update_policy`)
* **Access Context Manager API**: Pääsytasojen hallinta (`accesscontext_list_policies`, `accesscontext_update_access_level`)
* **Cloud Identity Policies API**: DLP-sääntöjen hallinta (`identity_list_policies`, `identity_create_policy`, `identity_patch_policy`, `identity_delete_policy`)

---

## Cloud Run -käyttöönotto (multi-admin)

### Arkkitehtuuri

Palvelin on suunniteltu pyörimään Google Cloud Run -ympäristössä SSE-transportilla. Jokainen admin käyttää omaa OAuth-tokeniaan, jolloin:

- **GWS-luvitukset vastaavat kutsujan omia oikeuksia** — admin ei voi tehdä operaatioita joihin hänellä ei ole GWS-oikeuksia
- **Audit-loki kirjaa kuka teki mitä** — jokainen tool-kutsu lokitetaan Cloud Loggingiin kutsujan sähköpostilla
- **Ei Domain-Wide Delegation -riippuvuutta** — Service Account ei impersonoi käyttäjiä

```
Admin (MCP-client)
  │  Authorization: Bearer <Google Identity Token>
  ▼
Cloud Run — MCP Server (SSE)
  │  1. Tunnistaa kutsijan Bearer-tokenista (sub + email)
  │  2. Hakee kutsujan GWS OAuth-tokenin Secret Managerista
  │  3. Tekee GWS API -kutsut kutsujan omilla luvilla
  │  4. Kirjaa audit-lokin Cloud Loggingiin
  ▼
Google Workspace APIs
```

### Komponentit

| Tiedosto | Kuvaus |
|---|---|
| `falko_mcp/mcp_server.py` | MCP-palvelin, tool-määrittelyt, audit-dekoraattori |
| `cloud_run/auth.py` | Identiteetin verifiointi, credentials-haku Secret Managerista, audit-loki |
| `cloud_run/Dockerfile` | Cloud Run -imagen rakennustiedosto |
| `cloud_run/onboard_admin.py` | Kertaluonteinen skripti uuden adminin OAuth-tokenin tallentamiseksi |

### Secret Manager -rakenne

Jokaiselle adminille luodaan oma secret:

```
gws-token-{google_sub}   ← OAuth token JSON (Credentials.to_json())
```

`google_sub` on Google-tilin pysyvä uniikki tunniste, joka haetaan Bearer-tokenin `sub`-claimista.

### Uuden adminin käyttöönotto

Kun uusi admin otetaan mukaan, ajetaan kerran paikallinen OAuth-flow:

```bash
cd cloud_run
python onboard_admin.py --project PROJECT_ID
# → avaa selaimen, admin kirjautuu ja hyväksyy
# → tallettaa token.json automaattisesti Secret Manageriin
```

### Cloud Run -deploy

```bash
# Build
gcloud builds submit --tag gcr.io/PROJECT_ID/gws-mcp-server ./cloud_run

# Deploy
gcloud run deploy gws-mcp-server \
  --image gcr.io/PROJECT_ID/gws-mcp-server \
  --region europe-north1 \
  --no-allow-unauthenticated \
  --set-env-vars "GCP_PROJECT_ID=PROJECT_ID" \
  --memory 512Mi \
  --timeout 60
```

Cloud Run service accountille tarvitaan IAM-roolit:
- `roles/secretmanager.secretAccessor` — tokenien luku
- `roles/secretmanager.secretVersionAdder` — refreshatun tokenin tallennus
- `roles/logging.logWriter` — audit-lokin kirjoitus

### MCP-clientin konfiguraatio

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

Token haetaan: `gcloud auth print-identity-token` (voimassa 1h, uusittava säännöllisesti).

### Audit-lokit

Jokainen tool-kutsu kirjataan Cloud Loggingiin loggerilla `gws-mcp-audit`:

```json
{
  "timestamp": "2026-07-23T17:39:00Z",
  "caller_email": "admin@yourdomain.com",
  "caller_sub": "1234567890",
  "tool": "admin_create_user",
  "params": {"primary_email": "new@yourdomain.com", "given_name": "New", "family_name": "User"},
  "result_summary": "User created: new@yourdomain.com (ID: ...)"
}
```

Haku Log Explorerissa:
```
logName="projects/PROJECT_ID/logs/gws-mcp-audit"
jsonPayload.caller_email="admin@yourdomain.com"
```

---

## Paikallinen kehitys (stdio-mode)

Paikallinen käyttö toimii edelleen alkuperäisellä OAuth user flow -tavalla:

```bash
cd falko_mcp
pip install -r requirements.txt
python mcp_server.py
```

MCP-konfiguraatio paikalliseen käyttöön: katso `mcp_config.example.json`.
