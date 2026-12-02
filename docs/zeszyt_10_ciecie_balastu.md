# ZESZYT TEMATYCZNY 10: CIĘCIE BALASTU I CZYSTA BAZA (FAZA 1 — v0.9.0-clean)

## 1. Cel etapu, granice zakresu i decyzje architektoniczne

Celem Fazy 1 jest chirurgiczne odchudzenie repozytorium, modelu danych projektu oraz warstwy interfejsu z funkcji pobocznych nagromadzonych w epoce prototypowej (`v0.1`–`v0.8.0-alpha`), przy stuprocentowym zachowaniu sprawdzonego silnika termodynamiczno-kinetycznego oraz narzędzi podkładu architektonicznego na płótnie 2D.

### Zakres zachowywany w czystej bazie (`v0.9.0-clean`)
1. **Pełny fundament obliczeniowy i katalogowy w układzie SI:** konwersje jednostek ($p_{\text{abs}}/p_{\text{wzgl}}$, $T/\Delta T$), termodynamika czynników jednorodnych, zeotropowych i nadkrytycznych, tablice offline, woda i glikole (MEG/MPG), dwuwarstwowe katalogi rur i armatury, hydraulika jednofazowa i dwufazowa, diagnostyka chłodnicza ($\Delta T_{\text{sat}}$, *flash gas*, powrót oleju, piony podwójne), bilans obiegu, solver sieci drzewiastych oraz automatyczny dobór średnic.
2. **Punkt zaczepienia pod bilans cieplny rurociągu:** jawny, ręczny strumień ciepła wymienianego z otoczeniem $Q_{\text{ot}}\,[\text{W}]$ na każdym odcinku sieci (domyślnie $0\,\text{W}$ — przemiana izentalpowa), stanowiący czysty interfejs pod przyszłe Rozszerzenie 4.1.
3. **Podkład architektoniczny 2D z kalibracją i miarką:** wczytywanie rzutów rastrowych i wektorowo-rastrowych (`PNG`, `JPG`, `PDF`), regulacja krycia i widoczności, kalibracja skali rzeczywistej z dwóch punktów oraz wielopunktowa miarka z możliwością przepisania zmierzonej długości wprost do wybranego odcinka (wraz z wymaganymi bibliotekami obsługi obrazów i dokumentów PDF).
4. **Trzymodułowa powłoka robocza:**
   * **Sieć 2D** (domyślny widok po uruchomieniu programu — jedno skonsolidowane płótno schematu, inspektor właściwości, dolne tabele wyników i alarmów oraz narzędzia podkładu i miarki),
   * **Szybki odcinek** (kalkulator pojedynczego rurociągu i porównywarka typoszeregu),
   * **Czynniki** (tabele nasycenia, poślizg temperaturowy i kalkulator punktu stanu).

### Zakres odcinany do archiwum (`v0.8.0-alpha` -> powrót w Fazie 4)
1. **Izolacja cieplna i punkt rosy (do Fazy 4.1):** dobór grubości otulin, przewodność cieplna izolacji, konwekcja zewnętrzna, temperatura punktu rosy oraz automatyczne wyliczanie strat/zysków ciepła z parametrów otuliny i powietrza otoczenia.
2. **Zgodność normowa EN 378 / F-gaz / PED (do Fazy 4.2):** limity napełnienia pomieszczeń, kubatury stref, kategorie dostępu, klasy lokalizacji, ekwiwalent $\text{CO}_2$, harmonogramy kontroli szczelności oraz kategoryzacja ciśnieniowa rurociągów.
3. **Zestawienia materiałowo-kosztowe BOM i analiza OPEX/SPBT (do Fazy 4.4):** cenniki rur, izolacji, kształtek i czynników, kosztorysy inwestycyjne oraz porównywarki czasu zwrotu nakładów.
4. **Duble i odłączone widoki interfejsu (usuwane trwale):** zdublowana implementacja płótna pierwszej generacji, osobny ekran powitalny (`Start`) oraz wydzielona zakładka przelicznika koszyka armatury (obsługa armatury miejscowej $\zeta$, $L_{\text{eq}}/D$ oraz $K_v$ bezpośrednio na odcinkach i węzłach zaworowych pozostaje w pełni aktywna).

