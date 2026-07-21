#!/bin/bash

# Falko Chrome CBCM Onboarding Script
# Tämä skripti asettaa Chrome Cloud Management tokenin ja käynnistää profiilin asennuksen.

TOKEN="ca5a2a50-1653-4d1e-8610-7ed12ce3b365"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROFILE_FILE="ChromeEnrollment.mobileconfig"

echo "=== Falko Chrome Onboarding ==="

# 1. Kirjoitetaan käyttäjäkohtainen token
echo "Asetetaan käyttäjäkohtainen token..."
defaults write com.google.Chrome CloudManagementEnrollmentToken "$TOKEN"

# 2. Avataan järjestelmäprofiili asennettavaksi jos se löytyy samasta kansiosta
if [ -f "$SCRIPT_DIR/$PROFILE_FILE" ]; then
    echo "Avataan järjestelmäprofiili ($PROFILE_FILE)..."
    open "$SCRIPT_DIR/$PROFILE_FILE"
    echo "HUOM: Mene kohtaan Järjestelmäasetukset -> Tietosuoja ja suojaus -> Profiilit ja asenna profiili loppuun."
else
    echo "Varoitus: Profiilitiedostoa $PROFILE_FILE ei löytynyt samasta kansiosta."
    echo "Voit ladata sen osoitteesta https://github.com/jaakkokorhonen/falko-device-onboarding"
fi

# 3. Pyydetään käyttäjää käynnistämään Chrome uudelleen
echo "Käynnistetään Google Chrome uudelleen..."
killall "Google Chrome" 2>/dev/null || true
sleep 1
open -a "Google Chrome" "chrome://policy"

echo "Valmis! Tarkista Chromen tila avautuneelta chrome://policy -sivulta."
EOF
