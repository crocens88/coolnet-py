# ZESZYT TEMATYCZNY 09: AUTOMATYZACJA INŻYNIERSKA, FIZYKA IZOLACJI, ZGODNOŚĆ NORMOWA I PODKŁAD ARCHITEKTONICZNY (FAZA ALFA)

## 1. Cel i granice architektoniczne Fazy Alfa

Niniejszy zeszyt definiuje czysto koncepcyjną logikę pięciu filarów Fazy Alfa (Etapy A1–A5):
1. przejścia od surowych warunków brzegowych ($\text{kg/s}$, $\text{J/kg}$, $\text{W}$) do naturalnych **kart parametrów technologicznych urządzeń i rurociągów**,
2. fizyki **izolacji cieplnej i ochrony przed wykraplaniem pary wodnej**,
3. **automatycznego doboru średnic całej sieci rozgałęzionej** z obsługą zablokowanych odcinków i pionów podwójnych,
4. deterministycznej oceny **zgodności normowej EN 378, F-gaz (UE 2024/573) oraz dyrektywy ciśnieniowej PED (2014/68/UE)**,
5. **skalowanego podkładu architektonicznego 2D** z bezpiecznym kadrowaniem pamięciowym i narzędziem miarki długości rzeczywistej.

Obowiązuje żelazna zasada: cała matematyka i logika decyzyjna działa bezokienkowo w podstawowym układzie SI, a każdy moduł implementacyjny zachowuje zwięzłość poniżej 400 linii kodu.

---

## 2. Moduł A: Fizyka izolacji cieplnej rurociągu, wymiana ciepła z otoczeniem i punkt rosy

### (1) Dane wejściowe i jednostki
- Średnica zewnętrzna rury przewodowej $D_{\text{zew}} > 0\ [\text{m}]$ oraz opcjonalnie średnica wewnętrzna $D_{\text{wew}} \in (0, D_{\text{zew}})\ [\text{m}]$ i współczynnik przewodzenia ciepła materiału ścianki rury $\lambda_{\text{śc}} > 0\ [\text{W/(m}\cdot\text{K)}]$ (istotny dla grubościennych rur z tworzyw sztucznych; dla metali pomijalny).
- Długość fizyczna odcinka $L > 0\ [\text{m}]$.
- Średnia temperatura robocza płynu wewnątrz rury $T_{\text{płyn}} \in [50, 600]\ [\text{K}]$.
- Parametry powietrza otaczającego: temperatura $T_{\text{ot}} \in [228.15, 333.15]\ [\text{K}]$ ($[-45^\circ\text{C}, +60^\circ\text{C}]$), wilgotność względna wyrażona ułamkiem $\varphi_{\text{RH}} \in (0, 1]$ oraz prędkość ruchu powietrza $v_{\text{pow}} \in [0, 50]\ [\text{m/s}]$ (lub jawnie zadany współczynnik przejmowania ciepła na zewnątrz $h_{\text{zew}} > 0\ [\text{W/(m}^2\cdot\text{K)}]$).
- Parametry otuliny izolacyjnej: grubość ścianki izolacji $s_{\text{iz}} \in [0, 0.5]\ [\text{m}]$, współczynnik przewodzenia ciepła izolacji w temperaturze pracy $\lambda_{\text{iz}} > 0\ [\text{W/(m}\cdot\text{K)}]$ oraz wymagany zapas bezpieczeństwa od punktu rosy $\Delta T_{\text{marg,rosa}} \ge 0\ [\text{K}]$ (domyślnie $0.5\ \text{K}$).

### (2) Dane wyjściowe i gwarancje
- Średnica zewnętrzna rury z izolacją $D_{\text{iz}}\ [\text{m}]$, opory cieplne jednostkowe $[\text{(m}\cdot\text{K)/W}]$, gęstość liniowa strumienia ciepła $q_L\ [\text{W/m}]$ oraz całkowity strumień ciepła z otoczenia do płynu $\dot{Q}_{\text{ot}}\ [\text{W}]$ (dodatni przy zysku ciepła przez zimny rurociąg, ujemny przy oddawaniu ciepła przez gorący rurociąg tłoczny).
- Temperatura zewnętrznej powierzchni izolacji (lub gołej rury) $T_{\text{pow}}\ [\text{K}]$, zawsze spełniająca niezmiennik $\min(T_{\text{płyn}}, T_{\text{ot}}) \le T_{\text{pow}} \le \max(T_{\text{płyn}}, T_{\text{ot}})$.
- Temperatura punktu rosy powietrza $T_{\text{rosy}}\ [\text{K}]$, rzeczywisty zapas powierzchni od wykraplania $\Delta T_{\text{rosa}} = T_{\text{pow}} - T_{\text{rosy}}\ [\text{K}]$, flaga kondensacji i flaga zachowania wymaganego marginesu.
- Najmniejsza standardowa grubość izolacji z szeregu handlowego $(9, 13, 19, 25, 32, 40, 50\ \text{mm})$ gwarantująca brak wykraplania z zadanym marginesem.

