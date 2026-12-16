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


## OCR Pipeline Fix (v0.5.2)

- Manual and periodic OCR use the orange OCR polygon; if unset, the green parking ROI is used. Vehicle detection and vehicle classification continue to use the parking ROI. Start with a narrow OCR area covering the plate during approach and parking.
- AI & costs and individual camera profiles expose plate crop padding (0–0.5 per side, default 0.30) and minimum width (0–1024 px, default 600; 0 disables enlargement). Lanczos resampling is deterministic and cannot recreate missing characters. The crop is bounded to 1024 × 512 pixels and uses the masked source.
- Common single-plate strings with spaces/hyphens are normalized. Question marks, unrelated prose, trailing punctuation and multiple candidates are rejected. Two independent observations are still required.
- The inference add-on has an optional `plate_tiling` switch, off by default. It runs up to four overlapping local tiles only after the direct pass finds no plate on a wide OCR zone; increases local CPU usage. Tiled results are remapped to OCR ROI coordinates. Different detections or conflicting plate text are ambiguous, not independent evidence.
- RTSP diagnostics show RAM frame count, tiling setting, native macroblock/CABAC/NAL and other stderr counts and last occurrence. These are process-wide messages, not per-stream counts or damaged frame counts. Raw native stderr is replaced by categorized, rate-limited log lines; Python errors remain in the log. Counters reset on add-on restart.
- For a local app installed under `/local_apps`, copy the inference files from the exact published tag into the existing app directory after backup, preserve the options, reload Supervisor's store and then use the coordinator. A stale local source now has its own status message and local install confirmation can wait up to 20 minutes. The system never downloads or overwrites local app files automatically.

Test on your own camera before enabling optional tiling permanently; real OCR accuracy and decoder behavior depend on the stream and image quality.
