# Suunnitelma: Räätälöidyn Workspace Admin MCP -palvelimen luonti

Tämä suunnitelma kuvaa räätälöidyn Python-pohjaisen Model Context Protocol (MCP) -palvelimen rakentamisen. Palvelin tarjoaa työkalut hallinnollisten rajapintojen käyttöön.

## Käytettävät API-rajapinnat (Google Workspace Admin)

Palvelin hyödyntää seuraavia Googlen rajapintoja:
1. **Directory API (Admin SDK)** (`admin.googleapis.com`): Käyttäjien, ryhmien ja organisaatioyksiköiden hallintaan.
2. **Groups Settings API** (`groupssettings.googleapis.com`): Workspace-ryhmien asetusten lukemiseen ja muokkaamiseen.
3. **Enterprise License Manager API** (`licensing.googleapis.com`): Käyttölisenssien hallintaan ja määrittämiseen.
4. **Google Cloud Vault API** (`vault.googleapis.com`): Sähköisen säilytyksen (eDiscovery) ja asioiden hallintaan.
5. **Cloud Identity API** (`cloudidentity.googleapis.com`): Laiterekisterin ja laitteiden hallintaan.
6. **Gmail Postmaster Tools API** (`gmailpostmastertools.googleapis.com`): Sähköpostiliikenteen ja maineen seurantaan.

## Käytettävät SDK:t ja ohjelmistokehykset

Projektissa käytetään seuraavia kirjastoja:
* **FastMCP (Model Context Protocol SDK for Python)**: Palvelimen luontiin ja MCP-standardin mukaisten työkalujen julkaisemiseen.
* **Google API Python Client** (`google-api-python-client`): Google Workspace API -kutsujen dynaamiseen tekemiseen Discovery-palvelun kautta.
* **Google Auth Libraries** (`google-auth-oauthlib`, `google-auth-httplib2`): OAuth 2.0 -käyttäjätodennuksen suorittamiseen paikallisesti.

## User Review Required

> [!IMPORTANT]
> Tunnistautumiseen käytetään **OAuth 2.0 User Flow** -menetelmää (Zero Trust -periaate). Järjestelmänvalvoja valtuuttaa toiminnot omalla nimellään ja identiteetillään.
> Sovelluksen ensimmäisellä käynnistyskerralla suoritetaan paikallinen selainpohjainen todennus, ja saatu virkistysavain (refresh token) tallennetaan paikallisesti (`token.json`).

## Open Questions

- Ei avoimia kysymyksiä. Tunnistautumistavaksi on valittu OAuth 2.0 User Flow.

## Proposed Changes

Luodaan uusi hakemisto `falko_mcp/` ja sinne tarvittavat tiedostot.

### [Component] Custom MCP Server

#### [NEW] [requirements.txt](file:///Users/jaakkokorhonen/Documents/falko.fi/falko_mcp/requirements.txt)
Asennetaan tarvittavat kirjastot:
- `mcp[cli]` (Python MCP SDK)
- `google-api-python-client` (Google API Discovery)
- `google-auth-httplib2`
- `google-auth-oauthlib`

#### [NEW] [mcp_server.py](file:///Users/jaakkokorhonen/Documents/falko.fi/falko_mcp/mcp_server.py)
Kirjoitetaan Python-koodi, joka alustaa `FastMCP`-palvelimen ja toteuttaa seuraavat toiminnot:
- OAuth 2.0 -valtuustojen lataaminen ja todennus (`token.json`-välimuistilla).
- `admin_list_users`: Hakee organisaation käyttäjät (Directory API).
- `admin_list_groups`: Listaa ryhmät (Directory API).
- `admin_get_group_settings`: Hakee ryhmän asetukset (Groups Settings API).
- `licensing_list_user_licenses`: Listaa käyttäjän lisenssit (License Manager API).
- `vault_list_matters`: Listaa Vault-asiat (Vault API).
- `identity_list_devices`: Listaa rekisteröidyt laitteet (Cloud Identity API).

#### [MODIFY] [mcp_config.json](file:///Users/jaakkokorhonen/Documents/falko.fi/mcp_config.json)
Päivitetään konfiguraatiotiedosto käynnistämään uusi mukautettu Python MCP -palvelin:
```json
{
  "mcpServers": {
    "falko-admin-mcp": {
      "command": "python3",
      "args": [
        "/Users/jaakkokorhonen/Documents/falko.fi/falko_mcp/mcp_server.py"
      ],
      "env": {
        "GOOGLE_APPLICATION_CREDENTIALS": "/Users/jaakkokorhonen/Documents/falko.fi/client_secret_627842255069-1n9igappk8co41d3ipstm2tbtsr44tuu.apps.googleusercontent.com.json"
      }
    }
  }
}
```

## Verification Plan

### Automated Tests
- Testataan Python-skriptin latautuminen ilman syntaksivirheitä.
- Testataan MCP-työkalujen listaus (`mcp dev` or direct execution of script).

### Manual Verification
- Kutsutaan yksittäisiä työkaluja tekoäly-asiakassovelluksen (Cursor tai Claude Desktop) kautta ja varmistetaan, että ne palauttavat oikeat tiedot Workspace-rajapinnoista.