### (3) Mechanizm wewnętrzny i wzory krok po kroku
1. **Współczynnik przejmowania ciepła na powierzchni zewnętrznej (konwekcja + promieniowanie):** jeśli nie podano wartości nadpisanej, wyznaczany jest z zależności inżynierskiej zgodnej z warunkami halowymi ($v_{\text{pow}} = 0 \implies 8.5\ \text{W/(m}^2\cdot\text{K)}$) i zewnętrznymi:
   $$h_{\text{zew}} = 8.5 + 4.2 \cdot v_{\text{pow}}^{0.8} \quad [\text{W/(m}^2\cdot\text{K)}]$$
2. **Jednostkowe opory cieplne cylindryczne (z zachowawczym założeniem $T_{\text{śc,wew}} = T_{\text{płyn}}$):**
   $$D_{\text{iz}} = D_{\text{zew}} + 2 s_{\text{iz}}$$
   $$R'_{\text{śc}} = \begin{cases} \dfrac{\ln(D_{\text{zew}} / D_{\text{wew}})}{2 \pi \lambda_{\text{śc}}} & \text{gdy podano } \lambda_{\text{śc}} \text{ i } D_{\text{wew}} \\ 0 & \text{w przeciwnym razie} \end{cases}$$
   $$R'_{\text{iz}} = \begin{cases} \dfrac{\ln(D_{\text{iz}} / D_{\text{zew}})}{2 \pi \lambda_{\text{iz}}} & \text{gdy } s_{\text{iz}} > 0 \\ 0 & \text{gdy } s_{\text{iz}} = 0 \end{cases}, \qquad R'_{\text{zew}} = \frac{1}{\pi D_{\text{iz}} h_{\text{zew}}}$$
   $$R'_{\text{całk}} = R'_{\text{śc}} + R'_{\text{iz}} + R'_{\text{zew}} \quad [\text{(m}\cdot\text{K)/W}]$$
