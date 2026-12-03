# Status projektu CoolNet-Py

## 1. Cel, faza projektu i rygory architektoniczne
- **Aktualny etap:** **Zamknieta Faza 1 (`v0.9.0-clean`, Zeszyt 10, `734 passed`)** — gotowosc do startu Fazy 2 (`v0.10.0-core`, Zeszyt 11).
- **Cel glowny (Fazy 1-3 -> `v1.0.0`):** Czyste, spojne narzedzie do obliczen termodynamicznych i kinetycznych rur oraz sieci z czynnikami chlodniczymi, woda i glikolami — z automatycznym doborem srednic, ustrukturyzowanym systemem alarmow, przeprojektowanym po burzy mozgow GUI 2D i podgladem wlasnosci czynnikow.
- **Zelazne zasady wykonawcze:**
  - **Miekka wskazowka rozmiaru pliku:** orientacyjnie ~200-400 linii kodu (bez sztucznego dzielenia spojnych modulow; twardy limit dotyczy wylacznie `ruff E501 <= 100`).
  - **Headless-First + SI:** cala fizyka, hydraulika, auto-dobor, diagnostyka i eksporty danych w czystym Pythonie bez importow `tkinter`; zakaz odwrotnej zaleznosci `project/ -> ui/`.
  - **Dyscyplina zakresu faz:** zakaz wciagania funkcji z Fazy 4 (izolacja, normy, BOM/OPEX, eksport DXF) podczas realizacji Faz 1-3; podklad architektoniczny PDF/PNG z kalibracja i miarka zostaje w czystej bazie.
  - **Minimalizm w kodzie + Tryb Telegraf:** zero docstringow w nowych `.py`/testach, zero komentarzy w skryptach PowerShell, czysty ASCII w `.py`, konwencja ASCII-PL w UI, scalone wycinki startowe + transakcyjny `Stage-Patch`/`Commit-Patches`.

## 2. Srodowisko i bramka jakosci
- **Repozytorium:** `crocens88/coolnet-py` (`main`, Trunk-Based Development).
- **Pelna bramka:** `.\scripts\check.ps1` (`ruff check .` + `pytest -q -n 4 --dist worksteal` + `python .\tools\sync_map.py --check`).
- **Mapa kodu AST:** `python .\tools\sync_map.py` -> `docs/mapa_kodu.md`.
- **Higiena kontekstu do nowych czatow `/boss`:** zalaczaj `docs/status.md`, `docs/mapa_kodu.md` oraz `docs/plan_ramowy.md` (lub aktywny `docs/zeszyt_XX_*.md`).

## 3. Postep kamieni milowych i plan 4 Faz

### [ARCHIVED / DONE] Epoka prototypowa (`v0.1` -> `v0.8.0-alpha`, `766 passed`)
- **[DONE] Zeszyty 01-09:** pelny silnik fizyczny (jednostki SI, termodynamika, zeotropy, glikole, katalogi, hydraulika 1-fazowa i 2-fazowa, kryteria chlodnicze, solver sieci drzewiastych, auto-dobor) oraz prototypowe rozszerzenia (izolacja, EN 378/F-gaz/PED, BOM/OPEX, podklad PDF/PNG).
- **[ARCHIVE TAG]** Stan przed cieciem zamrozony w Git jako `v0.8.0-alpha` (baza referencyjna dla przyszlej Fazy 4).

### [IN PROGRESS] Nowy cykl rozwojowy (4 Fazy wg `docs/plan_ramowy.md`)
1. **[DONE] Faza 1 — Ciecie balastu i czysta baza (`v0.9.0-clean`, `docs/zeszyt_10_ciecie_balastu.md`, `734 passed`):** odciecie izolacji, norm i BOM/OPEX, zachowanie podkladu PDF/PNG z kalibracja i miarka oraz recznego `ambient_heat_w`, cicha migracja projektu `v0..v2 -> v3`, usuniecie plotna v1 i redukcja UI do 3 zakladek (`network`, `quick_pipe`, `fluid`).
2. **[NEXT] Faza 2 — Maksymalny, spojny rdzen termodynamiczno-kinetyczny (`v0.10.0-core`, Zeszyt 11):** powiazanie stref w ramach jednego obiegu, wzmocniony auto-dobor z uzasadnieniem odrzucen, dobor armatury koncowej (Kv, dyspozycyjne dp), ustrukturyzowany model diagnostyki/alarmow oraz pakiet walidacji krzyzowej.
3. **[TODO] Faza 3 — Burza mozgow UX i czysty interfejs graficzny (`v1.0.0`, Zeszyt 12):** obowiazkowa sesja projektowa UX przed kodowaniem; dopracowane plotno 2D, podglad czynnikow, przeprojektowany dolny panel alarmow, zapis/odczyt/eksporty.
4. **[TODO] Faza 4 — Modulowe dokladanie rozszerzen (`v1.1+`, Zeszyty 13+):** pojedyncze wpinanie funkcji na czysty rdzen (priorytet 1: izolacja cieplna i punkt rosy; dalej: normy EN 378/F-gaz/PED, podklad CAD + DXF, BOM/OPEX, wykres log(p)-h i `.exe`).

