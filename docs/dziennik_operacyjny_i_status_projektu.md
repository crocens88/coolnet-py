# DZIENNIK OPERACYJNY I STATUS PROJEKTU: COOLNET-PY

## 1. Organizacja pracy i aktywny schemat
* **Rola prowadząca:** `/boss` (architekt systemu i koordynator).
* **Rola wykonawcza kodu:** `/programista` (model Trzech Pamięci; maks. 1 moduł + testy naraz, limit 150–250 linii kodu, bramka `ruff` + `pytest`, komendy PowerShell tworzące katalogi/pliki i otwierające je w VS Code).
* **Architektura dokumentacji:** Model „Trzech Pamięci + Zeszyty Tematyczne”:
  1. `docs/plan_ramowy.md` + aktywny `docs/zeszyt_XX_*.md` (czysta logika i fizyka, zero nazw funkcji/klas).
  2. `docs/mapa_kodu.md` (twarda dokumentacja wyłącznie ukończonego i przetestowanego kodu).
  3. `docs/status.md` (bieżący stan, rejestr decyzji ADR i następny krok).

---

## 2. Środowisko Użytkownika i stos technologiczny (POTWIERDZONE)
* **System operacyjny:** Windows 11 (terminal PowerShell w VS Code).
* **Katalog roboczy projektu:** `C:\Projekty\coolnet-py` (lokalne repozytorium Git zsynchronizowane z GitHub `origin/main`, poza OneDrive).
* **Środowisko uruchomieniowe:** `.venv` (`.\.venv\Scripts\Activate.ps1`), Python `3.14.7` (64-bit), Git `2.55.0.windows.3`.
* **Zainstalowane i zweryfikowane biblioteki:** `CoolProp 8.1.0`, `numpy 2.5.5`, `pydantic`, `networkx`, `pytest`, `ruff` (w `CoolProp 8.1.0` do odczytu ciśnienia maksymalnego obowiązuje mały klucz `"pmax"` z fallbackiem, a wyjątki łapane są konkretnymi typami pod `ruff BLE001`).

---

## 3. Postęp kamieni milowych (wg `plan_ramowy.md`)
* `[~]` **Etap M1:** Fundament, Właściwości Czynnika i Pojedynczy Odcinek w CLI *(W TRAKCIE REALIZACJI)*
  * `[x]` Dokumentacja koncepcyjna Etapu M1: zatwierdzone i zapisane wszystkie 4 zeszyty (`zeszyt_01` – `zeszyt_04`).
  * `[x]` **Zadanie M1.1 (`core/units.py` + `test_units.py`):** dwukierunkowa konwersja jednostek SI, rozdział $T$ vs $\Delta T$ oraz $p_{\text{abs}}$ / $p_{\text{g}}$ vs $\Delta p$ *(Zeszyt 01)*.
  * `[x]` **Zadanie M1.2 (`core/validation.py` + `test_validation.py`):** stałe fizyczne i jednoetapowa bramka walidacji wejścia SI *(Zeszyt 01 ukończony)*.
  * `[x]` **Zadanie M1.3 (`core/thermo.py` + `test_thermo.py`):** właściwości czynników chłodniczych (`CoolProp`), poślizg zeotropowy (*glide*), stany nadkrytyczne, ochrona linii nasycenia ($0.02\text{ K}$) i buforowanie pamięciowe *(Zeszyt 02)*.
  * `[x]` **Zadanie M1.4 (`core/secondary_fluids.py` + `test_secondary_fluids.py`):** woda czysta i wodne roztwory glikoli `MEG`/`MPG` ($w_g \in (0, 0.60]$), kontrola zamarzania i wrzenia (prawo Raoulta), konwersja $\phi_g \to w_g$, bilans mocy na strumień masy i bufor sesji *(Zeszyt 02)*.
  * `[x]` **Zadanie M1.5 (`core/offline_tables.py` + `test_offline_tables.py`):** tryb tablicowy właściwości offline (PCHIP 1D, dwuliniowa interpolacja 2D, zakaz ekstrapolacji, serializacja pod *snapshot* — **Zeszyt 02 ukończony**).
  * `[x]` **Zadanie M1.6 (`catalog/models.py` + `test_catalog_models.py`):** struktury SI materiałów, rur i armatury, geometria przekroju, blokada niekompatybilności chemicznej (miedź + `R717`), kontrola $p_{\text{max}}$ i migawki projektowe *(Zeszyt 03)*.
  * `[x]` **Zadanie M1.7 (`catalog/losses.py` + `test_catalog_losses.py`):** modele oporów miejscowych $\zeta$, $L_{\text{eq}}/d_w$, $L_{\text{eq}}$, $K_{f_T}$ (Crane TP-410) oraz $K_v$ (PN-EN 60534-2-1) z ostrzeżeniem ściśliwości *(Zeszyt 03)*.
  * `[x]` **Zadanie M1.8 (`catalog/factory_data.py` + `test_catalog_factory_data.py`):** niemodyfikowalna baza fabryczna Warstwy 1 — 6 materiałów, 66 rur w SI (miedź calowa i metryczna, K65 PN80/120/130, stale, PP-R, PE100) i 17 elementów armatury *(Zeszyt 03)*.
  * `[x]` **Zadanie M1.9 (`catalog/repository.py` + `test_catalog_repository.py`):** dwuwarstwowe repozytorium `CatalogRepository` z ochroną rekordów fabrycznych, klonowaniem, migawkami i zapisem Warstwy 2 w JSON (`ruff check .` i 184 testy `pytest` na zielono — **Zeszyt 03 ukończony**).
  * `[ ]` **Zadania M1.10+ (`core` + `cli`):** silnik hydrauliki pojedynczego odcinka jednofazowego *(Zeszyt 04)* oraz prosty interfejs CLI pojedynczego odcinka *(domknięcie Etapu M1)*.
