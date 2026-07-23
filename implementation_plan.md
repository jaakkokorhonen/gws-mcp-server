# Suunnitelma: audit-run -työkalun virheidenhallinta, kommentointi ja testaus

Tämä suunnitelma kuvaa `audit-run/main.py` -koodin kommentoinnin parantamisen, poikkeustilanteiden hallinnan (graceful exits) sekä unit- ja release-testien suunnittelun.

## Uudet käsitteet & Toiminnot

### 1. `--dry-run` (Kuiva-ajo)
- `--dry-run` -valitsimella ajettuna skripti hakee kaikki Workspace-asetukset ja kirjoittaa ne paikalliseen hakemistoon (oletuksena `./audit-log/`), mutta **ohittaa kokonaan Git-repositorion kloonauksen ja pushauksen GitHubiin**.
- Tämä mahdollistaa skriptin turvallisen testaamisen paikallisesti ilman riskiä git-historian sotkemisesta tai verkko-oikeuksien tarpeesta.

### 2. Ajotilan ja virheiden tallennus (`audit_status.json`)
- Jokaisen ajokerran päätteeksi luodaan tila- ja lokitiedosto `audit_status.json`, joka kirjoitetaan `audit-log/` -kansioon muiden asetustiedostojen viereen.
- Jos ajo suoritetaan pilvessä ja jokin rajapinta (kuten Vault) epäonnistuu (graceful exit), tieto tästä tallentuu git-historiaan osana `audit_status.json` -tiedostoa.
- Tiedoston rakenne:
  ```json
  {
    "timestamp": "2026-07-23T16:40:00Z",
    "status": "PARTIAL_SUCCESS",
    "exit_code": 0,
    "apis": {
      "directory": { "success": true },
      "vault": { "success": false, "error": "Customer does not have Vault installed." },
      "access_context_manager": { "success": false, "error": "GCP_ORGANIZATION_ID not set." }
    }
  }
  ```
- Jos tapahtuu kriittinen virhe (esim. Git-yhteysvirhe), tila kirjoitetaan vain paikalliseen lokiin ja suoritus päätetään sopivaan exit-koodiin.

## Graceful Exits & Poistumiskoodit

Skripti käyttää seuraavia poistumiskoodeja (exit codes):
- **`0` (Success / Partial Success)**: Ajo suoritettiin ja lokit saatiin tallennettua (vaikka jokin API olisi ohitettu).
- **`1` (Configuration Error)**: Ympäristömuuttujat (`OAUTH_TOKEN_JSON`) puuttuvat. Työ keskeytetään heti.
- **`2` (Git Error)**: Git-kloonaus tai push epäonnistui (lokitietoja ei saatu talteen GitHubiin).

## Proposed Changes

### [Component] audit-run

#### [MODIFY] [main.py](file:///Users/jaakkokorhonen/Documents/falko.fi/audit-run/main.py)
- Lisätään tuki `--dry-run` -valitsimelle (`argparse`).
- Lisätään `audit_status.json` -tiedoston luonti ja tallennus.
- Lisätään perusteelliset kommentit koodiriveille.
