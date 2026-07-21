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