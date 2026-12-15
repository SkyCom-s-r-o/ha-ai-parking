# Spoločné aktualizácie / Unified updates

AI Parking 0.5.0 coordinates the HACS/Marketplace integration and Supervisor inference app; they remain separate installations. The new System panel includes a detailed SK/EN guide matching the Home Assistant frontend language.

## Prvé nastavenie

1. V HACS/Marketplace nainštaluj tagovanú verziu v0.5.0 integrácie z repozitára SkyCom-s-r-o/ha-ai-parking. V Nastavenia → Aplikácie aktualizuj SkyCom AI Parking Inference na 0.5.0. Reštartuj HA.
2. Prvá aktualizácia z 0.4.x je manuálna, pretože stará služba ešte neposkytuje protokol a verziu. Lokálnu kópiu add-onu treba aktualizovať manuálne alebo bezpečne migrovať na repozitárovú inštaláciu. Zachovaj token, RTSP konfiguráciu a databázu.
3. V AI Parking → Systém a aktualizácie vyber update entity oboch komponentov. Jediná dôveryhodná entita sa vyberie automaticky. Vypni samostatnú automatickú aktualizáciu add-onu. Pri viacerých inštaláciách musí vybraná entita zodpovedať skutočne používanej inference službe.
4. Over inference. Zobrazí sa verzia, protokol, identita add-onu, pripravenosť modelov, názov detektora a počet nakonfigurovaných RTSP streamov. Počet streamov nepotvrdzuje, že všetky kamery práve posielajú snímky; sleduj aj existujúcu diagnostiku kamier.
5. Keď obe entity ponúknu zhodnú stabilnú verziu, spusti spoločnú aktualizáciu. Úplná lokálna záloha HA je povinná. Obsahuje citlivé údaje vrátane nastavení; chráň prístup k úložisku záloh. Záloha vytvorená priamou službou Supervisoru nemusí používať rovnaké šifrovanie a retenciu ako plánované zálohy.
6. Po úspešnej aktualizácii integrácie potvrď reštart HA v paneli. Aktualizácia iba add-onu nevyžaduje reštart celého HA. Po štarte sa overia verzie a health endpoint; obnoví sa monitorovanie. Servisné okno sa eviduje ako medzera v pozorovaní.
7. Pri zlyhaní sa ďalší krok nespustí a monitorovanie ostane pozastavené. Skontroluj stav natívnych HA aktualizácií, dokonči chýbajúcu aktualizáciu alebo obnov zodpovedajúce komponenty zo zálohy. Použi Overiť po aktualizácii alebo Obnoviť monitorovanie po oprave. Automatický rollback sa nerobí.

Automatická aktualizácia je voliteľná, predvolene vypnutá. Kontroluje dostupnosť približne každých 15 minút, vyžaduje voľné a dostupné aktívne parkovacie miesta a zhodný cieľ. Reštart HA vždy potvrdzuje používateľ. Zálohy sa automaticky nemažú.

## Technical details

- Only registry entries matching the GitHub repository ID or exact release URL (HACS/Marketplace), and known Supervisor app slugs, are eligible. No arbitrary service targets can be supplied by the UI. A custom remote inference origin, ambiguous/missing entities, unsupported update services, unknown commit versions, prereleases and mismatched advertised versions block coordinated updates. The exact internal origin of the selected Supervisor app is accepted.
- Services: `hassio.backup_full` (blocking, confirmed backup ID), `update.install` (specific version only when supported), `homeassistant.restart` (explicit confirmation) and `hassio.app_restart` (legacy `addon_restart` fallback).
- Authenticated inference `/health` adds running version, protocol, slug, detector and stream count, with no credentials or RTSP URLs. Older health responses remain usable for legacy monitoring, but cannot authorize coordinated updates.
- The journal is saved in HA storage. Interrupted updates remain paused after restart; confirmed same-version healthy pairs can be recovered. Neither filesystem replacement nor a direct Supervisor token is needed.
- The coordinator is designed for HA OS/Supervisor and an actual versioned HACS/Marketplace installation. Manual installations without update entities, external inference servers and standalone native inference have manual update paths only. Never uninstall an existing local app merely to fix a missing update entity.
- Compatibility uses same stable release version plus protocol 1. Future protocol changes must provide a backwards-compatible health response or a documented migration.
- Coordinated updates cannot be atomic. Native HA update mechanisms can still operate outside the panel. Keep independent app auto-updates off.

## Release procedure

Integration manifest, integration VERSION, inference app config and inference server VERSION must match. A release checks this invariant, runs the test/package workflow and builds inference images for both supported architectures. The tagged GitHub release includes the integration ZIP; Supervisor builds its inference app using the same repository version. Main is not an immutable version source for Supervisor; the currently advertised version must match the integration release before the coordinator proceeds.

References: https://www.home-assistant.io/actions/update.install/ ; https://www.home-assistant.io/actions/hassio.backup_full/ ; https://www.home-assistant.io/actions/hassio.app_restart/ ; https://www.hacs.dev/docs/use/entities/update/ .
