# ZESZYT TEMATYCZNY 11: SPÓJNY RDZEŃ TERMODYNAMICZNO-KINETYCZNY (FAZA 2 — v0.10.0-core)

## 1. Cel etapu, granice zakresu i decyzje architektoniczne

Celem Fazy 2 jest domknięcie kompletnego, spójnego bilansowo silnika obliczeniowego dla podkrytycznych układów chłodniczych oraz obiegów wodnych i glikolowych — przed rozpoczęciem projektowania docelowego interfejsu użytkownika w Fazie 3.

### Zakres realizowany w Fazie 2 (`v0.10.0-core`)
1. **Zawężenie aktywnej domeny czynników chłodniczych do obiegów podkrytycznych HFC/HFO/HC:** projektowanie sieci, powiązania obiegowe, szablony startowe oraz listy szybkiego wyboru obsługują klasyczne czynniki jednorodne i mieszaniny zeotropowe z poślizgiem temperaturowym pracujące podkrytycznie, a także wodę i roztwory glikoli (`MEG`, `MPG`). Dwutlenek węgla (`R744`), amoniak (`R717`) oraz tryb transkrytycznej chłodnicy gazu pozostają odłączone od aktywnego projektowania sieci (z zachowaniem samych danych czynników w niskopoziomowych tablicach termodynamicznych).
2. **Powiązanie stref w spójny obieg chłodniczy:** nadrzędny mechanizm spinający drzewiastą strefę cieczową, ssawną i tłoczną poprzez wspólny czynnik chłodniczy, automatyczną wymianę strumieni masy i entalpii na parownikach oraz przekazanie stanu i zredukowanego strumienia ze ssania przez sprężarkę na tłoczenie.
3. **Równoważenie hydrauliczne obiegów wodno-glikolowych oraz punkt graniczny zaworu rozprężnego:** wyznaczanie ścieżki krytycznej, nadwyżek ciśnienia do zdławienia, wymaganych współczynników przepływu $K_v$ i autorytetów zaworów równoważących na gałęziach wodno-glikolowych oraz wyznaczanie dyspozycyjnego spadku ciśnienia, dochłodzenia dolotowego i równoważnego ciekłego $K_v$ na końcach gałęzi cieczowych jako czystego punktu rozszerzeń pod przyszły model zaworu rozprężnego.
4. **Wzmocniony auto-dobór średnic:** dobór pojedynczej strefy oraz całego spiętego obiegu wzbogacony o kartę porównawczą sąsiednich średnic typoszeregu (`-1 DN` mniejsza i `+1 DN` większa) wraz z parametrami hydraulicznymi i jednoznaczną przyczyną odrzucenia każdego sąsiada.
5. **Cicha migracja dokumentu projektu do wersji 4 oraz walidacja krzyżowa rdzenia:** utrwalenie powiązań obiegowych i parametrów równoważenia bez psucia odczytu plików z wersji `0..3` oraz zamrożenie wzorcowych testów porównawczych dla czynników HFC/HFO/HC, wody i glikoli.

### Zakres świadomie odłożony do Fazy 4 (`v1.1+`)
1. **Obiegi transkrytyczne $\text{CO}_2$ (`R744`) oraz instalacje amoniakalne (`R717`)** w warstwie projektowania sieci i urządzeń.
2. **Pełna charakterystyka dławienia dwufazowego i dobór katalogowy zaworów rozprężnych** (korzystający w przyszłości z punktu granicznego przygotowanego w Module 11.2).
3. **Rozbudowany doradca diagnostyczny i system recept naprawczych** (w Fazie 2 zachowujemy dotychczasowy, lekki model błędów i ostrzeżeń walidacyjnych).

---

## 2. Specyfikacja modułów (Matryce Czarnej Skrzynki)

### Moduł 11.1 — Sprzężony podkrytyczny obieg chłodniczy (`ciecz` + `ssanie` + `tłoczenie`)