---

## 2. Specyfikacja modułów (Matryce Czarnej Skrzynki)

### Moduł 10.1 — Odchudzony model inżynierski strefy, węzła i odcinka (Czysty Rdzeń SI)

1. **Dane wejściowe i jednostki:**
   * **Parametry inżynierskie strefy:** współczynnik jednoczesności $f_{\text{jedn}} \in (0;\; 1]\,[-]$, parametry zasilania cieczą dla odbiorników parownikowych ($p_{\text{wys}}\,[\text{Pa}]$, $T_{\text{skr,sat}}\,[\text{K}]$, $\Delta T_{\text{dochł}}\,[\text{K}]$ lub $T_{\text{ciecz}}\,[\text{K}]$) oraz opcjonalna definicja podkładu architektonicznego.
   * **Parametry inżynierskie węzła:** rola topologiczna (źródło, ujście, przelot, rozgałęzienie), rzędna $z\,[\text{m}]$, położenie na schemacie $(x, y)\,[\text{j.ś.}]$ oraz karta urządzenia (parownik zadawany mocą $Q_0\,[\text{W}]$, strumieniem masy $\dot{m}\,[\text{kg/s}]$ lub strumieniem objętości medium wtórnego $\dot{V}\,[\text{m}^3/\text{s}]$; sprężarka; skraplacz/chłodnica gazu; trójnik/redukcja z kątem stożka $\alpha_{\text{stożka}}\,[^\circ]$; zawór węzłowy zadawany przez $K_v\,[\text{m}^3/\text{h}]$, $\zeta\,[-]$ lub $L_{\text{eq}}/D\,[-]$).
   * **Parametry inżynierskie odcinka:** migawka rury ($D_{\text{zew}}\,[\text{m}]$, $g\,[\text{m}]$, $D_{\text{wew}}\,[\text{m}]$, chropowatość $k\,[\text{m}]$, gęstość materiału $\rho_{\text{mat}}\,[\text{kg/m}^3]$, dopuszczalne ciśnienie $p_{\text{max}}\,[\text{Pa}]$), długość $L\,[\text{m}]$, zmiana rzędnej $\Delta z\,[\text{m}]$, zestaw kształtek miejscowych, dodatkowa strata $\zeta_{\text{dod}}\,[-]$, ręczny strumień ciepła z otoczenia $Q_{\text{ot}}\,[\text{W}]$ (domyślnie $0\,\text{W}$), flaga blokady średnicy oraz konfiguracja pionu (pojedynczy / podwójny z migawką rury pomocniczej).
2. **Dane wyjściowe i gwarancje:**
   * Walidowane, niemutowalne struktury strefy, węzła i odcinka wyrażone wyłącznie w podstawowych jednostkach SI.
   * Gwarancja całkowitego braku pól związanych z otuliną izolacyjną, wilgotnością względną, punktem rosy, kubaturą pomieszczenia i wymogami F-gaz / EN 378 / PED.
3. **Mechanizm wewnętrzny i wzory:**
   * Bilans entalpii właściwej na aktywnym odcinku rurociągu ($\dot{m} > 0\,\text{kg/s}$):
     $$h_{\text{wyl}} = h_{\text{wl}} + \frac{Q_{\text{ot}}}{\dot{m}}$$
     gdzie $Q_{\text{ot}} = 0\,\text{W}$ odpowiada przepływowi izentalpowemu, $Q_{\text{ot}} > 0\,\text{W}$ zyskowi ciepła z otoczenia, a $Q_{\text{ot}} < 0\,\text{W}$ oddawaniu ciepła.
   * Zredukowany strumień masowy na wspólnych gałęziach zbiorczych dla $N_{\text{akt}}$ aktywnych odbiorników końcowych:
     $$\dot{m}_{\text{skut}} = \begin{cases} \sum_{i=1}^{N_{\text{akt}}} \dot{m}_i & \text{dla } N_{\text{akt}} \le 1 \\ \max\!\left(\max_{1 \le i \le N_{\text{akt}}} \dot{m}_i,\; f_{\text{jedn}} \sum_{i=1}^{N_{\text{akt}}} \dot{m}_i\right) & \text{dla } N_{\text{akt}} \ge 2 \end{cases}$$