## 4. Rejestr funkcji odcietych / odlozonych na Faze 4 i drobnych usterek
1. **[PHASE 4.1 — priorytet pierwszy]** Izolacja cieplna i punkt rosy (kod referencyjny na tagu `v0.8.0-alpha`).
2. **[PHASE 4.2]** Zgodnosc normowa EN 378 / F-gaz UE 2024/573 / PED (kod referencyjny na tagu `v0.8.0-alpha`).
3. **[PHASE 4.3]** Integracja CAD podkladu (automatyczna dlugosc z geometrii 2D + pionow dz) oraz wielowarstwowy eksport `.DXF` (sam podklad PNG/JPG/PDF z kalibracja i miarka zostaje w bazie `v0.9.0-clean`).
4. **[PHASE 4.4]** Zestawienia BOM, cenniki i analiza OPEX/SPBT.
5. **[PHASE 4.5]** Wykres log(p)-h, modelowanie sprezarek oraz dystrybucja standalone `CoolNet.exe`.
6. **[PARKED — opcjonalne]** Propozycje mikro-optymalizacji `ADR-perf-1..3` (cache termodynamiki, odcinanie par `double_riser`, `canvas.move`).
7. **[TECH-DEBT / QA]** `scripts/llm_log.ps1:76` uzywa `Test-Path $full` bez `-PathType Leaf` (przekazanie katalogu w `-Files` rzuca `UnauthorizedAccessException` — do poprawy przy najblizszej aktualizacji skryptow u `/tester`).

## 5. Rejestr decyzji architektonicznych (ADR)
- **ADR-A1..A4 (historyczne `v0.5`-`v0.8.0-alpha`):** ustanowienie architektury Headless-First + SI, schematu projektu z migracjami, rownoleglej bramki `pytest-xdist` oraz modulu auto-doboru sieci w czystym `core/`.
- **ADR-RESET-01:** Swiadomy reset porzadkowy po `v0.8.0-alpha` na rzecz 4-fazowego planu. Zachowujemy sprawdzony rdzen termodynamiczno-kinetyczny (`core/` + `catalog/`), odchudzamy `project/`, a docelowe `ui/` projektujemy od nowa w Fazie 3 po wspolnej burzy mozgow. Odciete moduly pozostaja pod tagiem `v0.8.0-alpha`.
- **ADR-RESET-02 (Zeszyt 10):** Decyzje zakresowe Fazy 1: (1) podklad architektoniczny PNG/JPG/PDF z kalibracja 2-punktowa i miarka oraz `Pillow`/`pypdfium2` zostaja w `v0.9.0-clean`; (2) na odcinku zostaje reczne `ambient_heat_w` (`0.0 W` domyslnie); (3) migracja `v0..v2 -> v3` jest cicha; (4) powloka UI to 3 moduly (`network`, `quick_pipe`, `fluid`).
- **ADR-PROC-01 (audyt Boss -> Programista):** Boss pobiera najpierw scalone wycinki (`Get-MergedSlices`) do siebie, a nastepnie wystawia samowystarczalne zlecenia z wbudowanymi wycinkami i niezmiennikami walidacji; Programista stosuje transakcyjny `Stage-Patch`/`Commit-Patches` z `try/catch -> Set-Clipboard` oraz `ruff check --select I001 --fix`.

## 6. Dokladny nastepny krok
- **Zamkniety kamien milowy:** Faza 1 / Zeszyt 10 (`v0.9.0-clean`) odebrana przez `/tester` (`ruff=0`, `734 passed in 42.17s`, `sync_map=0`), zatwierdzona i otagowana na `main`.
- **Nastepny krok (nowy czat `/boss`):** Rozpoczecie Fazy 2 (`v0.10.0-core`) — opracowanie koncepcyjnego `docs/zeszyt_11_rdzen_v10.md` (matryca Czarnej Skrzynki) oraz podzial Fazy 2 na sesje i kroki wykonawcze.
- **Pliki do zalaczenia w nowym czacie `/boss`:** `docs/status.md`, `docs/mapa_kodu.md`, `docs/plan_ramowy.md`.
