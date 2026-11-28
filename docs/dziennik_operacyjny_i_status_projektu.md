# DZIENNIK OPERACYJNY I STATUS PROJEKTU: COOLNET-PY

## 1. Organizacja pracy i aktywny schemat
* **Rola prowadząca:** `/boss` (architekt systemu i koordynator).
* **Rola wykonawcza kodu:** `/programista` (zaktualizowana w Sesji 1 do modelu Trzech Pamięci; maks. 1 moduł + testy naraz, limit 150–250 linii kodu, bramka `ruff` + `pytest`).
* **Architektura dokumentacji:** Model „Trzech Pamięci + Zeszyty Tematyczne”:
  1. `docs/plan_ramowy.md` + aktywny `docs/zeszyt_XX_*.md` (czysta logika i fizyka, zero nazw funkcji/klas).
  2. `docs/mapa_kodu.md` (twarda dokumentacja wyłącznie ukończonego i przetestowanego kodu).
  3. `docs/status.md` (bieżący stan, rejestr decyzji ADR i następny krok).

---

## 2. Środowisko Użytkownika i stos technologiczny (POTWIERDZONE)
* **System operacyjny:** Windows 11 (terminal PowerShell w VS Code).
* **Katalog roboczy projektu:** `C:\Projekty\coolnet-py` (lokalne repozytorium Git zainicjowane poza OneDrive).
* **Środowisko uruchomieniowe:** `.venv` (`.\.venv\Scripts\Activate.ps1`), Python `3.14.7` (64-bit), Git `2.55.0.windows.3`.
* **Zainstalowane i zweryfikowane biblioteki:** `CoolProp 8.1.0`, `numpy 2.5.5`, `pydantic`, `networkx`, `pytest`, `ruff` (w `CoolProp 8.1.0` do odczytu ciśnienia maksymalnego obowiązuje mały klucz `"pmax"` z fallbackiem, a wyjątki łapane są jako `(ValueError, RuntimeError)` pod `ruff BLE001`).

---

## 3. Postęp kamieni milowych (wg `plan_ramowy.md`)
* `[~]` **Etap M1:** Fundament, Właściwości Czynnika i Pojedynczy Odcinek w CLI *(W TRAKCIE REALIZACJI)*
  * `[x]` Dokumentacja koncepcyjna Etapu M1: zatwierdzone i zapisane wszystkie 4 zeszyty (`zeszyt_01` – `zeszyt_04`).
  * `[x]` **Zadanie M1.1 (`units.py` + `test_units.py`):** dwukierunkowa konwersja jednostek SI, rozdział $T$ vs $\Delta T$ oraz $p_{\text{abs}}$ / $p_{\text{g}}$ vs $\Delta p$.
  * `[x]` **Zadanie M1.2 (`validation.py` + `test_validation.py`):** stałe fizyczne i jednoetapowa bramka walidacji wejścia SI.
  * `[x]` **Zadanie M1.3 (`thermo.py` + `test_thermo.py`):** właściwości czynników chłodniczych (`CoolProp`), poślizg zeotropowy (*glide*), stany nadkrytyczne, ochrona linii nasycenia ($0.02\text{ K}$) i buforowanie pamięciowe.
  * `[x]` **Zadanie M1.4 (`secondary_fluids.py` + `test_secondary_fluids.py`):** woda czysta i wodne roztwory glikoli `MEG`/`MPG` ($w_g \in (0, 0.60]$), kontrola zamarzania i wrzenia (prawo Raoulta), konwersja $\phi_g \to w_g$, bilans mocy na strumień masy i bufor sesji (`ruff check .` czyste, 105 testów `pytest` na zielono).
  * `[ ]` **Zadanie M1.5:** tryb tablicowy właściwości offline z interpolacją bez ekstrapolacji (Zeszyt 02, Moduł 2.5).
  * `[ ]` **Zadania M1.6+:** katalogi rur, materiałów i armatury (Zeszyt 03), silnik hydrauliki odcinka (Zeszyt 04) oraz interfejs CLI odcinka.
* `[ ]` **Etap M2:** Specyfika Chłodnicza, Diagnostyka Inżynierska i Dwufaza
* `[ ]` **Etap M3:** Sieci Rozgałęzione, Solver Strefowy i Plik Projektu
* `[ ]` **Etap M4:** Aplikacja Okienkowa i Interaktywne Płótno Schematu
* `[ ]` **Etap M5:** Raportowanie, Zestawienia Materiałowe, Kalibracja i Dystrybucja

**Aktywny Zeszyt Tematyczny na start kolejnej sesji:** `docs/zeszyt_02_termodynamika_czynnikow.md` (dokończenie Modułu 2.5 — Zadanie M1.5, a następnie przejście do `docs/zeszyt_03_katalogi_rur_i_armatury.md`).

---

