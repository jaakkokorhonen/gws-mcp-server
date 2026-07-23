# Falko Device Onboarding

Tämä repositorio sisältää työkalut ja asetukset Falkon työasemien liittämiseksi pilvihallintaan.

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
* **Directory API**: Käyttäjien ja ryhmien listaus (`admin_list_users`, `admin_list_groups`).
* **Groups Settings API**: Ryhmän asetusten haku (`admin_get_group_settings`).
* **License Manager API**: Käyttölisenssien listaus (`licensing_list_user_licenses`).
* **Vault API**: Vault-asioiden seuranta (`vault_list_matters`).
* **Cloud Identity API**: Laiterekisterin haku (`identity_list_devices`).

### Asennus ja käyttöönotto

1. Varmista, että olet aktivoinut tarvittavat API-rajapinnat Google Cloud Console -projektissasi (`falko-mdm`).
2. Määritä MCP-konfiguraatiotiedosto `mcp_config.json` asiakassovellukseesi (esim. Claude Desktop, Cursor tai Antigravity). Voit kopioida projektista löytyvän `mcp_config.json`-mallin.
3. Palvelin asennetaan ja alustetaan ensimmäisellä käynnistyskerralla suoritettavalla OAuth 2.0 User Flow -kirjautumisella. Valtuutusavaimet tallentuvat paikallisesti välimuistiin (`token.json`).