4. **Sytuacje brzegowe i awaryjne:**
   * Wartość $f_{\text{jedn}} \le 0$ lub $f_{\text{jedn}} > 1$, niedodatnie ciśnienie bezwzględne $p_{\text{wys}} \le 0\,\text{Pa}$ albo wybór pionu podwójnego bez przypisanej migawki rury pomocniczej przerywają walidację jawnym błędem danych wejściowych.
   * Dla gałęzi wyłączonej z pracy ($\dot{m} = 0\,\text{kg/s}$) człon $Q_{\text{ot}}/\dot{m}$ jest pomijany bez dzielenia przez zero, a entalpia węzła końcowego dziedziczy wartość węzła początkowego.
5. **Trwałość i zależności logiczne:**
   * Moduł korzysta wyłącznie z warstwy katalogów i rdzenia termodynamiczno-hydraulicznego; zero zależności od usuniętych modułów izolacji i zgodności normowej oraz zero zależności od interfejsu graficznego.

---

### Moduł 10.2 — Trwałość dokumentu projektu i cicha migracja schematu do wersji 3

1. **Dane wejściowe i jednostki:**
   * Dokument projektu w formacie tekstowym JSON oznaczony wersją schematu `0`, `1`, `2` (pliki z epoki prototypowej) lub `3` (czysta baza).
2. **Dane wyjściowe i gwarancje:**
   * Zwalidowany obiekt projektu w wersji schematu `3` w podstawowych jednostkach SI.
   * **Gwarancja cichej migracji:** otwarcie starszego pliku (`0`, `1` lub `2`) zawierającego wycięte sekcje izolacji lub zgodności normowej przebiega całkowicie bezgłośnie — bez błędów odczytu i bez ostrzeżeń zaśmiecających panel diagnostyki.
   * **Gwarancja zachowania danych użytecznych:** topologia sieci, migawki rur i kształtek, karty urządzeń węzłowych, jawny strumień $Q_{\text{ot}}\,[\text{W}]$, preferencje jednostek oraz pełna konfiguracja i kalibracja podkładu architektonicznego przechodzą do wersji `3` bez jakichkolwiek strat.
   * **Gwarancja czystego zapisu:** zapis projektu utrwala wyłącznie schemat wersji `3` bez martwych kluczy z poprzednich wersji.
3. **Mechanizm wewnętrzny i wzory:**
   * Sekwencyjny potok migracji słownikowej `0 -> 1 -> 2 -> 3` uruchamiany przed walidacją domenową:
     1. Sprawdzenie poprawności identyfikatora formatu oraz przynależności wersji schematu $v \in \{0, 1, 2, 3\}$.
     2. Wykonanie dotychczasowych kroków ujednolicających `0 -> 1 -> 2`.
     3. W kroku `2 -> 3`: usunięcie ze słownika parametrów inżynierskich każdej strefy kluczy warunków otoczenia i zgodności normowej (temperatura, wilgotność i prędkość powietrza, margines punktu rosy, kubatura pomieszczenia, kategoria dostępu, klasa lokalizacji, dodatkowy ładunek czynnika, flagi hermetyczności, detekcji wycieków i dodatkowych zabezpieczeń), usunięcie ze słownika inżynierskiego każdego odcinka kluczy modelu izolacji (tryb zysku ciepła, identyfikator otuliny, grubość, przewodność cieplna oraz lokalne nadpisania otoczenia), zachowanie słownika podkładu strefy bez zmian i ustawienie wersji schematu na `3`.