1. **Dane wejściowe i jednostki:**
   * **Definicja powiązania obiegu:** identyfikator obiegu, nazwa, wspólny czynnik chłodniczy (wyłącznie podkrytyczny czynnik z grupy HFC/HFO/HC), powiązane identyfikatory stref projektu (co najmniej dwie różne strefy spośród trójki: `ciecz`, `ssanie`, `tłoczenie`) oraz jawne klucze logiczne urządzeń parownikowych spinające liść strefy cieczowej z odpowiadającym mu węzłem parownika w strefie ssawnej.
   * **Warunki brzegowe skraplacza i parowników:** ciśnienie skraplania $p_{\text{wys}}\,[\text{Pa}]$ (lub temperatura nasycenia $T_{\text{skr,sat}}\,[\text{K}]$) z dochłodzeniem $\Delta T_{\text{dochł}}\,[\text{K}]$ (lub jawną $T_{\text{ciecz,start}}\,[\text{K}]$), moce chłodnicze parowników $Q_{0,i}\,[\text{W}]$ (lub jawne strumienie masy $\dot{m}_i\,[\text{kg/s}]$), ciśnienia parowania $p_{\text{par},i}\,[\text{Pa}]$ (lub $T_{\text{par,sat},i}\,[\text{K}]$), przegrzania użyteczne $\Delta T_{\text{przegrz},i}\,[\text{K}]$ oraz współczynnik jednoczesności strefy ssawnej $f_{\text{jedn,ss}} \in (0;\; 1]\,[-]$.
   * **Parametry sprężania:** sprawność izentropowa sprężarki $\eta_s \in (0;\; 1]\,[-]$ (lub jawna temperatura tłoczenia $T_{\text{tł,start}}\,[\text{K}]$).
2. **Dane wyjściowe i gwarancje:**
   * Zbieżne rozwiązania wszystkich spiętych stref obiegu wyrażone w podstawowych jednostkach SI.
   * Zsynchronizowane dla każdego aktywnego parownika $i$: dolotowa entalpia cieczy $h_{\text{ciecz,wyl},i}\,[\text{J/kg}]$, wylotowa entalpia pary $h_{\text{par,wyl},i}\,[\text{J/kg}]$ oraz wynikowy strumień masy $\dot{m}_i\,[\text{kg/s}]$ identyczny po stronie cieczy i ssania.
   * Parametry węzła sprężarkowego i skraplacza: stan ssawny $(p_{\text{ss,koniec}}\,[\text{Pa}],\; T_{\text{ss,koniec}}\,[\text{K}],\; h_{\text{ss,koniec}}\,[\text{J/kg}])$, zredukowany strumień masy przekazywany na sprężarkę i strefę tłoczną $\dot{m}_{\text{spr}}\,[\text{kg/s}]$, moc sprężania $P_{\text{spr}}\,[\text{W}]$ oraz wymagana moc cieplna skraplacza $Q_{\text{skr}}\,[\text{W}]$.
