# AI Parking by SkyCom

Experimentálna lokálna integrácia parkovania pre Home Assistant, v0.5.1.

## Inštalácia na HA OS

1. Pridaj tento repozitár ako vlastnú integráciu v HACS/Marketplace a stiahni vetvu main (alebo rozbaľ ZIP z CI do `/config/custom_components/skycom_ai_parking/`).
2. V Nastavenia > Aplikácie (Doplnky) > Obchod > Repozitáre pridaj `https://github.com/SkyCom-s-r-o/ha-ai-parking`. Nainštaluj a spusti **SkyCom AI Parking Inference**, zapni štart po reštarte. Prvá inštalácia vyžaduje internet na stiahnutie modelov a knižníc.
3. Reštartuj HA, pridaj AI Parking by SkyCom v Zariadeniach a službách a otvor panel v bočnom menu administrátora.
4. Vyber kameru s plným rozlíšením snímok, nastav ROI a privátne masky a ulož konfiguráciu. Prípadne vyber detekčný senzor.
5. Integrácia automaticky skúša adresy lokálneho aj repozitárového doplnku. Pre inú dôveryhodnú službu nastav `inference_url`. Voliteľný token nastav rovnako v doplnku aj integrácii. Port 8099 nevystavuj do internetu ani LAN.
6. V nastaveniach môžeš upraviť intervaly snímkovania. Predvolené hodnoty: prázdne bez triggera 3 s, s triggerom 15 s, obsadené 15 s, potvrdenie 2 s. Pri preťažení kamery ich predĺž.
7. Pre Lovelace kartu pridaj JavaScript modul `/skycom_ai_parking_static/parking.js` v zdrojoch dashboardu.

## Súkromie a prevádzka

Predvolený režim je lokálny, bez GPT poplatkov. Externé AI vyžaduje výslovné povolenie. História 90 dní, fotografie 30 dní (predvolene vypnuté). Neznáma EČV zostane neznáma; vypnutie detekčného senzora neznamená odchod.

Na jednej reálnej inštalácii bola hlásená úspešná lokálna detekcia vozidla a prázdneho parkoviska. Čítanie EČV naostro a kompletná relácia ešte nie sú overené. [Známe obmedzenia](docs/VALIDATION.md).

## Ukážkový dashboard

[Anonymizovaný dashboard s tromi pohľadmi](examples/README.md) obsahuje živú kameru, históriu a diagnostiku. Návod na import je v priečinku `examples/`.

## Zachytávanie príchodu

[Konfigurácia OCR zóny, RTSP a časovania](docs/ARRIVAL_CAPTURE.md) a [ukážková notifikačná automatizácia](examples/arrival-notification.yaml).

## AI provideri

[Konfigurácia, limity, súkromie a ceny](docs/AI_PROVIDERS.md). Aktualizuj inference doplnok na v0.4.0 pre automatické výrezy vozidiel. Existujúca stratégia sa zachová, kým manuálne nezvolíš Split.

## Spoločné aktualizácie

V AI Parking → Systém a aktualizácie nájdeš podrobný návod. Najprv manuálne nainštaluj oba komponenty v zhodnej verzii v0.5.0 alebo novšej. Ďalšie aktualizácie môže koordinovať integrácia. [Podrobnosti](docs/UNIFIED_UPDATES.md).

## AI Debug Lab

Zapni diagnostiku v záložke **AI Debug Lab**, potom stlač Analyzovať pri zaparkovanom vozidle. [Návod](docs/DEBUG_LAB.md).