* `[ ]` **Etap M2:** Specyfika Chłodnicza, Diagnostyka Inżynierska i Dwufaza
* `[ ]` **Etap M3:** Sieci Rozgałęzione, Solver Strefowy i Plik Projektu
* `[ ]` **Etap M4:** Aplikacja Okienkowa i Interaktywne Płótno Schematu
* `[ ]` **Etap M5:** Raportowanie, Zestawienia Materiałowe, Kalibracja i Dystrybucja

**Aktywny Zeszyt Tematyczny:** `docs/zeszyt_04_hydraulika_odcinka.md`.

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

## 5. NASTĘPNY KROK (Instrukcja startowa dla roli `boss` przy Zeszycie 04)
Po załączeniu `docs/zeszyt_04_hydraulika_odcinka.md` (wraz z `plan_ramowy.md`, `mapa_kodu.md` i `status.md`):
1. Potwierdź w 2–3 zdaniach zamknięcie Zeszytów 01–03 (moduły `M1.1`–`M1.9`, 184 testy na zielono) oraz przejście do realizacji Zeszytu 04 i domknięcia Etapu M1 (silnik hydrauliczny odcinka + CLI).
2. Przeanalizuj wszystkie moduły w `docs/zeszyt_04_hydraulika_odcinka.md`, zaplanuj ich podział na małe zadania kodowe (po 1 pliku `.py` + testy, 150–250 linii) oraz wystaw od razu samowystarczalne **`ZLECENIE DLA PROGRAMISTY` — Zadanie M1.10**.

---

## 6. Historia sesji
* **Sesja 0 – 0.5:** Wybór stosu technologicznego i wdrożenie architektury „Trzech Pamięci + Zeszyty Tematyczne”.
* **Sesja 1:** Weryfikacja środowiska Windows 11 + Python 3.14.7 + `CoolProp 8.1.0`, przeniesienie projektu do `C:\Projekty\coolnet-py`, opracowanie i zatwierdzenie kompletu Zeszytów 01–04 dla Etapu M1, przeprogramowanie roli `/programista` oraz wdrożenie Zadań M1.1 (`units.py`), M1.2 (`validation.py`) i M1.3 (`thermo.py`).
* **Sesja 2:** Wdrożenie i przetestowanie Zadania M1.4 (`secondary_fluids.py` + `test_secondary_fluids.py`; 105 testów na zielono).
* **Sesja 3:** Podpięcie i wysyłka repozytorium na GitHuba (`origin/main`) oraz wdrożenie i przetestowanie Zadania M1.5 (`offline_tables.py` + `test_offline_tables.py` — pełne zamknięcie Zeszytu 02).
* **Sesja 4:** Ulepszenie umiejętności `/programista` (automatyczne komendy PowerShell tworzące katalogi i pliki) oraz pełne wdrożenie i przetestowanie Zeszytu 03: Zadania M1.6 (`catalog/models.py`), M1.7 (`catalog/losses.py`), M1.8 (`catalog/factory_data.py`) i M1.9 (`catalog/repository.py`) — 184 testy na zielono.