3. **Mechanizm wewnętrzny i wzory:**
   * Iteracyjne uzgodnienie pętli `ciecz <-> parowniki` (do spełnienia kryteriów $|\dot{m}_i^{(k)} - \dot{m}_i^{(k-1)}| \le 10^{-6}\,\text{kg/s}$ oraz $|h_{\text{ciecz,wyl},i}^{(k)} - h_{\text{ciecz,wyl},i}^{(k-1)}| \le 1{,}0\,\text{J/kg}$, przy limicie $k_{\max} = 20$ iteracji):
     1. Inicjalizacja entalpią na początku rurociągu cieczowego $h_{\text{ciecz,wyl},i}^{(0)} = h_{\text{skr,wyl}}$.
     2. Obliczenie strumienia masy każdego aktywnego parownika zadanego mocą chłodniczą $Q_{0,i} > 0$:
        $$\dot{m}_i^{(k)} = \frac{Q_{0,i}}{h_{\text{par,wyl},i} - h_{\text{ciecz,wyl},i}^{(k-1)}}$$
     3. Rozwiązanie drzewa strefy cieczowej z obciążeniami liści $\dot{m}_i^{(k)}$ oraz jawnymi zyskami/stratami ciepła na odcinkach $Q_{\text{ot}}\,[\text{W}]$, aktualizujące entalpie końcowe $h_{\text{ciecz,wyl},i}^{(k)}$ i ciśnienia $p_{\text{ciecz,wyl},i}^{(k)}$.
   * Rozwiązanie drzewa strefy ssawnej z wyznaczonymi strumieniami $\dot{m}_i$ i entalpiami $h_{\text{par,wyl},i}$ oraz wyznaczenie zredukowanego strumienia sprężarki dla $N_{\text{akt}}$ czynnych parowników:
     $$\dot{m}_{\text{spr}} = \begin{cases} \sum_{i=1}^{N_{\text{akt}}} \dot{m}_i & \text{dla } N_{\text{akt}} \le 1 \\ \max\!\left(\max_{1 \le i \le N_{\text{akt}}} \dot{m}_i,\; f_{\text{jedn,ss}} \sum_{i=1}^{N_{\text{akt}}} \dot{m}_i\right) & \text{dla } N_{\text{akt}} \ge 2 \end{cases}$$
   * Przejście przez sprężarkę do ciśnienia początkowego strefy tłocznej $p_{\text{tł,start}}$:
     $$h_{\text{tł,start}} = h_{\text{ss,koniec}} + \frac{h(p_{\text{tł,start}},\; s_{\text{ss,koniec}}) - h_{\text{ss,koniec}}}{\eta_s}, \qquad P_{\text{spr}} = \dot{m}_{\text{spr}}\left(h_{\text{tł,start}} - h_{\text{ss,koniec}}\right)$$
   * Rozwiązanie strefy tłocznej ze strumieniem $\dot{m}_{\text{spr}}$ i wyznaczenie obciążenia cieplnego skraplacza na końcu tłoczenia:
     $$Q_{\text{skr}} = \dot{m}_{\text{spr}}\left(h_{\text{tł,koniec}} - h_{\text{skr,wyl}}\right)$$
4. **Sytuacje brzegowe i awaryjne:**
   * Wskazanie czynnika `R744` ($\text{CO}_2$), `R717` (amoniak), strefy nośnika wtórnego albo ciśnienia roboczego $p \ge p_{\text{kryt}}$ w strefie należącej do obiegu chłodniczego przerywa walidację jawnym błędem zakresu czynników.
   * Różne czynniki w powiązanych strefach, zduplikowany klucz logiczny parownika lub brak odpowiadającego parownika między spiętą strefą cieczową i ssawną zgłaszają natychmiastowy błąd spójności topologii obiegu.
   * Utrata efektu chłodniczego ($h_{\text{par,wyl},i} \le h_{\text{ciecz,wyl},i}$) lub brak zbieżności pętli w $k_{\max}$ krokach zwraca jawny błąd niewykonalności bilansu cieplnego.
5. **Trwałość i zależności logiczne:**
   * Każda strefa pozostaje czystym grafem drzewiastym; strefy nieprzypisane do obiegu zachowują dotychczasowy, w pełni niezależny tryb obliczeń.

---

### Moduł 11.2 — Równoważenie hydrauliczne gałęzi ($K_v$, autorytet) oraz punkt graniczny zaworu rozprężnego

1. **Dane wejściowe i jednostki:**
   * Rozwiązana sieć strefy z wyznaczonymi ścieżkami od korzenia do liści, strumieniami masy $\dot{m}_i\,[\text{kg/s}]$, gęstościami końcowymi $\rho_i\,[\text{kg/m}^3]$, ciśnieniami końcowymi $p_{\text{koniec},i}\,[\text{Pa}]$ oraz całkowitymi spadkami ciśnienia na ścieżkach $\Delta p_{\text{ścieżka},i}\,[\text{Pa}]$.
   * **Dla obiegów wodnych i glikolowych:** opcjonalny dyspozycyjny spadek ciśnienia źródła $\Delta p_{\text{dysp,źródło}}\,[\text{Pa}]$ oraz minimalny wymagany spadek ciśnienia na całkowicie otwartym zaworze równoważącym $\Delta p_{\text{zaw,min}} \ge 0\,[\text{Pa}]$ (domyślnie $3000\,\text{Pa}$).
   * **Dla strefy cieczowej DX:** ciśnienia parowania przypisanych odbiorników $p_{\text{par},i}\,[\text{Pa}]$, opcjonalne spadki ciśnienia na rozdzielaczach cieczy $\Delta p_{\text{rozdz},i} \ge 0\,[\text{Pa}]$ (domyślnie $0\,\text{Pa}$) oraz minimalny wymagany spadek ciśnienia na punkcie rozprężnym $\Delta p_{\text{EXP,min}} > 0\,[\text{Pa}]$ (domyślnie $100\,000\,\text{Pa}$).