4. **Sytuacje brzegowe i awaryjne:**
   * Plik wersji `2`, w którym odcinek miał aktywny dawny tryb przeliczania izolacji: po odfiltrowaniu pól otuliny odcinek zachowuje swoją zapisaną wartość jawnego strumienia $Q_{\text{ot}}\,[\text{W}]$ (domyślnie $0\,\text{W}$).
   * Brak pliku graficznego/PDF podkładu pod zapisaną ścieżką podczas otwierania projektu nie przerywa wczytywania dokumentu ani obliczeń sieci — metadane i współczynnik kalibracji skali pozostają nienaruszone w modelu projektu.
   * Niepoprawna składnia JSON, obcy identyfikator formatu lub wersja schematu $v > 3$ zgłaszają natychmiastowy błąd trwałości ze wskazaniem lokalizacji problemu.
5. **Trwałość i zależności logiczne:**
   * Mechanizm autozapisu ratunkowego, menedżer historii cofania/ponawiania oraz generator szablonów startowych operują wyłącznie na schemacie wersji `3`.

---

### Moduł 10.3 — Skonsolidowane płótno schematu 2D z siatką adaptacyjną

1. **Dane wejściowe i jednostki:**
   * Parametry kamery 2D: skala $s \in [0{,}1;\; 5{,}0]\,[\text{px/j.ś.}]$, przesunięcie $(t_x, t_y)\,[\text{px}]$, wymiary obszaru roboczego $(W_{\text{ekr}}, H_{\text{ekr}})\,[\text{px}]$, bazowy krok siatki $g_0 > 0\,[\text{j.ś.}]$ (domyślnie $20\,\text{j.ś.}$) oraz minimalny odstęp czytelności linii na ekranie $\Delta p_{\text{min}}\,[\text{px}]$ (domyślnie $10\,\text{px}$).
2. **Dane wyjściowe i gwarancje:**
   * Pojedyncza, pozbawiona duplikatów implementacja interaktywnego płótna 2D w warstwie interfejsu.
   * Wyznaczony bezokienkowo plan linii siatki gwarantujący, że odstęp sąsiednich linii na ekranie nigdy nie spadnie poniżej $\Delta p_{\text{min}}$.
3. **Mechanizm wewnętrzny i wzory:**
   * Odwzorowanie pomiędzy układem świata $(x, y)$ a układem ekranu $(x_{\text{ekr}}, y_{\text{ekr}})$:
     $$x_{\text{ekr}} = s \cdot x + t_x, \qquad y_{\text{ekr}} = s \cdot y + t_y$$
     $$x = \frac{x_{\text{ekr}} - t_x}{s}, \qquad y = \frac{y_{\text{ekr}} - t_y}{s}$$
   * Wyznaczenie efektywnego kroku siatki przez potęgowe podwajanie kroku bazowego:
     $$g_{\text{ef}} = g_0 \cdot 2^k, \qquad k = \min\!\left\{ n \in \mathbb{N}_0 \;:\; g_0 \cdot 2^n \cdot s \ge \Delta p_{\text{min}} \right\}$$
   * Współrzędne linii siatki mieszczących się w prostokącie widoku $[x_{\text{min}}, x_{\text{max}}] \times [y_{\text{min}}, y_{\text{max}}]$:
     $$x_i = \left\lceil \frac{x_{\text{min}}}{g_{\text{ef}}} \right\rceil g_{\text{ef}} + i \cdot g_{\text{ef}}, \qquad y_j = \left\lceil \frac{y_{\text{min}}}{g_{\text{ef}}} \right\rceil g_{\text{ef}} + j \cdot g_{\text{ef}}$$
