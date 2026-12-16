# AI Debug Lab (0.5.1)

1. Aktualizuj integráciu aj inference add-on na rovnakú verziu.
2. V AI Parking → AI Debug Lab zapni diagnostiku a ulož. Predvolené uchovávanie je 24 hodín, rozsah 1–168 hodín. Diagnostika je predvolene vypnutá a nezachytáva staré odpovede.
3. V Prehľade stlač Analyzovať pri aktuálne zaparkovanom vozidle alebo počkaj na nový príchod. V Debug Lab obnov zoznam a vyber záznam typu plate alebo vehicle. Zobrazí sa presná odoslaná snímka (JPEG), prompt, text odpovede modelu, dôvod validácie, tokeny, latencia, odhad nákladov. Lokálne OCR záznamy obsahujú maskovanú ROI a detekčný obdĺžnik. Nejde o nemaskovaný originál.
4. Výsledok parsed znamená platný formát, nie potvrdenie správnosti. Platná EČV stále vyžaduje nezávislé dôkazy. Prísny validátor v tejto verzii nemeníme, aby sme vedeli vyhodnotiť reálnu príčinu zamietnutia.
5. Export JSON obsahuje obrázok v base64 a metadáta, nie API kľúče ani HTTP hlavičky. Môže obsahovať EČV a citlivý obraz; nezverejňuj ho bez anonymizácie.
6. Zopakovať analýzu odošle presný uložený JPEG do aktuálne nakonfigurovaného providera pre danú úlohu, prípadne záložného providera. Používa aktuálny prompt, nie pôvodné historické parametre. Každý test je manuálny, započítava sa do rozpočtu a nemení parkovaciu históriu.
7. RTSP: Načítať stav streamov zobrazí rozlíšenie dekódovaného obrazu, nastavenú frekvenciu vzorkovania, čas poslednej snímky a posledných 50 udalostí streamu. Chyby dekódovania, ktoré OpenCV interne opraví, nemusia byť evidované ako neúspešné čítanie. Udalosti streamu sú v RAM add-onu od jeho štartu.
8. Vypnutie diagnostiky alebo Vymazať diagnostiku odstráni záznamy z aktívnej DB. Max. 200 záznamov a 32 MiB logického obsahu (nie fyzická veľkosť SQLite súboru). Diagnostika je nezávislá od nastavenia archivácie parkovacích fotografií. Staré zálohy HA a exporty môžu stále obsahovať záznamy.

Only administrators can access diagnostic data. No automatic replay, extra automatic cloud calls, or change to plate acceptance. Raw model output is limited to 8192 characters and configured secrets are redacted; the full HTTP response is not retained. The local inference stream status endpoint requires its configured bearer token. No live camera test or real provider call is part of CI.