3. **Strumień ciepła i temperatura powierzchni zewnętrznej:**
   $$q_L = \frac{T_{\text{ot}} - T_{\text{płyn}}}{R'_{\text{całk}}} \quad [\text{W/m}], \qquad \dot{Q}_{\text{ot}} = q_L \cdot L \quad [\text{W}]$$
   $$T_{\text{pow}} = T_{\text{ot}} - q_L \cdot R'_{\text{zew}} \quad [\text{K}]$$
4. **Temperatura punktu rosy (równanie Alduchova-Eskridge'a / Magnusa dla $t_{\text{ot}} = T_{\text{ot}} - 273.15$):**
   $$\gamma = \ln(\varphi_{\text{RH}}) + \frac{17.625 \cdot t_{\text{ot}}}{243.04 + t_{\text{ot}}}, \qquad T_{\text{rosy}} = 273.15 + \frac{243.04 \cdot \gamma}{17.625 - \gamma} \quad [\text{K}]$$
5. **Kryterium przeciwroszeniowe:** dla rurociągów chłodniejszych od otoczenia ($T_{\text{płyn}} < T_{\text{ot}}$) kondensacja zachodzi, gdy $T_{\text{pow}} \le T_{\text{rosy}}$, a warunek projektowy jest spełniony dla $T_{\text{pow}} - T_{\text{rosy}} \ge \Delta T_{\text{marg,rosa}}$. Dla rurociągów o $T_{\text{płyn}} \ge T_{\text{ot}}$ kondensacja wilgoci z powietrza nie zachodzi.

### (4) Sytuacje brzegowe i awaryjne
- **Fizyczna niemożliwość pasywnej ochrony przed rosą:** gdy wilgotność względna jest tak wysoka, że $T_{\text{ot}} - T_{\text{rosy}} \le \Delta T_{\text{marg,rosa}}$ przy $T_{\text{płyn}} < T_{\text{ot}}$, żadna skończona grubość izolacji nie osiągnie $T_{\text{pow}} \ge T_{\text{ot}}$, więc funkcja doboru nie wpada w pętlę nieskończoną, lecz zwraca brak rozwiązania w szeregu wraz z jawnym ostrzeżeniem fizycznym.
- Odrzucenie $\varphi_{\text{RH}} \le 0$ lub $\varphi_{\text{RH}} > 1$ (ochrona przed pomyłkowym podaniem procentów $60$ zamiast ułamka $0.60$).

### (5) Trwałość i zależności logiczne
- Odcinek rury w projekcie przechowuje albo tryb ręcznego $\dot{Q}_{\text{ot}}$, albo specyfikację izolacji (z dziedziczeniem domyślnych $T_{\text{ot}}, \varphi_{\text{RH}}, v_{\text{pow}}$ ze strefy). Długość izolacji trafia automatycznie do wyceny BOM.

---

## 3. Moduł B: Karty parametrów technologicznych elementów instalacji

### (1) Dane wejściowe i jednostki
Zamiast wymuszania na projektancie ręcznego przeliczania mocy chłodniczej na $\text{kg/s}$ i entalpię, każdy element na płótnie posiada własny zestaw parametrów inżynierskich (zapisywany w SI, edytowany w jednostkach użytkownika):

1. **Strefa rurociągowa (parametry globalne przy braku zaznaczenia):**
   - typ strefy, czynnik chłodniczy (lub glikol + stężenie), odniesienie nasycenia dla zeotropów (punkt rosy / wrzenia / środek),
   - warunki otoczenia strefy ($T_{\text{ot}}, \varphi_{\text{RH}}, v_{\text{pow}}$),
   - współczynnik jednoczesności odbiorników $\psi_{\text{jedn}} \in (0, 1]$, minimalny stopień obciążenia i tryb pracy częściowej,
   - kryteria dopuszczalne strefy ($\Delta T_{\text{sat,max}}$, $v_{\max}$, $\Delta T_{\text{sub,min}}$, gęstość oleju $\rho_{\text{olej}}$),
   - parametry pomieszczenia dla oceny normowej (kategoria dostępu, klasa lokalizacji, kubatura $V_{\text{pom}}$, detekcja wycieku, hermetyczność).
2. **Parownik / Chłodnica powietrza / Odbiornik chłodu:**
   - identyfikator, nazwa technologiczna, rzędna króćca $z\ [\text{m}]$, stan aktywności (`aktywny` / `rezerwowy`),
   - **tryb zadania wydajności:** (a) moc chłodnicza $\dot{Q}_0\ [\text{W}]$ + stan cieczy zasilającej ($T_{\text{ciecz}}$ lub dochłodzenie $\Delta T_{\text{sub}}$ przy zadanym ciśnieniu wysokim) + przegrzanie użyteczne $\Delta T_{\text{sh,uż}}$ (lub krotność recyrkulacji $n_{\text{rec}}$ w układach pompowych); (b) dla glikolu: moc $\dot{Q}_0$ + przyrost temperatury $\Delta T_{\text{glikol}}$ (albo strumień objętości $\dot{V}$); (c) bezpośredni strumień masy $\dot{m}\ [\text{kg/s}]$,
   - zadana temperatura odparowania $T_0\ [\text{K}]$ (lub ciśnienie minimalne na króćcu wylotowym),
   - minimalny udział obciążenia własnego odbiornika $f_{\min} \in (0, 1]$.
3. **Sprężarka / Zespół sprężarkowy:**
   - identyfikator, nazwa zespołu, rzędna króćca $z\ [\text{m}]$,
   - ciśnienie / temperatura ssania lub skraplania (odpowiednio dla roli odbiornika na ssaniu lub źródła na tłoczeniu),
   - dla króćca tłocznego: jawna temperatura gorącego gazu $T_{\text{tłocz}}$ **albo** sprawność izentropowa sprężania $\eta_{is} \in [0.35, 1.0]$ wraz ze stanem ssania, z której wyznaczana jest entalpia i temperatura tłoczenia:
     $$h_{\text{tłocz}} = h_{\text{ss}} + \frac{h(p_{\text{tłocz}}, s_{\text{ss}}) - h_{\text{ss}}}{\eta_{is}}$$
   - minimalny stopień wysterowania zespołu sprężarkowego $f_{\min,\text{spr}} \in (0, 1]$ oraz udział cyrkulacji oleju $\text{OCR}\ [-]$.
4. **Skraplacz / Chłodnica gazu (*Gas Cooler*) / Zbiornik cieczy:**
   - identyfikator, nazwa, rzędna króćca wylotowego/wlotowego $z\ [\text{m}]$,
   - temperatura skraplania $T_k$ lub ciśnienie wysokie $p_{\text{high}}$ oraz dochłodzenie wyjściowe $\Delta T_{\text{sub}}$ (a dla pracy nadkrytycznej $\text{CO}_2$: ciśnienie chłodnicy gazu $p_{\text{gc}}$ i temperatura wyjściowa gazu $T_{\text{gc,out}}$),
   - opcjonalny wewnętrzny spadek ciśnienia wymiennika $\Delta p_{\text{wew}}$.
5. **Trójnik / Kolektor / Redukcja węzłowa:**
   - identyfikator, opis, rzędna $z\ [\text{m}]$, wariant kształtki węzłowej (`trójnik prosty`, `trójnik redukcyjny`, `kolektor`, `redukcja przelotowa`), kąt stożka zwężki $\theta \in (0^\circ, 180^\circ]$ oraz flaga automatycznego doliczania oporów zmian przekroju.
6. **Zawór / Element liniowy w węźle lub na odcinku:**
   - identyfikator, funkcja technologiczna (`odcinający`, `zwrotny`, `elektrozawór`, `filtr-osuszacz`, `wziernik`, `regulacyjny`), tryb oporu ($K_v$, $\zeta$, $L_{\text{eq}}/D$, stałe $\Delta p$), maksymalne ciśnienie dopuszczalne $PS\ [\text{Pa}]$.
7. **Odcinek rurociągu:**
   - materiał i wymiar katalogowy rury + **flaga blokady średnicy (`zablokowana` / `swobodna`)** chroniąca wybrany odcinek przed zmianą podczas automatycznego doboru sieci,
   - długość fizyczna $L\ [\text{m}]$, różnica wysokości $\Delta z\ [\text{m}]$ (z rzędnych węzłów lub nadpisana ręcznie), układ pionu (`pojedynczy` / `podwójny`),
   - wykaz armatury zamontowanej, dodatkowy $\zeta_{\text{dod}}$ oraz parametry izolacji cieplnej (Moduł A).

### (2) Dane wyjściowe i gwarancje
- Jednoznaczne, deterministyczne odwzorowanie parametrów technologicznych wszystkich elementów strefy na wejście solvera sieciowego (strumienie masy w liściach, ciśnienia i entalpie brzegowe, zyski/straty ciepła $\dot{Q}_{\text{ot}}$ na odcinkach).
- Pełna kompatybilność wsteczna ze starymi plikami projektu z Fazy Pre-Alfa (brakujące karty elementów uzupełniane są wartościami domyślnymi bez zmiany wyników istniejących sieci).

### (3) Mechanizm wewnętrzny i wzory krok po kroku
1. **Przeliczenie mocy chłodniczej parownika na strumień masy czynnika:**
   - Obieg podkrytyczny lub nadkrytyczny DX: $h_{\text{in}}$ równe entalpii cieczy/płynu przed elementem rozprężnym (izentalpowe dławienie), $h_{\text{out}} = h(p_0, T_{\text{rosy}}(p_0) + \Delta T_{\text{sh,uż}})$, skąd $\dot{m} = \dot{Q}_0 / (h_{\text{out}} - h_{\text{in}})$.
   - Obieg pompowy z krotnością recyrkulacji $n_{\text{rec}} \ge 1$: odparowany strumień $\dot{m}_{\text{par}} = \dot{Q}_0 / \Delta h_{\text{par}}$, całkowity strumień pompowany $\dot{m} = n_{\text{rec}} \cdot \dot{m}_{\text{par}}$.
   - Obieg glikolowy/wodny: $\dot{m} = \dot{Q}_0 / (c_p(T_{\text{śr}}) \cdot \Delta T_{\text{glikol}})$ lub $\dot{m} = \rho(T_{\text{śr}}) \cdot \dot{V}$.
2. **Uwzględnienie współczynnika jednoczesności na kolektorach zbiorczych:** dla węzła skupiającego $k \ge 2$ aktywnych gałęzi odbiorczych, opcjonalny współczynnik jednoczesności strefy $\psi_{\text{jedn}} \in (0, 1]$ skaluje strumień nominalny na wspólnych odcinkach głównych przy zachowaniu $100\%$ strumienia na pojedynczych odejściach do odbiorników.

### (4) Sytuacje brzegowe i awaryjne
- Brak dodatniego efektu chłodniczego ($h_{\text{out}} \le h_{\text{in}}$ przy zbyt wysokiej temperaturze cieczy bez dochłodzenia): czytelny błąd walidacji wskazujący konkretny parownik i pole temperatury cieczy.
- Niekompletne dane technologiczne podczas szkicowania schematu: strefa otrzymuje status *Szkic niegotowy do obliczeń* z dokładną listą brakujących pól w Centrum Diagnostyki, bez awarii aplikacji.

### (5) Trwałość i zależności logiczne
- Podniesienie wersji schematu pliku projektu do `2` z automatycznym migratorem podnoszącym pliki wersji `0` i `1` w locie przy odczycie.

---

## 4. Moduł C: Automatyczny dobór średnic całej sieci rozgałęzionej i piony podwójne

### (1) Dane wejściowe i jednostki
- Zwalidowana topologicznie strefa drzewiasta wraz z wyznaczonym bilansem strumieni masy (nominalnych i minimalnych), warunkami termodynamicznymi i wybranym typoszeregiem materiałowym rur z katalogu.
- Flagi blokady średnicy na poszczególnych odcinkach oraz dopuszczalny budżet całkowitego spadku temperatury nasycenia strefy $\Delta T_{\text{sat,budżet}}\ [\text{K}]$ (lub spadku ciśnienia $\Delta p_{\text{budżet}}\ [\text{Pa}]$ dla glikolu).

### (2) Dane wyjściowe i gwarancje
- Nowy stan strefy z dobranymi średnicami dla wszystkich niezablokowanych odcinków (wykonywany jako jedna atomowa transakcja na stosie cofania zmian).
- Wykaz odcinków pionowych wznoszących wymagających układu podwójnego pionu (*double riser*: mały pion na obciążenie częściowe + pion bocznikowy na pełne obciążenie) wraz z obliczonym podziałem strumieni.
- Raport podsumowujący zbieżność doboru, osiągnięty $\Delta T_{\text{sat}}$ na ścieżce krytycznej oraz listę odcinków, dla których w danym typoszeregu brak rury spełniającej wszystkie kryteria jednocześnie.

### (3) Mechanizm wewnętrzny i wzory krok po kroku
1. **Alokacja jednostkowego gradientu spadku ciśnienia na ścieżkach:** dla każdej ścieżki od korzenia do liścia o łącznej długości zastępczej $L_{\text{ścieżka}}$ (z uwzględnieniem już zamrożonych spadków na odcinkach zablokowanych kłódką) wyznaczany jest dopuszczalny gradient liniowy:
   $$j_{\text{dop}} = \frac{\Delta p_{\text{dop}}(\Delta T_{\text{sat,budżet}}) - \Delta p_{\text{zablok}} - \Delta p_{\text{stat,nieunikn}}}{L_{\text{swobodna}} \cdot (1 + \xi_{\text{arm}})}$$
2. **Krok lokalnego doboru wstępnego:** dla każdego niezablokowanego odcinka wybierana jest najmniejsza średnica z typoszeregu spełniająca jednocześnie: ciśnienie maksymalne $PS \ge p_{\text{rob}}$, prędkość $v_{\text{nom}} \le v_{\max}$, jednostkowy spadek tarcia $\le j_{\text{dop}}$ oraz kryterium porywania oleju (jeśli brak pojedynczej średnicy łączącej $v_{\max}$ na maksimum i powrót oleju na minimum dla pionu wznoszącego — rejestrowana jest rekomendacja podwójnego pionu, a do głównego drzewa wpisywana jest średnica zapewniająca dopuszczalny spadek nominalny z jawnym oznaczeniem układu podwójnego).
3. **Krok weryfikacji i korekty globalnej na pełnym solverze sieciowym:** po przypisaniu średnic uruchamiany jest pełny iteracyjny solver strefowy. Jeżeli na ścieżce krytycznej przekroczono $\Delta T_{\text{sat,budżet}}$ (skutek oporów miejscowych i zmian gęstości), algorytm w pętli zachłannej powiększa o jeden stopień niezablokowany odcinek należący do ścieżki krytycznej o największym udziale strat tarcia $\Delta p_{\text{tarcie},e}$, o ile powiększenie nie łamie powrotu oleju w warunkach nominalnych (maksymalnie do wyczerpania typoszeregu).

### (4) Sytuacje brzegowe i awaryjne
- Wszystkie odcinki na ścieżce krytycznej mają założoną blokadę średnicy: algorytm nie zmienia żadnej zablokowanej rury i zwraca raport o niemożności dotrzymania budżetu przy obecnych blokadach.
- Zbyt mały typoszereg (np. bardzo duża moc na miedzi calowej zamiast stali): wskazanie odcinka przekraczającego zakres katalogu bez przerwania doboru pozostałych gałęzi.

### (5) Trwałość i zależności logiczne
- Dobór modyfikuje migawki rur na niezablokowanych krawędziach strefy w ramach jednej operacji `Undo/Redo`, dzięki czemu inżynier może jednym skrótem `Ctrl+Z` wrócić do poprzednich średnic.

---

## 5. Moduł D: Ocena zgodności normowej — EN 378, F-gaz (UE 2024/573) i dyrektywa PED (2014/68/UE)

### (1) Dane wejściowe i jednostki
- Czynnik roboczy strefy/projektu, obliczona masa ładunku czynnika $m_{\text{ład}}\ [\text{kg}]$ (z opcją doliczenia ładunku w wymiennikach i zbiorniku $m_{\text{urz}}\ [\text{kg}]$ zadawanego przez użytkownika, bo normy EN 378 i F-gaz oceniają całkowity ładunek obiegu!).
- Parametry pomieszczenia i szczelności: kategoria dostępu (`a` ogólnodostępna, `b` nadzorowana, `c` wyłącznie osoby upoważnione / maszynownia), klasa lokalizacji układu (`I`, `II`, `III`, `IV`), kubatura najmniejszego pomieszczenia $V_{\text{pom}} > 0\ [\text{m}^3]$, flaga układu hermetycznie zamkniętego oraz flaga zainstalowanego stałego systemu detekcji wycieków.
- Dla każdego odcinka rurociągu (lub zagregowanej grupy średnic): najwyższe dopuszczalne ciśnienie projektowe $PS\ [\text{Pa}]$ (przeliczane na $\text{bar}$: $PS_{\text{bar}} = PS / 10^5$) oraz wymiar nominalny $DN\ [-]$ wyznaczony z wymiaru rury.

### (2) Dane wyjściowe i gwarancje
- Klasyfikacja czynnika: grupa bezpieczeństwa ISO 817 / EN 378 (`A1`, `A2L`, `A2`, `A3`, `B1`, `B2L`, `B2`, `B3`), grupa płynu wg PED (`Grupa 1` — płyny niebezpieczne, w tym wszystkie czynniki palne A2L/A2/A3 i toksyczne B, jak R290, R717, R32, R1234yf, R1234ze(E), R454C; `Grupa 2` — pozostałe, jak R744, R134a, R448A, R449A, glikole, woda) oraz współczynnik $\text{GWP}_{100}$.
- Wynik kontroli limitu ładunku wg EN 378-1: maksymalny dopuszczalny ładunek $m_{\max}\ [\text{kg}]$ (lub status *bez limitu kubaturowego* dla maszynowni klasy III w dostępie `c`), stopień wykorzystania limitu $m_{\text{całk}} / m_{\max}$ oraz werdykt zgodności.
- Wynik oceny F-gaz (Rozporządzenie UE 2024/573): ekwiwalent $\text{CO}_2\text{e}\ [\text{t}]$, obowiązek rejestru CRO, obowiązek stałego systemu detekcji wycieków oraz maksymalny interwał kontroli szczelności w miesiącach (`brak`, `24`, `12`, `6` lub `3` miesiące) — z rozróżnieniem progów $\text{t CO}_2\text{e}$ dla Załącznika I (HFC) oraz progów masowych $\text{kg}$ ($1 / 10 / 100\ \text{kg}$, hermetyczne $2\ \text{kg}$) dla nienasyconych HFO z Załącznika II Sekcja 1!
- Tabela kategoryzacji ciśnieniowej wszystkich rurociągów wg Załącznika II dyrektywy PED 2014/68/UE (`Poza zakresem PED`, `Art. 4 ust. 3 — dobra praktyka inżynierska SEP`, `Kategoria I`, `Kategoria II`, `Kategoria III`) wraz z najwyższą kategorią całego rurociągu projektu.

### (3) Mechanizm wewnętrzny i wzory krok po kroku
1. **Limit ładunku EN 378-1 dla przestrzeni przebywania ludzi (klasy I i II):**
   - Ograniczenie toksyczności / uduszenia: $m_{\text{toks}} = C_{\text{prakt}} \cdot V_{\text{pom}}$.
   - Ograniczenie palności (gdy czynnik posiada dolną granicę wybuchowości $\text{LFL}\ [\text{kg/m}^3]$): bazowy limit stężeniowy $0.20 \cdot \text{LFL} \cdot V_{\text{pom}}$ z górnym pułapem normowym dla danej grupy i kategorii dostępu (np. dla grupy `A3`: $1.5\ \text{kg}$ w dostępie `a`, $2.5\ \text{kg}$ w `b`, $10.0\ \text{kg}$ w `c`; dla `A2L`: $39 \cdot \text{LFL}$ bez dodatkowych zabezpieczeń lub $195 \cdot \text{LFL}$ z dodatkowymi środkami bezpieczeństwa). Limit wypadkowy wynosi $m_{\max} = \min(m_{\text{toks}}, m_{\text{paln}})$.
2. **Harmonogram kontroli szczelności F-gaz (UE 2024/573 Art. 5):**
   - *Załącznik I (HFC i mieszaniny HFC):* próg wejścia $5\ \text{t CO}_2\text{e}$ ($10\ \text{t}$ dla układów hermetycznych); przedziały $[5, 50) \to 12\ \text{mies.}$, $[50, 500) \to 6\ \text{mies.}$, $\ge 500 \to 3\ \text{mies.}$ (oraz obowiązkowa stała detekcja od $500\ \text{t CO}_2\text{e}$).
   - *Załącznik II Sekcja 1 (HFO, np. R1234yf, R1234ze(E)):* próg wejścia $1\ \text{kg}$ ($2\ \text{kg}$ dla hermetycznych); przedziały $[1, 10)\ \text{kg} \to 12\ \text{mies.}$, $[10, 100)\ \text{kg} \to 6\ \text{mies.}$, $\ge 100\ \text{kg} \to 3\ \text{mies.}$ (oraz obowiązkowa stała detekcja od $100\ \text{kg}$).
   - Obecność stałego systemu detekcji wycieków wydłuża interwał dwukrotnie ($12 \to 24$, $6 \to 12$, $3 \to 6\ \text{mies.}$).
3. **Kategoryzacja rurociągów wg PED 2014/68/UE (dla $PS_{\text{bar}} > 0.5$):**
   - Wszystkie czynniki chłodnicze o prężności par w najwyższej temperaturze dopuszczalnej przekraczającej $0.5\ \text{bar}$ nadciśnienia podlegają wykresom dla **gazów** (nawet na odcinku cieczowym!); wodne roztwory glikoli i woda w układach chłodniczych ($T_{\max} \le 110^\circ\text{C}$) podlegają wykresom dla **cieczy**.
   - **Wykres 6 (Gazy, Grupa 1 — np. R290, R717, R32, R1234ze, R454C):**
     - $DN \le 25 \implies \text{Art. 4 ust. 3 (SEP)}$;
     - $25 < DN \le 100 \text{ oraz } PS_{\text{bar}} \cdot DN \le 1000 \implies \text{Kat. I}$;
     - $(25 < DN \le 350 \text{ oraz } 1000 < PS_{\text{bar}} \cdot DN \le 3500) \text{ lub } (100 < DN \le 350 \text{ oraz } PS_{\text{bar}} \cdot DN \le 1000) \implies \text{Kat. II}$;
     - $DN > 350 \text{ lub } (DN > 25 \text{ oraz } PS_{\text{bar}} \cdot DN > 3500) \implies \text{Kat. III}$.
   - **Wykres 7 (Gazy, Grupa 2 — np. R744, R448A, R449A, R134a, R410A):**
     - $DN \le 32 \text{ lub } PS_{\text{bar}} \cdot DN \le 1000 \implies \text{Art. 4 ust. 3 (SEP)}$;
     - $DN > 32 \text{ oraz } 1000 < PS_{\text{bar}} \cdot DN \le 3500 \implies \text{Kat. I}$;
     - $DN > 250 \text{ oraz } PS_{\text{bar}} \cdot DN > 5000 \implies \text{Kat. III}$;
     - pozostałe przypadki ($DN > 32 \text{ oraz } PS_{\text{bar}} \cdot DN > 3500$ poza Kat. III) $\implies \text{Kat. II}$.
   - **Wykres 9 (Ciecze, Grupa 2 — woda, glikole MEG/MPG):**
     - $DN \le 200 \text{ lub } PS_{\text{bar}} \le 10 \text{ lub } PS_{\text{bar}} \cdot DN \le 5000 \implies \text{Art. 4 ust. 3 (SEP)}$;
     - $DN > 200 \text{ oraz } PS_{\text{bar}} > 500 \implies \text{Kat. II}$;
     - $DN > 200 \text{ oraz } 10 < PS_{\text{bar}} \le 500 \text{ oraz } PS_{\text{bar}} \cdot DN > 5000 \implies \text{Kat. I}$.

### (4) Sytuacje brzegowe i awaryjne
- Nieznany lub niestandardowy czynnik spoza słownika normowego: moduł nie przerywa pracy z błędem krytycznym, lecz wymaga jawnego podania grupy bezpieczeństwa i grupy PED lub oznacza ocenę normową statusem *Wymaga ręcznej weryfikacji karty charakterystyki*.
- Rurociąg niskociśnieniowy o $PS_{\text{bar}} \le 0.5$: klasyfikowany jako *Poza zakresem dyrektywy PED*.

### (5) Trwałość i zależności logiczne
- Dodatkowy ładunek urządzeń ($m_{\text{urz}}$) oraz parametry pomieszczenia zapisywane są w konfiguracji strefy projektu.

---

## 6. Moduł E: Skalowany podkład architektoniczny 2D i miarka długości rzeczywistej

### (1) Dane wejściowe i jednostki
- Plik obrazu rastrowego podkładu (PNG/JPG) o wymiarach $(W_{\text{obr}}, H_{\text{obr}})\ [\text{px}]$, punkt zaczepienia lewego górnego narożnika w układzie świata płótna $(x_0, y_0)$, skala rysunkowa $k_{w/\text{px}} > 0$ (jednostki świata na piksel obrazu), współczynnik krycia $\alpha_{\text{krycie}} \in [0.05, 1.0]$ oraz flagi widoczności i blokady.
- Dane kalibracji: dwa punkty wskazane na płótnie $P_1, P_2$ oraz znana odległość rzeczywista między nimi na rzucie budowlanym $d_{\text{rzecz}} > 0\ [\text{m}]$.
- Kolejne wierzchołki łamanej pomiarowej miarki $M_0, M_1, \dots, M_m$ na płótnie.

### (2) Dane wyjściowe i gwarancje
- Współczynnik skali metrycznej podkładu $s_m\ [\text{m / jedn. świata}]$ przeliczający odległości na płótnie na metry rzeczywiste.
- Bezpieczny plan wycięcia widocznego kadru obrazu (*viewport crop*): prostokąt źródłowy w pikselach obrazu oraz docelowy rozmiar i punkt zakotwiczenia na ekranie — gwarantujący, że przy dużym powiększeniu nigdy nie jest skalowana cała bitmapa podkładu poza obszarem okna.
- Zmierzona długość rzeczywista łamanej miarki $L_{\text{pomiar}}\ [\text{m}]$ przekazywana do wybranego odcinka rurociągu wyłącznie na jawne zatwierdzenie użytkownika (z wpisem na stos cofania zmian).

### (3) Mechanizm wewnętrzny i wzory krok po kroku
1. **Kalibracja dwupunktowa:** dla odległości w układzie świata $d_w = \|P_2 - P_1\|_2 > 10^{-6}$ wyznaczany jest przelicznik metryczny:
   $$s_m = \frac{d_{\text{rzecz}}}{d_w} \quad [\text{m / jedn. świata}]$$
2. **Odwzorowanie piksel obrazu $\leftrightarrow$ świat płótna:**
   $$x_w = x_0 + u \cdot k_{w/\text{px}}, \qquad y_w = y_0 + v \cdot k_{w/\text{px}}$$
3. **Wycinanie widocznego kadru przed skalowaniem:** prostokąt widoku ekranu $[0, W_s] \times [0, H_s]$ rzutowany jest przez odwrotną transformację kamery na świat płótna, a następnie na układ pikseli obrazu i przycinany do $[0, W_{\text{obr}}] \times [0, H_{\text{obr}}]$. Tylko ten widoczny podprostokąt jest skalowany do wymiaru ekranowego (z twardym ograniczeniem rozdzielczości bufora do $4096\ \text{px}$).
4. **Miarka wielopunktowa:** dla łamanej $M_0, \dots, M_m$ długość świata wynosi $L_w = \sum_{i=0}^{m-1} \|M_{i+1} - M_i\|_2$, a po kalibracji długość rzeczywista wynosi $L_{\text{pomiar}} = s_m \cdot L_w\ [\text{m}]$. Przesuwanie węzłów schematu po kalibracji nadal podlega nienaruszalnej regule z Zeszytu 08 (nie zmienia po cichu wcześniej wpisanych długości $L$ bez użycia akcji *Pobierz długość z podkładu / miarki*).

### (4) Sytuacje brzegowe i awaryjne
- Brak pliku obrazu pod zapisaną ścieżką przy otwarciu projektu na innym komputerze: projekt otwiera się bez błędu z komunikatem informacyjnym i opcją ponownego wskazania pliku podkładu, zachowując zapisaną kalibrację.
- Próba kalibracji z dwóch identycznych punktów ($d_w \le 10^{-6}$) lub niedodatniego wymiaru rzeczywistego: natychmiastowe odrzucenie walidacją.

### (5) Trwałość i zależności logiczne
- W pliku projektu zapisywana jest wyłącznie lekka metadana podkładu (ścieżka względna/bezwzględna, zaczepienie, skala, kalibracja $s_m$, krycie), bez osadzania wielomegowych bitmap wewnątrz JSON-a projektu.

---

## 7. Moduł F: Higiena warstwy okienkowej (aktualizacja w miejscu) i paczka wykonywalna

1. **Aktualizacja inspektora w miejscu (*in-place*):** przebudowa drzewa widżetów formularza następuje wyłącznie przy zmianie trybu/typu zaznaczonego obiektu. Przy zmianie jednostek wyświetlania, przeliczeniu w tle lub odświeżeniu wartości tego samego elementu aktualizowane są wyłącznie bufory tekstowe i etykiety symboli jednostek istniejących pól.
2. **Dystrybucja wykonywalna:** skrypt pakujący dołącza tablice termodynamiczne `CoolProp`, bibliotekę obrazów `Pillow`, dane fabryczne rur/armatury, domyślny cennik oraz szablony projektów, a test odbiorczy weryfikuje uruchomienie skompilowanego pliku wykonywalnego w trybie wsadowym bez udziału zewnętrznego środowiska Python.