## 4. Rejestr Decyzji Architektonicznych (ADR — nie odwracać bez zgody Użytkownika)
* **ADR-001 (Separacja logiki od detali kodu):** Plany i Zeszyty Tematyczne nie zawierają żadnych nazw funkcji, klas ani struktur kodu. Decyzje o nazewnictwie w kodzie zapadają tuż przed zleceniem dla Programisty i trafiają do `mapa_kodu.md` po przejściu testów.
* **ADR-002 (Ochrona kontekstu przez Zeszyty Tematyczne):** Szczegółowe rozbicie koncepcyjne realizowane jest w 8 osobnych Zeszytach Tematycznych (`Z01`–`Z08`). Do bieżącej rozmowy załączany jest tylko aktualnie realizowany zeszyt.
* **ADR-003 (Korekta zakresu Etapu M1):** Odczyt właściwości czynników oraz katalog rur i armatury wchodzą już do Etapu M1, tak aby kalkulator pojedynczego odcinka w CLI liczył realne czynniki i rury.
* **ADR-004 (Niezależne strefy ciśnienia przed pełnym obiegiem):** Silnik sieciowy liczy niezależne strefy rurociągowe (ssawna, tłoczna, cieczowa, skropliny) przy zadanych warunkach brzegowych.
* **ADR-005 (Samowystarczalność projektu i dwuwarstwowy katalog):** Baza fabryczna rur/armatury jest oddzielona od elementów użytkownika, a każdy projekt kopiuje pełne parametry fizyczne użytych elementów (*snapshot*) do własnego pliku.
* **ADR-006 (Jednostki metryczne w wersji bazowej):** Przelicznik jednostek obsługuje na start wyłącznie układ SI oraz metryczne jednostki warsztatowe (`bar(a)`, `bar(g)`, `°C`, `mm`, `kg/h`, `m3/h`, `kW` itd., z domyślnym $p_{\text{atm}} = 101\,325\text{ Pa}$). Calowe rury chłodnicze miedziane posiadają w katalogu handlową etykietę calową, lecz wewnętrznie operują na wymiarach w metrach.
* **ADR-007 (Woda i glikole włączone do M1, bez solanek):** Zakres płynów w Etapie M1 obejmuje czynniki chłodnicze (jednorodne, mieszaniny, transkrytyczny $\text{CO}_2$) oraz wodę i wodne roztwory glikolu etylenowego i propylenowego. Solanki solne odłożono poza wersję bazową.
* **ADR-008 (Izolacja katalogu projektu od chmury OneDrive):** Repozytorium i `.venv` utrzymywane są w `C:\Projekty\coolnet-py`, aby uniknąć blokad plików podczas testów i operacji Git na Windows 11.

---

## 5. NASTĘPNY KROK (Instrukcja startowa dla roli `boss` w kolejnej sesji)
Po wywołaniu roli `/boss` z załączonymi plikami (`plan_ramowy.md`, `mapa_kodu.md`, `status.md` oraz `zeszyt_02_termodynamika_czynnikow.md`):
1. Potwierdź w 2–3 zdaniach przejęcie stanu projektu po ukończeniu Zadania M1.4 (105 testów na zielono).
2. Od razu wystaw samowystarczalne **`ZLECENIE DLA PROGRAMISTY` — Zadanie M1.5: Tryb tablicowy właściwości offline (`src/coolnet/core/offline_tables.py` + `tests/test_offline_tables.py`)** realizujące **Moduł 2.5** z `zeszyt_02_termodynamika_czynnikow.md`:
   * stabelaryzowane karty właściwości w jednostkach SI (krzywa nasycenia 1D po ciśnieniu $p$ z interpolacją odcinkami monotoniczną oraz obszar jednofazowy 2D z interpolacją dwuliniową na siatce $(p, \Delta T_{\text{względem nasycenia}})$),
   * pełna zgodność kontraktu wyjściowego z `SaturationStateSI` / `FluidStateSI` z `thermo.py` (lub dedykowana serializowalna struktura do *snapshotu* projektu),
   * twardy zakaz ekstrapolacji poza granice tablicy oraz test błędu interpolacji $\le 0.2\%$.
3. Po zamknięciu M1.5 (koniec Zeszytu 02) przejdź do **`docs/zeszyt_03_katalogi_rur_i_armatury.md`** (Zadanie M1.6).

---

## 6. Historia sesji
* **Sesja 0 – 0.5:** Wybór stosu technologicznego i wdrożenie architektury „Trzech Pamięci + Zeszyty Tematyczne”.
* **Sesja 1:** Weryfikacja środowiska Windows 11 + Python 3.14.7 + `CoolProp 8.1.0`, przeniesienie projektu do `C:\Projekty\coolnet-py`, opracowanie i zatwierdzenie kompletu Zeszytów 01–04 dla Etapu M1, przeprogramowanie roli `/programista` oraz pełne wdrożenie i przetestowanie Zadań M1.1 (`units.py`), M1.2 (`validation.py`) i M1.3 (`thermo.py`).
* **Sesja 2:** Wdrożenie, poprawka brzegowa dyskretyzacji `round(t_k, 4)` na granicy krzepnięcia `MPG` oraz pełne przetestowanie Zadania M1.4 (`secondary_fluids.py` + `test_secondary_fluids.py`; `ruff check .` czyste, 105 testów na zielono).