# Suunnitelma: audit-run -työkalun virheidenhallinta, kommentointi ja testaus

Tämä suunnitelma kuvaa `audit-run/main.py` -koodin kommentoinnin parantamisen, poikkeustilanteiden hallinnan (graceful exits) sekä unit- ja release-testien suunnittelun.

## Uudet käsitteet & Toiminnot

### 1. Puhdas ja pakkaamaton audit-raakadata (Raw API Data)
- Skripti kirjoittaa kunkin haetun konfiguraation (esim. `users.json`, `orgunits.json`, `vault_matters.json`) **täysin puhtaana raakadatana** suoraan Googlen API-rajapinnan palauttamassa JSON-muodossa.
- **Git hoitaa historian**: Sovellus ei itse tee historianhallintaa tai versiointia. Se vain korvaa paikalliset JSON-tiedostot uusimmalla rajapinnasta saadulla raakadatalla. Git huolehtii muutoshistoriasta ja diffien tallentamisesta commit-tasolla.
- **Virhetilanteet**: Jos jonkin rajapinnan haku epäonnistuu (esim. Vault puuttuu), kyseisen rajapinnan tiedostoa ei luoda tai päivitetä, ja virhe kirjataan erilliseen `audit_status.json` -lokitiedostoon.

### 2. Seuranta ja Git-integraatio
- Skripti suorittaa aina git-kloonauksen, tiedostojen ylikirjoituksen ja commit/push-operaatiot repositorioon.
- Tämä varmistaa, että kaikki muutokset ja ajot tallentuvat aukottomasti git-historiaan.

### 3. Ajotilan ja virheiden tallennus (`audit_status.json`)
- Jokaisen ajokerran päätteeksi luodaan tila- ja lokitiedosto `audit_status.json`, joka kirjoitetaan `audit-log/` -kansioon muiden asetustiedostojen viereen.
- Tiedoston rakenne:
  ```json
  {
    "timestamp": "2026-07-23T16:40:00Z",
    "status": "PARTIAL_SUCCESS",
    "exit_code": 0,
    "apis": {
      "customer": { "success": true },
      "domains": { "success": true },
      "orgunits": { "success": true },
      "users": { "success": true },
      "groups": { "success": true },
      "vault_matters": { "success": false, "error": "Customer does not have Vault installed." },
      "access_policies": { "success": false, "error": "GCP_ORGANIZATION_ID not set." }
    }
  }
  ```

## Graceful Exits & Poistumiskoodit

Skripti käyttää seuraavia poistumiskoodeja (exit codes):
- **`0` (Success / Partial Success)**: Ajo suoritettiin ja onnistuneet lokit saatiin tallennettua.
- **`1` (Configuration Error)**: Ympäristömuuttujat (`OAUTH_TOKEN_JSON`) puuttuvat. Työ keskeytetään heti.
- **`2` (Git Error)**: Git-kloonaus tai push epäonnistui (lokitietoja ei saatu talteen GitHubiin).

## Proposed Changes

### [Component] audit-run

#### [MODIFY] [main.py](file:///Users/jaakkokorhonen/Documents/falko.fi/audit-run/main.py)
- Pidetään Vault-rajapinnan haku ja oikeudet mukana.
- Erotetaan kunkin rajapinnan haku ja tallennus siten, että epäonnistuneet rajapinnat eivät ylikirjoita olemassa olevia varmuuskopiotiedostoja.
- Lisätään `audit_status.json` -tiedoston luonti ja tallennus.
- Lisätään perusteelliset kommentit koodiriveille.
