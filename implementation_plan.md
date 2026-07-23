# Suunnitelma: audit-run -työkalun virheidenhallinta, kommentointi ja testaus

Tämä suunnitelma kuvaa `audit-run/main.py` -koodin kommentoinnin parantamisen, poikkeustilanteiden hallinnan (graceful exits) sekä unit- ja release-testien suunnittelun.

## Uudet käsitteet & Toiminnot

### 1. Suora ja konunistelematon audit-tulos (Direct API Output)
- Skripti kirjoittaa kunkin haetun konfiguraation tuloksen (esim. `users.json`, `vault_matters.json`) suoraan omaksi tiedostokseen.
- **Onnistunut kysely**: Tiedostoon kirjoitetaan rajapinnan palauttama raakadata.
- **Epäonnistunut kysely** (kuten puuttuva lisenssi, väärä organisaatiotunnus tai poistettu API): Tiedostoon kirjoitetaan suoraan rajapinnan virhevastaus (JSON-muodossa).
- **Git hoitaa historian**: Sovellus ei yritä suojella tiedostoja ylikirjoitukselta. Jos jokin API alkaa palauttaa virhettä, virhe kirjoitetaan tiedostoon ja ylikirjoittaa aiemman sisällön. Git tallentaa tästä uuden commitin ja näyttää diffissä tarkan muutoksen (toimivasta tilasta virhetilaan). Tämä takaa tarkan auditointihistorian.

### 2. Seuranta ja Git-integraatio
- Skripti suorittaa aina git-kloonauksen, tiedostojen ylikirjoituksen ja commit/push-operaatiot repositorioon.
- Tämä varmistaa, että kaikki muutokset ja ajot tallentuvat aukottomasti git-historiaan.

## Graceful Exits & Poistumiskoodit

Skripti käyttää seuraavia poistumiskoodeja (exit codes):
- **`0` (Success)**: Ajo suoritettiin ja kaikki tulokset (onnistumiset ja API-virheet) saatiin commitoitua gitiin.
- **`1` (Configuration Error)**: Ympäristömuuttujat (`OAUTH_TOKEN_JSON`) puuttuvat. Työ keskeytetään heti.
- **`2` (Git Error)**: Git-kloonaus tai push epäonnistui (tietoja ei saatu talteen GitHubiin).