4. **Sytuacje brzegowe i awaryjne:**
   * Niezainicjalizowany rozmiar widoku ($W_{\text{ekr}} \le 0$ lub $H_{\text{ekr}} \le 0$) zwraca pusty plan siatki bez błędów numerycznych.
   * Menu podręczne odcinka na płótnie udostępnia szybką naprawę średnicy, podział odcinka węzłem, odwrócenie kierunku oraz otwarcie w module `Szybki odcinek`, bez martwego odwołania do usuniętego koszyka armatury.
5. **Trwałość i zależności logiczne:**
   * Cała geometria kamery, przyciągania do siatki, routingu ortogonalnego i planu siatki adaptacyjnej znajduje się w bezokienkowym module geometrycznym, niezależnym od biblioteki okienkowej.

---

### Moduł 10.4 — Podkład architektoniczny PDF/PNG, kalibracja dwupunktowa i miarka 2D

1. **Dane wejściowe i jednostki:**
   * Ścieżka pliku podkładu (`PNG`, `JPG`, `PDF`), numer strony dokumentu PDF $n_{\text{str}} \ge 0$, gęstość rasteryzacji $\text{DPI} > 0$, wymiary rastra $(W_{\text{px}}, H_{\text{px}})\,[\text{px}]$, początek układu podkładu $(x_0, y_0)\,[\text{j.ś.}]$, skala piksela $u_{\text{ś/px}} > 0\,[\text{j.ś./px}]$, krycie $\alpha_{\text{krycie}} \in [0;\; 1]$, para punktów kalibracyjnych $P_1=(x_1,y_1), P_2=(x_2,y_2)\,[\text{j.ś.}]$ z odległością rzeczywistą $L_{\text{rzecz}} > 0\,[\text{m}]$ oraz ciąg wierzchołków łamanej miarki $(Q_0, Q_1, \dots, Q_m)\,[\text{j.ś.}]$.
2. **Dane wyjściowe i gwarancje:**
   * Wykadrowany do aktualnego widoku kamery obraz podkładu z nałożoną przezroczystością oraz bezpiecznym limitem rozmiaru bufora rastrowego.
   * Współczynnik skali metrycznej $m_{\text{m/j.ś.}}\,[\text{m/j.ś.}]$ oraz całkowita długość mierzona miarką w jednostkach świata i w metrach SI, z możliwością bezpośredniego zastosowania jako długość $L\,[\text{m}]$ wybranego odcinka rurociągu.
3. **Mechanizm wewnętrzny i wzory:**
   * Kalibracja skali rzeczywistej z dwóch punktów wskazanych na rzucie:
     $$\Delta d_{\text{św}} = \sqrt{(x_2 - x_1)^2 + (y_2 - y_1)^2}, \qquad m_{\text{m/j.ś.}} = \frac{L_{\text{rzecz}}}{\Delta d_{\text{św}}}$$
   * Długość łamanej pomiarowej złożonej z $m \ge 1$ odcinków:
     $$L_{\text{św}} = \sum_{i=1}^{m} \sqrt{(x_{Q_i} - x_{Q_{i-1}})^2 + (y_{Q_i} - y_{Q_{i-1}})^2}, \qquad L_{\text{fiz}}\,[\text{m}] = m_{\text{m/j.ś.}} \cdot L_{\text{św}}$$
4. **Sytuacje brzegowe i awaryjne:**
   * Punkty kalibracyjne pokrywające się ($\Delta d_{\text{św}} < 10^{-6}\,\text{j.ś.}$) lub wymiar $L_{\text{rzecz}} \le 0\,\text{m}$ są odrzucane błędem walidacji bez utraty poprzedniej kalibracji.
   * Próba przepisania wyniku miarki na odcinek przy nieskalibrowanym podkładzie ($m_{\text{m/j.ś.}}$ nieokreślone) lub dla pojedynczego punktu ($L_{\text{fiz}} \le 0\,\text{m}$) jest blokowana bez modyfikacji projektu.
   * Brak pliku podkładu na dysku lub błąd dekodowania rastra przełącza warstwę podkładu w czytelny status zastępczy, nie zakłócając edycji ani rysowania sieci.
