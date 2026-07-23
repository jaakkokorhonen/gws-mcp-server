# Suunnitelma: Cloud Run Job ja auditointilokin tallennus repositorioon

Tämä suunnitelma kuvaa Cloud Run Job -työn toteuttamisen, joka lukee Google Workspace -organisaation asetukset raakadatana ja tallentaa ne git-commitina `jaakkokorhonen/cep` -repositorion `audit-log/` -kansioon. Koodi ja ohjeet toimitetaan Pull Requestina (PR) kyseiseen repositorioon.

## User Review Required

> [!IMPORTANT]
> Cloud Run Job tarvitsee suoritusaikana kaksi valtuutustietoa:
> 1. Järjestelmänvalvojan Google Workspace OAuth-tunnukset (`token.json`) rajapintojen lukemiseen.
> 2. GitHub Personal Access Tokenin (PAT) tai SSH-avaimen, jolla se voi kloonata ja työntää (push) auditointilokit takaisin `jaakkokorhonen/cep` -repositorioon.
> Nämä tiedot suositellaan vietäväksi suoritukseen Google Secret Managerin kautta.

## Proposed Changes

### [New Component] Cloud Run Job (`audit-run/`)

Luodaan uuteen PR-haaraan kansio `audit-run/`, johon luodaan seuraavat tiedostot:

#### 1. [NEW] `audit-run/main.py`
Python-skripti, joka suorittaa auditoinnin:
- Lataa Google Workspace OAuth -valtuustot ja alustaa API-asiakkaat.
- Hakee raakadatan (Directory API, Domains, OrgUnits, Groups Settings, Vault, Chrome Policy ja Access Context Manager).
- Kloonaa `jaakkokorhonen/cep` -repositorion, tallentaa JSON-raakadatan `audit-log/` -kansioon.
- Commitoi ja pushaa auditointilokit takaisin päähaaraan.

#### 2. [NEW] `audit-run/Dockerfile`
Docker-määritelmä Cloud Run Jobin ajamiseen:
- Käyttää Python-pohjakuvaa.
- Asentaa `git`, `openssh-client` ja vaadittavat kirjastot (`google-api-python-client`, `google-auth` jne.).

#### 3. [NEW] `audit-run/requirements.txt`
Riippuvuudet:
- `google-api-python-client`
- `google-auth-oauthlib`
- `GitPython` (git-toimintojen helpompaan hallintaan Pythonissa)

#### 4. [NEW] `audit-run/README.md`
Käyttöohjeet ja asennusvaiheet:
- Docker-kuvan rakentaminen (Artifact Registry).
- Cloud Run Jobin luonti ja konfigurointi (ympäristömuuttujat ja Secret Manager).
- Työn suorittaminen (manuaalinen käynnistys).

## Verification Plan

### Automated Tests
- Testataan `main.py`-skriptin suoritus ja virheettömyys ilman git-pushia paikallisesti.

### Manual Verification
- Luodaan Pull Request ja annetaan käyttäjälle linkki PR:n tarkasteluun GitHubissa.
