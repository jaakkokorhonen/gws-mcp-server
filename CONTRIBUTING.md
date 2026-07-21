# Contributing — falko-device-onboarding

Kiitos kiinnostuksesta! Tämä dokumentti kuvaa käytännöt muutosten tekemiseen,
tiedostojen kommentointiin ja repositorion rakenteen ylläpitoon.

---

## Repositorion rakenne

```
falko-device-onboarding/
├── ChromeEnrollment.mobileconfig   # Apple Configuration Profile — Chrome-selaimen esiasennus
├── onboarding.sh                   # Onboarding-skripti (macOS, bash)
├── onboarding.command              # Sama skripti .command-päätteellä (Finder-tuplaklikkaus)
├── CONTRIBUTING.md                 # Tämä tiedosto
├── LICENSE
└── README.md
```

### Periaatteet

- **Yksi vastuu per tiedosto.** `onboarding.sh` hoitaa laitteen rekisteröinnin MDM-palvelimelle.
  `ChromeEnrollment.mobileconfig` hoitaa Chrome-profiilin asennuksen. Älä yhdistele näitä.
- **`onboarding.command` = `onboarding.sh` symbolilinkkeinä tai kopiota.**
  Tiedostot ovat identtiset — `.command`-pääte mahdollistaa skriptin ajamisen
  kaksoisklikkaamalla Finderissa ilman terminaalin avaamista.
- **Muutokset tehdään molempiin tiedostoihin.** Jos muutat `onboarding.sh`:ta,
  päivitä tai korvaa myös `onboarding.command` samalla sisällöllä.

---

## Koodin kommentointi

### Filosofia

> Kommentoi **miksi**, ei **mitä**. Shell-skripti kertoo mitä tapahtuu.
> Kommentti kertoo miksi kyseinen valinta on tehty.

```bash
# HUONO — selvää koodista
curl -X POST "$MDM_URL/checkin"  # lähetetään POST-pyyntö

# HYVÄ — selittää miksi
curl -X POST "$MDM_URL/checkin"
# MDM-protokolla edellyttää POST:ia Check-In-vaiheessa vaikka kyseessä on
# idempotent-operaatio — Apple MDM Protocol Reference s. 12
```

### Skriptin rakenne ja kommentointi

Pidä `onboarding.sh` järjestyksessä lohkoittain, jokainen lohko omalla otsikkokommentillaan:

```bash
#!/bin/bash
# falko-device-onboarding — onboarding.sh
# Rekisteröi macOS-laitteen Falko MDM -palvelimelle.
# Edellyttää: macOS 13+, curl, MDM_URL-ympäristömuuttuja asetettu.

set -euo pipefail   # epäonnistuminen pysäyttää skriptin; unbound-muuttujat virheinä

# ── 1. Ympäristön tarkistus ──────────────────────────────────────────────────
...

# ── 2. Laitteen tietojen keruu ───────────────────────────────────────────────
...

# ── 3. MDM Check-In ─────────────────────────────────────────────────────────
...

# ── 4. Profiilin asennus ────────────────────────────────────────────────────
...
```

### `.mobileconfig`-tiedostojen kommentointi

XML-kommentit suoraan oleellisten avainten yläpuolelle:

```xml
<!-- PayloadRemovalDisallowed: true = käyttäjä ei voi poistaa profiilia
     ilman MDM-komentoa. Tarvitaan hallittujen laitteiden politiikan noudattamiseksi. -->
<key>PayloadRemovalDisallowed</key>
<true/>
```

### TODO / FIXME -merkinnät

Käytä standardimuotoa niin että ne löytyvät hakemalla:

```bash
# TODO(jaakko): Lisää tuki DEP (Device Enrollment Program) -asennukselle
# FIXME: set -e rikkoutuu jos profilectl palauttaa exit 1 jo asennetusta profiilista
# NOTE: profiles-komento vaatii Full Disk Access -oikeudet MDM:n ulkopuolella
```

---

## Kehitysympäristö

Skriptit ajetaan macOS-koneella. Paikallinen testaus:

```bash
# 1. Kloonaa repo
git clone https://github.com/jaakkokorhonen/falko-device-onboarding
cd falko-device-onboarding

# 2. Aseta tarvittavat ympäristömuuttujat
export MDM_URL=https://falko-mdm-server-xxx-lm.a.run.app

# 3. Tarkista skriptin syntaksi ilman ajamista
bash -n onboarding.sh

# 4. Aja skripti (vaatii oikeat MDM-credentiaalit ja macOS-ympäristön)
bash onboarding.sh
```

> **Huom:** `.mobileconfig`-profiileja ei voi testata täysin ilman oikeaa macOS-laitetta.
> Profiilin validointi onnistuu avaamalla se System Settings → Privacy & Security → Profiles
> -näkymässä tai `profiles validate -p ChromeEnrollment.mobileconfig` -komennolla.

---

## Commit-käytännöt

Käytetään [Conventional Commits](https://www.conventionalcommits.org/) -muotoa:

| Tyyppi | Käyttö |
|---|---|
| `feat:` | Uusi toiminnallisuus tai uusi profiili |
| `fix:` | Bugikorjaus skriptissä tai profiilissa |
| `docs:` | Vain dokumentaatiomuutos |
| `refactor:` | Skriptin rakenne muuttuu, toiminta ei |
| `chore:` | Riippuvuuspäivitys, CI-konfiguraatio |
| `security:` | Tietoturvakorjaus |

Esimerkit:
```
feat: lisää Wi-Fi-profiilin asennus onboarding-skriptiin
fix: korjaa UDID-haku Apple Silicon -koneilla
docs: päivitä README uusilla asennusohjeilla
security: poista MDM_TOKEN tulostus debug-logeista
```

---

## Pull Request -käytäntö

1. Tee muutokset omaan feature-haaraan: `git checkout -b feat/oma-ominaisuus`
2. Varmista että `bash -n onboarding.sh` läpäisee (syntaksitarkistus)
3. Päivitä `README.md` jos lisäät ympäristömuuttujan tai muutat skriptin käyttöliittymää
4. Muista päivittää sekä `onboarding.sh` että `onboarding.command` samalla sisällöllä
5. Avaa PR `main`-haaraan — kuvaile muutoksen **miksi**, ei pelkästään mitä

---

## Tietoturvakäytännöt

- **Ei salaisuuksia koodissa.** MDM-URL, tokenit ja tunnukset ympäristömuuttujina
  tai erillisessä konfiguraatiotiedostossa jota ei commitoida.
- **Skriptit tarkistetaan ennen jakelua.** Käytä `shellcheck onboarding.sh`
  staattiseen analyysiin ennen PR:n avaamista.
- **Lokit ilman arkaluonteisia tietoja.** Älä loki koko UDID:tä tai käyttäjän
  sähköpostia selkokielisenä — käytä osittaista maskauksia: `${UDID:0:8}...`.
- **Profiilien allekirjoitus.** Tuotantoon jaettavat `.mobileconfig`-tiedostot
  tulee allekirjoittaa koodinallekirjoitussertifikaatilla ennen jakelua.