5. **Trwałość i zależności logiczne:**
   * Obliczenia kadrowania, transformacji piksel-świat, kalibracji i miarki są całkowicie bezokienkowe; dekodowanie obrazów oraz renderowanie stron PDF są zamknięte wyłącznie w warstwie renderera podkładu.

---

### Moduł 10.5 — Minimalna trzymodułowa powłoka robocza

1. **Dane wejściowe i jednostki:**
   * Stan sesji projektu, katalog rur i armatury, identyfikator aktywnego widoku ze zbioru trójelementowego (`Sieć 2D`, `Szybki odcinek`, `Czynniki`) oraz akcje użytkownika (edycja parametrów w jednostkach wyświetlania, operacje na plikach i szablonach, cofanie/ponawianie, auto-dobór średnic, nawigacja z listy diagnostycznej).
2. **Dane wyjściowe i gwarancje:**
   * Okno główne otwierające się bezpośrednio w module `Sieć 2D`, udostępniające wyłącznie 3 moduły rdzeniowe i pozbawione zakładek pobocznych (`Start`, `Koszyk armatury`, `BOM`, `OPEX`, `Zgodność normowa`).
   * Pełna obsługa szablonów fabrycznych, zapisu/odczytu z odzyskiwaniem autozapisu, zmiany jednostek wyświetlania bez utraty precyzji SI, inspektora kart inżynierskich, dolnych tabel wyników/diagnostyki oraz paska narzędzi podkładu i miarki.
3. **Mechanizm wewnętrzny i wzory:**
   * Koordynator obliczeń w tle porównuje sygnaturę fizyczną strefy przed zleceniem ponownego rozwiązania sieci: operacje czysto wizualne (przesuwanie węzłów na płótnie, zmiana krycia lub widoczności podkładu, pomiar miarką) nie wywołują zbędnych przeliczeń termodynamiczno-hydraulicznych.
   * Pola liczbowe inspektora przechowują pierwotną wartość w jednostkach SI i aktualizują ją dopiero po faktycznej edycji tekstowej przez użytkownika, co gwarantuje zerowy błąd zaokrągleń przy wielokrotnym przełączaniu jednostek prezentacji.
4. **Sytuacje brzegowe i awaryjne:**
   * Żądanie przełączenia widoku na nieistniejący lub wycięty moduł zgłasza natychmiastowy błąd powłoki.
   * Zamykanie aplikacji przy niezapisanych zmianach wymusza decyzję użytkownika oraz deterministycznie zatrzymuje wątki robocze i zegary autozapisu.
5. **Trwałość i zależności logiczne:**
   * Ścisły kierunek zależności warstw: powłoka graficzna i interfejs wiersza poleceń korzystają z warstwy sesji, projektu, katalogów i rdzenia; żadna warstwa niższa nie importuje elementów powłoki.

---

## 3. Harmonogram realizacji: Podział na Sesje, Programistów i Testera

Zadania zostały ułożone tak, aby równoległe ścieżki **Programisty A** i **Programisty B** operowały na całkowicie rozłącznych zbiorach zasobów (zero konfliktów edycji i zero łamania importów pomiędzy równoległymi krokami).

### Sesja 0 — Bramka bezpieczeństwa archiwum przed cięciem (Boss)
* **Krok 0:** Automatyczna weryfikacja obecności nienaruszonego znacznika archiwalnego `v0.8.0-alpha` w repozytorium lokalnym i zdalnym oraz potwierdzenie zielonego stanu wyjściowego mapy kodu przed usunięciem pierwszego elementu.

