# Falko Device Onboarding

Tämä repositorio sisältää työkalut ja asetukset Falkon työasemien liittämiseksi pilvihallintaan.

## Chrome Browser Cloud Management (CBCM) -rekisteröinti

Voit rekisteröidä macOS-työaseman Google Workspacen Chrome-pilvihallintaan kahdella eri tavalla:

### Vaihtoehto A: macOS Configuration Profile (Suositeltu)
1. Lataa tästä repositoriosta tiedosto `ChromeEnrollment.mobileconfig`.
2. Kaksoisklikkaa ladattua tiedostoa macOS:ssä.
3. Avaa **System Settings** -> **Privacy & Security** -> **Profiles**.
4. Asenna *Chrome Browser Cloud Management Enrollment* -profiili.
5. Käynnistä Chrome uudelleen (`Cmd + Q`).

### Vaihtoehto B: Komentarivi (Vain testikäyttöön)
Suorita seuraava komento terminaalissa asettaaksesi Enrollment Tokenin nykyiselle käyttäjälle:
```bash
defaults write com.google.Chrome CloudManagementEnrollmentToken "ca5a2a50-1653-4d1e-8610-7ed12ce3b365"
```
Käynnistä sen jälkeen Chrome uudelleen:
```bash
killall "Google Chrome" && open -a "Google Chrome" "chrome://policy"
```