2. **Dane wyjściowe i gwarancje:**
   * **W obiegach wodno-glikolowych:** identyfikator gałęzi krytycznej, wymagana wysokość podnoszenia źródła $\Delta p_{\text{źródło,wym}}\,[\text{Pa}]$ oraz dla każdej aktywnej gałęzi nadwyżka ciśnienia do zdławienia $\Delta p_{\text{dław},i}\,[\text{Pa}]$, wymagany współczynnik przepływu $K_{v,\text{wym},i}\,[\text{m}^3/\text{h}]$ i autorytet zaworu $a_i \in [0;\; 1]\,[-]$.
   * **W strefie cieczowej DX (interfejs pod Fazę 4):** dla każdego aktywnego liścia dyspozycyjny spadek ciśnienia na punkcie rozprężnym $\Delta p_{\text{dysp,EXP},i}\,[\text{Pa}]$, dochłodzenie cieczy na dolocie $\Delta T_{\text{dochł,wyl},i}\,[\text{K}]$, strumień masy $\dot{m}_i\,[\text{kg/s}]$, moc chłodnicza $Q_{0,i}\,[\text{W}]$, równoważny jednofazowy współczynnik przepływu cieczy $K_{v,\text{ciecz},i}\,[\text{m}^3/\text{h}]$ oraz flaga poprawności warunków zasilania.
3. **Mechanizm wewnętrzny i wzory:**
   * Ścieżka krytyczna oraz wymagane ciśnienie odniesienia w obiegu wodno-glikolowym dla zbioru aktywnych liści $\mathcal{A}$:
     $$\Delta p_{\text{kryt}} = \max_{i \in \mathcal{A}} \Delta p_{\text{ścieżka},i}, \qquad \Delta p_{\text{źródło,wym}} = \Delta p_{\text{kryt}} + \Delta p_{\text{zaw,min}}$$
     $$\Delta p_{\text{ref}} = \begin{cases} \Delta p_{\text{dysp,źródło}} & \text{gdy zadano } \Delta p_{\text{dysp,źródło}} \\ \Delta p_{\text{źródło,wym}} & \text{w przeciwnym razie} \end{cases}$$
   * Nadwyżka ciśnienia na zaworze równoważącym oraz jego autorytet hydrauliczny:
     $$\Delta p_{\text{dław},i} = \Delta p_{\text{ref}} - \Delta p_{\text{ścieżka},i}, \qquad a_i = \frac{\Delta p_{\text{dław},i}}{\Delta p_{\text{ref}}}$$
     (przy $a_i < 0{,}25$ generowane jest ostrzeżenie o niskim autorytecie regulacyjnym).
   * Równanie współczynnika przepływu $K_v\,[\text{m}^3/\text{h}]$ w podstawowych jednostkach SI ($\dot{m}\,[\text{kg/s}]$, $\rho\,[\text{kg/m}^3]$, $\Delta p\,[\text{Pa}]$, odniesienie wody $\rho_0 = 1000\,\text{kg/m}^3$ przy $\Delta p_0 = 10^5\,\text{Pa}$):
     $$K_v = 36\,000 \cdot \frac{\dot{m}}{\sqrt{\rho \cdot \Delta p}}$$
   * Dyspozycyjny spadek ciśnienia w punkcie rozprężnym gałęzi cieczowej:
     $$\Delta p_{\text{dysp,EXP},i} = p_{\text{koniec},i} - p_{\text{par},i} - \Delta p_{\text{rozdz},i}$$
