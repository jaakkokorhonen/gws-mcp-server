# Suunnitelma: Workspace Admin MCP -kirjoitusominaisuuksien ja tietoturva-APIen toteutus

Tämä suunnitelma kuvaa muutokset, joilla lisätään kirjoitus- ja muokkaustoiminnot (luonti, poisto, muokkaus) falko-admin-mcp -palvelimeen. Samalla laajennetaan tukea tietoturva- ja laitehallintarajapinnoille (Access Context Manager, Chrome Policy ja Cloud Identity Devices).

## Käytettävät uudet API-rajapinnat

1. **Access Context Manager API** (`accesscontextmanager.googleapis.com`): Context-Aware Access (CAA) -pääsytasojen ja poikkeusten hallintaan.
2. **Chrome Policy API** (`chromepolicy.googleapis.com`): Chrome- selainten ja -laitteiden asetusten (kuten BrowserSignin-pakotuksen) muokkaamiseen.
3. **Cloud Identity Devices API** (`cloudidentity.googleapis.com`): Laiterekisterin ja laitteiden tilan hallintaan.

## User Review Required

> [!IMPORTANT]
> OAuth 2.0 -oikeudet (scopes) laajennetaan kattamaan kirjoitusoikeudet sekä Google Cloud Platform -laajuuden (`cloud-platform`), jota Access Context Manager API vaatii.
> Uusien oikeuksien käyttöönotto vaatii järjestelmänvalvojalta (`jaakko@falko.fi`) uuden OAuth-hyväksynnän selaimessa.

## Proposed Changes

### [Component] MCP Server

#### [MODIFY] [mcp_server.py](file:///Users/jaakkokorhonen/Documents/falko.fi/falko_mcp/mcp_server.py)

1. **OAuth Scopes -päivitys**:
   Muutetaan rajapintojen oikeudet kattamaan uudet tietoturva- ja laiterajapinnat:
   ```python
   SCOPES = [
       "https://www.googleapis.com/auth/admin.directory.user",
       "https://www.googleapis.com/auth/admin.directory.group",
       "https://www.googleapis.com/auth/apps.groups.settings",
       "https://www.googleapis.com/auth/apps.licensing",
       "https://www.googleapis.com/auth/ediscovery",
       "https://www.googleapis.com/auth/admin.directory.customer",
       "https://www.googleapis.com/auth/admin.directory.orgunit",
       "https://www.googleapis.com/auth/admin.directory.domain",
       # Uudet rajapinnat ja oikeudet:
       "https://www.googleapis.com/auth/cloud-platform",                # Access Context Manager API
       "https://www.googleapis.com/auth/chrome.management.policy",      # Chrome Policy API
       "https://www.googleapis.com/auth/cloud-identity.devices"         # Cloud Identity Devices API
   ]
   ```

2. **Uusien kirjoitustyökalujen lisäys**:
   Lisätään seuraavat työkalut `@mcp.tool()` -määrityksillä:
   
   * **Käyttäjät, Ryhmät ja Lisenssit**:
     - `admin_create_user(primary_email, given_name, family_name, password)`
     - `admin_update_user(user_email, suspended, org_unit_path)`
     - `admin_create_group(group_email, group_name)`
     - `admin_add_group_member(group_email, member_email)`
     - `admin_update_group_settings(group_email, settings_dict)`
     - `licensing_assign_license(user_email, product_id, sku_id)`
     - `licensing_remove_license(user_email, product_id, sku_id)`
     - `admin_create_orgunit(name, parent_org_unit_path)`
     - `vault_create_matter(name, description)`
   
   * **Tietoturva ja laitehallinta (Uudet työkalut)**:
     - `chrome_update_policy(org_unit_id, policy_name, policy_value)`: Päivittää Chrome-selaimen tai -laitteen käytännön (esim. `BrowserSignin` tai `ExtensionSettings`) tietylle organisaatioyksikölle (Chrome Policy API).
     - `accesscontext_update_access_level(access_level_name, conditions)`: Päivittää tai luo Context-Aware Access (CAA) -pääsytason (Access Context Manager API).
     - `identity_update_device(device_id, status)`: Päivittää laitteen tilan laitehallinnassa (Cloud Identity Devices API).

## Verification Plan

### Automated Tests
- Testataan, että palvelin käynnistyy virheettömästi ja kaikki työkalut rekisteröityvät.
- Varmistetaan, että todennuslinkki avaa selainikkunan laajennettujen oikeuksien hyväksymistä varten.

### Manual Verification
- Testataan Chrome-käytännön päivitystä IT-testi-OU:lle ja varmistetaan muutos Admin-paneelista (Devices > Chrome > Settings).
