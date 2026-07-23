# Suunnitelma: Workspace Admin MCP -kirjoitusominaisuuksien toteutus

Tämä suunnitelma kuvaa muutokset, joilla lisätään kirjoitus- ja muokkaustoiminnot (luonti, poisto, muokkaus) falko-admin-mcp -palvelimeen Workspace-asetusten hallintaan.

## User Review Required

> [!IMPORTANT]
> OAuth 2.0 -oikeudet (scopes) laajennetaan vain luku (readonly) -tunnuksista täysiin kirjoitusoikeuksiin.
> Uusien oikeuksien käyttöönotto vaatii järjestelmänvalvojalta (`jaakko@falko.fi`) uuden OAuth-hyväksynnän selaimessa, sillä aikaisempi `token.json` ei kata uusia laajoja oikeuksia.

## Proposed Changes

### [Component] MCP Server

#### [MODIFY] [mcp_server.py](file:///Users/jaakkokorhonen/Documents/falko.fi/falko_mcp/mcp_server.py)

1. **OAuth Scopes -päivitys**:
   Muutetaan rajapintojen oikeudet kattamaan kirjoitus- ja muokkausoikeudet:
   ```python
   SCOPES = [
       "https://www.googleapis.com/auth/admin.directory.user",          # Vain luku -> Täydet oikeudet
       "https://www.googleapis.com/auth/admin.directory.group",         # Vain luku -> Täydet oikeudet
       "https://www.googleapis.com/auth/apps.groups.settings",          # (Säilyy ennallaan)
       "https://www.googleapis.com/auth/apps.licensing",                # (Säilyy ennallaan)
       "https://www.googleapis.com/auth/ediscovery",                    # Vain luku -> Täydet oikeudet
       "https://www.googleapis.com/auth/admin.directory.customer",     # Vain luku -> Täydet oikeudet
       "https://www.googleapis.com/auth/admin.directory.orgunit",       # Vain luku -> Täydet oikeudet
       "https://www.googleapis.com/auth/admin.directory.domain"         # Vain luku -> Täydet oikeudet
   ]
   ```

2. **Uusien kirjoitustyökalujen lisäys**:
   Lisätään seuraavat työkalut `@mcp.tool()` -määrityksillä:
   
   * **Käyttäjät**:
     - `admin_create_user(primary_email, given_name, family_name, password)`: Luo uuden käyttäjätunnuksen.
     - `admin_update_user(user_email, suspended, org_unit_path)`: Päivittää käyttäjän tilan tai siirtää organisaatioyksikköön.
   * **Ryhmät ja asetukset**:
     - `admin_create_group(group_email, group_name)`: Luo uuden ryhmän.
     - `admin_add_group_member(group_email, member_email)`: Lisää jäsenen ryhmään.
     - `admin_update_group_settings(group_email, settings_dict)`: Päivittää ryhmän asetukset.
   * **Lisenssit**:
     - `licensing_assign_license(user_email, product_id, sku_id)`: Määrittää lisenssin käyttäjälle.
     - `licensing_remove_license(user_email, product_id, sku_id)`: Poistaa lisenssin käyttäjältä.
   * **Organisaatioyksiköt**:
     - `admin_create_orgunit(name, parent_org_unit_path)`: Luo uuden organisaatioyksikön (OU).
   * **Vault**:
     - `vault_create_matter(name, description)`: Luo uuden eDiscovery-asian.

## Verification Plan

### Automated Tests
- Testataan, että palvelin käynnistyy virheettömästi uusilla oikeuksilla ja työkaluilla.
- Poistetaan vanha `token.json` automaattisesti käynnistyksen yhteydessä, jos oikeudet muuttuvat, jotta uusi OAuth-kirjautumisruutu aukeaa.

### Manual Verification
- Testataan työkaluja (kuten testikäyttäjän luomista tai ryhmän luontia) tekoälysovelluksen kautta ja varmistetaan muutokset Google Workspace Admin -paneelista.