4. **Sytuacje brzegowe i awaryjne:**
   * Zadanie $\Delta p_{\text{dysp,źródło}} < \Delta p_{\text{kryt}}$ zgłasza błąd niewystarczającego ciśnienia dyspozycyjnego źródła z podaniem brakującej wartości w paskalach.
   * Gdy w gałęzi cieczowej wystąpi odparowanie przed zaworem ($\Delta T_{\text{dochł,wyl},i} \le 0\,\text{K}$) lub $\Delta p_{\text{dysp,EXP},i} \le 0\,\text{Pa}$, równoważne $K_{v,\text{ciecz},i}$ pozostaje nieokreślone, a gałąź zostaje oznaczona błędem zasilania zaworu rozprężnego; gdy $0 < \Delta p_{\text{dysp,EXP},i} < \Delta p_{\text{EXP,min}}$, zgłaszane jest ostrzeżenie o zbyt małym spadku ciśnienia na zaworze.
   * Dla gałęzi nieaktywnych ($\dot{m}_i = 0\,\text{kg/s}$) obliczenia $K_v$ są pomijane bez błędów numerycznych.
5. **Trwałość i zależności logiczne:**
   * Moduł jest całkowicie bezokienkowy, a współczynnik liczbowy $36\,000$ zachowuje ścisłą tożsamość algebraiczną ze stałą $1{,}296 \cdot 10^9 = 36\,000^2$ stosowaną w module strat miejscowych katalogu armatury.

---

### Moduł 11.3 — Wzmocniony auto-dobór średnic z uzasadnieniem odrzuceń sąsiadów i doborem całego obiegu

1. **Dane wejściowe i jednostki:**
   * Uporządkowany rosnąco według średnicy wewnętrznej $D_{\text{wew}}\,[\text{m}]$ typoszereg rur kandydujących, zbiór zablokowanych odcinków, budżet $\Delta T_{\text{sat}}\,[\text{K}]$ lub $\Delta p\,[\text{Pa}]$ oraz kryteria prędkości maksymalnej, minimalnego dochłodzenia i powrotu oleju na obciążeniu nominalnym i częściowym.
2. **Dane wyjściowe i gwarancje:**
   * Dla każdego aktywnego odcinka sieci: dobrana średnica (lub układ pionu podwójnego) oraz jawne zestawienie bezpośrednich sąsiadów z typoszeregu:
     * **sąsiad mniejszy (`-1 DN`)** — bezpośrednio poprzedzająca średnica w typoszeregu materiału,
     * **sąsiad większy (`+1 DN`)** — bezpośrednio następna średnica w typoszeregu materiału,
     wraz z wyliczonymi dla nich wskaźnikami $(\Delta p_{\text{tarcia}}/L\,[\text{Pa/m}],\; v_{\max,\text{nom}}\,[\text{m/s}],\; v_{\min,\text{część}}\,[\text{m/s}],\; \Delta T_{\text{sat}}\,[\text{K}])$ oraz jednoznacznymi kodami przyczyn odrzucenia.
   * Operacja automatycznego doboru całego spiętego obiegu chłodniczego wykonująca kaskadowo: dobór strefy cieczowej -> przeliczenie bilansu parowników -> dobór strefy ssawnej -> przeliczenie sprężarki -> dobór strefy tłocznej.
3. **Mechanizm wewnętrzny i wzory:**
   * Klasyfikacja przyczyn odrzucenia sąsiedniej średnicy:
     1. Przekroczenie dopuszczalnej prędkości maksymalnej: $v_{\max,\text{nom}} > v_{\text{limit}}$.
     2. Przekroczenie przydzielonego jednostkowego spadku ciśnienia lub budżetu $\Delta T_{\text{sat}}$ ścieżki.
     3. Powstanie gazu przewężeniowego (*flash gas*) lub spadek dochłodzenia poniżej wymaganego minimum $\Delta T_{\text{dochł,min}}$.
     4. Przekroczenie maksymalnego ciśnienia roboczego rury: $p_{\text{rob}} > p_{\max,\text{rury}}$.
     5. Brak powrotu oleju na obciążeniu nominalnym lub częściowym ($v < v_{\text{oil,min}}$ albo bezwymiarowy strumień gazu Wallisa $j_g^* < j_{g,\text{prog}}^*$).
     6. Przewymiarowanie średnicy (dla sąsiada `+1 DN`, który spełnia wszystkie ograniczenia fizyczne, lecz przegrywa z mniejszą rurą spełniającą budżet ze względu na większą pojemność wewnętrzną $V_{\text{wew}} = \frac{\pi D_{\text{wew}}^2}{4} L$ i większy ładunek czynnika).
