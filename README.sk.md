# AI Parking by SkyCom

Verzia 0.1.1 oddeľuje konfiguračný tok od natívnych AI knižníc. Panel sa môže načítať aj bez ONNX/FastALPR. Bez funkčného detektora zostáva obsadenosť neznáma; nevznikajú fiktívne relácie.

Experimentálna lokálna integrácia parkovania pre Home Assistant. Zatiaľ nie je overená na reálnej inštalácii HA.

## Inštalácia
1. Pridaj repozitár ako vlastnú integráciu v HACS/Marketplace, alebo rozbaľ ZIP z CI do `/config/custom_components/skycom_ai_parking/`.
2. Reštartuj HA a pridaj integráciu AI Parking by SkyCom v Nastaveniach.
3. Nainštaluj overený model YOLOX-Nano podľa docs/MODELS.md.
4. Otvor AI Parking v bočnom menu administrátora, nastav kameru, polygón parkoviska a privátne masky a ulož konfiguráciu (monitorovanie je dovtedy vypnuté). Ďalšie miesta pridáš v paneli.
5. Predvolený režim je lokálny. OpenAI povoľ iba vtedy, keď chceš odosielať maskované snímky do cloudu.
6. Pre Lovelace kartu pridaj JavaScript modul `/skycom_ai_parking_static/parking.js` v nastaveniach zdrojov dashboardu.

História 90 dní, fotografie 30 dní (predvolene vypnuté). Neznáma EČV zostane neznáma. Vypnutie detekčného senzora neznamená odchod. Podrobnosti o rizikách a nedokončených funkciách sú v docs/VALIDATION.md.
