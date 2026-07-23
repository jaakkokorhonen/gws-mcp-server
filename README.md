# Falko Device Onboarding

Tämä repositorio sisältää työkalut ja asetukset Falkon työasemien liittämiseksi pilvihallintaan.

## Google Workspace Admin MCP -palvelin

Repositoriossa on myös mukautettu Model Context Protocol -palvelin Google Workspace -hallinnollisiin API-kutsuihin. Nykyinen toteutus on paikallisesti ajettava MCP-serveri, joka käyttää yhden käyttäjän OAuth 2.0 user flow -kirjautumista ja tallentaa tokenin paikalliseen `token.json`-tiedostoon.

## Cloud Run -design monelle adminille

Jos tämä nostetaan Cloud Runiin, tavoitemalli muuttuu. Tässä käyttötapauksessa eri admineilla on eri Google Workspace -oikeudet, joten MCP-session pitää käyttää aina sen adminin omaa OAuth-tokenia, joka kutsun teki.

### Miksi ei yksi shared credential

Yksi yhteinen service account tai jaettu admin-token olisi ongelmallinen kahdesta syystä:

1. Valtuuksien erottelu rikkoutuu.
2. Auditointi heikkenee.

Siksi oikea malli on per-admin credential resolution.

### Tavoitearkkitehtuuri

- tunnista kutsuja pyynnöstä
- hae kutsujan oma OAuth token Secret Managerista
- tee API-kutsu kutsujan omilla oikeuksilla
- kirjaa tool-kutsu Cloud Loggingiin

### Secret Manager -malli

Jokaiselle adminille tallennetaan oma OAuth token omana salaisuutenaan, esimerkiksi `gws-token-{caller_sub}`. Kun token refreshataan, uusi arvo kirjoitetaan uutena secret-versiona.

### Auditointi

Jokaisesta tool-kutsusta tulee kirjata vähintään:

- timestamp
- caller_sub
- caller_email
- tool_name
- redaktoidut parametrit
- onnistuminen tai virhe

### Nykytila vs tavoitetila

| Osa | Nykytila | Tavoitetila Cloud Runissa |
|---|---|---|
| Auth flow | Local OAuth browser flow | Per-admin stored OAuth token |
| Credential storage | `token.json` paikallisesti | Secret Manager, yksi secret per admin |
| Authorization model | Yksi aktiivinen käyttäjä per prosessi | Jokainen kutsu käyttää oman adminin tokenia |
| Audit trail | Epäsuora | caller_sub + caller_email + tool audit log |
| Runtime | Paikallinen MCP | Cloud Run HTTP/SSE MCP |