4. **Sytuacje brzegowe i awaryjne:**
   * Gdy wybrana rura leży na krańcu typoszeregu (najmniejsza lub największa dostępna średnica), odpowiedni sąsiad przyjmuje wartość pustą z oznaczeniem granicy typoszeregu.
   * Dla odcinka z zablokowaną średnicą średnica pozostaje nienaruszona, natomiast diagnostyka sąsiadów `-1 DN` i `+1 DN` jest nadal obliczana informacyjnie przy aktualnym przepływie odcinka.
5. **Trwałość i zależności logiczne:**
   * Pełna kompatybilność z algorytmem doboru pionów podwójnych oraz brak zależności od interfejsu graficznego.

---

### Moduł 11.4 — Schemat dokumentu projektu w wersji 4 i higiena katalogu szablonów

1. **Dane wejściowe i jednostki:**
   * Plik lub słownik projektu JSON w wersjach schematu `0`, `1`, `2`, `3` lub `4`.
2. **Dane wyjściowe i gwarancje:**
   * Zwalidowany dokument projektu w wersji schematu `4` przechowujący definicje powiązanych obiegów chłodniczych, klucze logiczne urządzeń parownikowych oraz parametry równoważenia i punktów rozprężnych.
   * **Gwarancja cichej migracji `0..3 -> 4`:** wszystkie projekty z poprzednich wersji wczytują się bezbłędnie jako układy stref niezależnych (pusta krotka powiązanych obiegów) z pełnym zachowaniem geometrii 2D, podkładu architektonicznego i parametrów SI.
   * Oczyszczenie aktywnych list wyboru czynników oraz szablonów fabrycznych z `R744`, `R717` i trybu transkrytycznej chłodnicy gazu oraz spięcie fabrycznego szablonu trzystrefowego układu DX w żywy, powiązany obieg `R448A`.
3. **Mechanizm wewnętrzny i wzory:**
   * Rozszerzenie potoku migracji słownikowej do łańcucha `0 -> 1 -> 2 -> 3 -> 4` przed walidacją domenową.
   * Automatyczne czyszczenie więzów integralności przy edycji projektu: usunięcie strefy z projektu usuwa referencję do niej z powiązanego obiegu (a gdy w obiegu pozostaje mniej niż dwie strefy — usuwa niekompletne powiązanie obiegu).
4. **Sytuacje brzegowe i awaryjne:**
   * Próba wczytania lub utworzenia projektu zawierającego w aktywnej strefie wyłączone czynniki (`R744`, `R717`) lub flagę transkrytycznej chłodnicy gazu kończy się czytelnym błędem walidacji zakresu Fazy 2.
   * Wersja schematu $v > 4$ zgłasza natychmiastowy błąd nieobsługiwanej wersji dokumentu.
5. **Trwałość i zależności logiczne:**
   * Menedżer historii zmian (cofnij/ponów), autozapis ratunkowy oraz interfejs wiersza poleceń operują wyłącznie na schemacie wersji `4`.

---

### Moduł 11.5 — Pakiet walidacji krzyżowej rdzenia (HFC/HFO/HC oraz woda i glikole)

1. **Dane wejściowe i jednostki:**
   * Zamrożony zestaw przypadków referencyjnych w jednostkach SI obejmujący:
     * czynniki chłodnicze: `R134a` (jednorodny HFC), `R448A` (mieszanina zeotropowa z poślizgiem), `R410A` (wysokociśnieniowy HFC) oraz `R290` (węglowodór),
     * nośniki pośrednie: czystą wodę, wodny roztwór glikolu etylenowego `MEG 30%` masowo oraz glikolu propylenowego `MPG 35%` masowo.
2. **Dane wyjściowe i gwarancje:**
   * Deterministyczny zestaw testów wzorcowych potwierdzający zgodność obliczeń własności termofizycznych, hydrauliki jednofazowej (nieściśliwej i ściśliwej), przepływu dwufazowego, kryterium powrotu oleju, równoważenia $K_v$ oraz sprzężonego bilansu trzystrefowego w zdefiniowanych pasmach tolerancji.