### Sesja 1 — Odchudzenie powłoki interfejsu i konsolidacja płótna 2D
* **Krok 1A (Programista A — równolegle z 1B):** Przeniesienie algorytmu planu siatki adaptacyjnej do czystego modułu geometrii 2D, przepięcie aktywnego płótna drugiej generacji oraz usunięcie zdublowanego widżetu płótna pierwszej generacji.
* **Krok 1B (Programista B — równolegle z 1A):** Usunięcie z kart inżynierskich inspektora pól otuliny izolacyjnej, punktu rosy, warunków otoczenia oraz parametrów pomieszczeniowych EN 378 / F-gaz, przy zachowaniu współczynnika jednoczesności, zasilania cieczą, blokady średnicy i konfiguracji pionu podwójnego.
* **Krok 1C (Programista B — po zakończeniu 1B):** Redukcja przełącznika widoków powłoki do trójki (`Sieć 2D` jako widok domyślny, `Szybki odcinek`, `Czynniki`), usunięcie modułu wyceny BOM/OPEX, panelu zgodności normowej, ekranu powitalnego i osobnego kalkulatora koszyka armatury, przy pełnym zachowaniu narzędzi podkładu PDF/PNG, kalibracji skali i miarki w oknie głównym.

### Sesja 2 — Odchudzenie modelu projektu, cicha migracja do wersji 3 i oczyszczenie rdzenia
* **Krok 2A (Programista A — równolegle z 2B):** Oczyszczenie struktur parametrów inżynierskich strefy i odcinka (z pozostawieniem ręcznego $Q_{\text{ot}}\,[\text{W}]$ na odcinku oraz podkładu architektonicznego na strefie), uproszczenie przekazywania strumienia ciepła w wykonawcy obliczeń projektu oraz fizyczne usunięcie modułów izolacji cieplnej i zgodności normowej z rdzenia.
* **Krok 2B (Programista B — równolegle z 2A):** Usunięcie martwego przelicznika koszyka armatury z pomocników interfejsu oraz odpięcie nieaktywnej akcji koszyka armatury z menu kontekstowego płótna 2D.
* **Krok 2C (Programista A — po zakończeniu 2A):** Podniesienie wersji schematu dokumentu projektu do `3`, wdrożenie cichej migracji `0 -> 1 -> 2 -> 3` bezgłośnie odrzucającej dawne pola normowe i izolacyjne przy zachowaniu podkładu strefy, oraz dostosowanie szablonów fabrycznych do wersji `3`.

### Sesja 3 — Higiena testów, niezależny odbiór QA i wydanie `v0.9.0-clean`
* **Krok 3A (Programista A — równolegle z 3B):** Usunięcie testów wyciętych modułów izolacji i zgodności normowej oraz aktualizacja testów parametrów inżynierskich, trwałości i szablonów projektu pod schemat wersji `3`.
* **Krok 3B (Programista B — równolegle z 3A):** Usunięcie testów zdublowanego płótna pierwszej generacji oraz wyciętych paneli (BOM, OPEX, Zgodność normowa, Ekran startowy, Koszyk armatury); dostosowanie testów okna głównego do 3 aktywnych modułów przy pełnym zachowaniu testów podkładu PDF/PNG, kalibracji dwupunktowej i miarki.
* **Krok 3C (Tester — niezależne QA w trybie ślepego startu i zbiorczy odbiór etapu):**
  1. Napisanie niezależnych testów dla cichej migracji `0/1/2 -> 3` (w tym dokumentów z pełnym zestawem dawnych pól normowych, izolacyjnych oraz aktywnym podkładem PDF/PNG — weryfikacja zachowania fizyki SI, podkładu i $Q_{\text{ot}}\,[\text{W}]$ oraz czystości zapisu `v3`).
  2. Uruchomienie pełnej równoległej bramki testowej bez pominięć, kontrola lintera oraz weryfikacja spójności wygenerowanej mapy kodu i braku martwego kodu.
* **Zamknięcie Fazy 1 (Boss):** Aktualizacja dziennika projektu, zatwierdzenie zmian w repozytorium i nałożenie znacznika wydania `v0.9.0-clean`.