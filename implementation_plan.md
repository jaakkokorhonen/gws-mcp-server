# Suunnitelma: audit-run -työkalun virheidenhallinta, kommentointi ja testaus

Tämä suunnitelma kuvaa `audit-run/main.py` -koodin kommentoinnin parantamisen, poikkeustilanteiden hallinnan (graceful exits) sekä unit- ja release-testien suunnittelun.

## Graceful Exits & Virheidenhallinta

Skripti käyttää seuraavia poistumiskoodeja (exit codes) ja virheidenhallintamekanismeja:
- **`0` (Success)**: Ajo suoritettiin virheettömästi (tiedot haettu ja tarvittaessa tallennettu GitHubiin, tai ei muutoksia).
- **`1` (Configuration Error)**: Ympäristömuuttujat (`OAUTH_TOKEN_JSON`) puuttuvat tai ovat virheellisiä. Työ keskeytetään heti.
- **`2` (Git Error)**: Git-kloonaus, commit tai push epäonnistui. Asetustiedot haettiin, mutta niitä ei saatu tallennettua.
- **Graceful Error Handling (Ohitus ja jatkaminen)**:
  - Yksittäisten Workspace-rajapintojen virheet (esim. jos asiakkaalla ei ole Vault-lisenssiä tai Access Context Manager -oikeuksia) kirjataan lokiin ja tallennetaan tulostiedostoon virhekuvauksena, mutta ajoa ei keskeytetä, jotta muut rajapintatiedot saadaan silti talteen.

## Testisuunnitelma

### 1. Yksikkötestit (Unit Tests)
Luodaan uusi testitiedosto `audit-run/test_main.py`, joka tukeutuu `unittest.mock`-kirjastoon:
- **Mock Google APIs**: Korvataan `googleapiclient.discovery.build` palauttamaan feikattuja vastauksia ja virheitä.
- **Mock Git**: Korvataan `git.Repo` estämään todelliset verkko- ja levyoperaatiot. Testataan, että `is_dirty()` havaitsee muutokset ja kutsuu `push()` oikein.
- **Token Validation**: Testataan, että puuttuva tai väärin muotoiltu `OAUTH_TOKEN_JSON` nostaa oikean poikkeuksen ja poistuu koodilla `1`.

### 2. Julkaisutestit (Release Tests / Integration Tests)
Määritetään automaattinen tai manuaalinen integraatiotesti:
- **Kuiva-ajo (Dry Run)**: Lisätään skriptiin tuki `--dry-run`-parametrille, joka hakee tiedot rajapinnoista ja tallentaa ne paikallisesti, mutta ei kloonaa tai pushaa mitään GitHubiin.
- **Testiympäristö (Sandbox execution)**: Ajo omalla testirepositoriolla varmistaen, että git-raportit päivittyvät oikein.

## Proposed Changes

### [Component] audit-run

#### [MODIFY] [main.py](file:///Users/jaakkokorhonen/Documents/falko.fi/audit-run/main.py)
- Lisätään perusteelliset kommentit koodiriveille.
- Parannetaan poistumiskoodien käyttöä.
- Lisätään `--dry-run` -tuki.

#### [NEW] [test_main.py](file:///Users/jaakkokorhonen/Documents/falko.fi/audit-run/test_main.py)
- Luodaan yksikkötestit kattamaan edellä mainitut skenaariot.