3. **Mechanizm wewnętrzny i wzory:**
   * Weryfikacja błędu względnego względem zamrożonych wartości referencyjnych:
     $$\varepsilon_{\text{wzgl}} = \frac{|x_{\text{obl}} - x_{\text{ref}}|}{|x_{\text{ref}}|}$$
     z progami akceptacji: $\varepsilon_{\text{wzgl}} \le 0{,}5\%$ dla stanów termodynamicznych, własności glikoli, równania Darcy-Weisbacha i $K_v$, $\varepsilon_{\text{wzgl}} \le 2{,}0\%$ dla gradientów dwufazowych i sprzężonego obiegu oraz $\le 10^{-9}$ dla tożsamości zachowania masy i entalpii na węzłach rozgałęzień.
4. **Sytuacje brzegowe i awaryjne:**
   * Przekroczenie dowolnego progu tolerancji przerywa bramkę jakości przed rozpoczęciem prac nad interfejsem w Fazie 3.
5. **Trwałość i zależności logiczne:**
   * Zestaw testów działa całkowicie bezokienkowo i nie zależy od warstwy interfejsu użytkownika.

---

## 3. Harmonogram realizacji: Podział na Sesje, Programistów i Testera

### Sesja 1 — Równoważenie $K_v$, uzasadnienia odrzuceń sąsiadów oraz blokada $\text{CO}_2$/$\text{NH}_3$ w formularzach
* **Krok 1A (Programista A — równolegle z 1B):** Nowy bezokienkowy moduł równoważenia gałęzi wodno-glikolowych ($K_v$, autorytet zaworu, nadwyżka $\Delta p$) i warunków punktu rozprężnego cieczy DX wraz z testami celowanymi.
* **Krok 1B (Programista B — równolegle z 1A):** Rozbudowa auto-doboru odcinka i sieci o karty porównawcze sąsiadów `-1 DN` i `+1 DN` z kodami odrzuceń oraz oczyszczenie list popularnych czynników i kart urządzeń z `R744`, `R717` i trybu transkrytycznej chłodnicy gazu.

### Sesja 2 — Sprzężony obieg chłodniczy (`ciecz` + `ssanie` + `tłoczenie`) i schemat projektu wersji 4
* **Krok 2A (Programista A):** Rozbudowa modelu projektu o definicję powiązanego obiegu, klucze logiczne parowników, parametry równoważenia, walidację wykluczającą `R744`/`R717`/stany nadkrytyczne, cichą migrację `0..3 -> 4` oraz spięty obiegowo szablon trzystrefowy `R448A`.
* **Krok 2B (Programista A — po zakończeniu 2A):** Bezokienkowy wykonawca obliczeń i auto-doboru spiętego obiegu chłodniczego oraz integracja wyników równoważenia $K_v$ i punktów rozprężnych z raportem projektu.

### Sesja 3 — Pakiet walidacji krzyżowej, niezależny odbiór QA i wydanie `v0.10.0-core`
* **Krok 3A (Programista A):** Wdrożenie zamrożonego pakietu walidacji krzyżowej rdzenia dla `R134a`, `R448A`, `R410A`, `R290`, wody oraz glikoli `MEG 30%` i `MPG 35%`.
* **Krok 3B (Tester — niezależne QA w trybie ślepego startu, higiena skryptów i zbiorczy odbiór Fazy 2):**
  1. Niezależne testy dla spiętego obiegu z niezerowym strumieniem ciepła $Q_{\text{ot}}$ na rurociągu cieczowym, równoważenia $K_v$ gałęzi glikolowych, blokady `R744`/`R717`, migracji `v3 -> v4` oraz uzasadnień sąsiadów `-1 DN` / `+1 DN`.
  2. Naprawa obsługi katalogów w skrypcie metryk, pełna równoległa bramka odbiorcza bez pominięć, kontrola lintera i spójności mapy kodu.
* **Zamknięcie Fazy 2 (Boss):** Aktualizacja dziennika projektu, zatwierdzenie zmian w repozytorium i nałożenie znacznika wydania `v0.10.0-core`.
