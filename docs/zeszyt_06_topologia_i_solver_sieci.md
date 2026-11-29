# ZESZYT TEMATYCZNY 06: TOPOLOGIA STREFY CIŚNIENIA I SOLVER SIECI ROZGAŁĘZIONYCH

## 0. Cel i granice odpowiedzialności Zeszytu 06
Dokument definiuje kompletną logikę matematyczną, topologiczną i fizyczną rozwiązywania rozgałęzionych instalacji rurociągowych pracujących w obrębie **jednej niezależnej strefy ciśnienia** (strefa ssawna, tłoczna, cieczowa, dwufazowa, spływ skroplin lub obieg wtórnego nośnika ciepła).

* **Standard jednostek:** wszystkie obliczenia wewnętrzne, bilanse i warunki zbieżności realizowane są wyłącznie w podstawowych jednostkach układu SI: ciśnienie absolutne ($\text{Pa}$), temperatura ($\text{K}$), różnica temperatur ($\text{K}$), entalpia właściwa ($\text{J/kg}$), strumień masy ($\text{kg/s}$), moc cieplna ($\text{W}$), długość i rzędna wysokościowa ($\text{m}$), pole przekroju ($\text{m}^2$), objętość ($\text{m}^3$), gęstość ($\text{kg/m}^3$).
* **Czysty rozdział warstw:** model sieci i solver operują na czystych strukturach matematycznych w pamięci (wraz z osadzonymi migawkami parametrów fizycznych rur i armatury) i nie wykonują żadnych operacji plikowych ani graficznych.
* **Wielokrotne wykorzystanie fizyki odcinka:** obliczenia strat ciśnienia na pojedynczej krawędzi sieci nie duplikują równań hydraulicznych ani termodynamicznych, lecz odwołują się bezpośrednio do istniejących silników pojedynczego odcinka jedno- i dwufazowego oraz diagnostyki chłodniczej.

---

## Obszar 1: Model topologiczny strefy ciśnienia i walidacja grafu skierowanego

### 1.1. Dane wejściowe i jednostki
* Zadeklarowany rodzaj strefy rurociągowej (ssawna, tłoczna, cieczowa, dwufazowa, spływ skroplin, nośnik ciepła) oraz opcjonalny jawny archetyp kierunkowości drzewa (rozdzielające albo zbierające).
* Jednorodna definicja czynnika roboczego dla całej strefy (czynnik chłodniczy jednoskładnikowy, mieszanina zeotropowa albo nośnik ciepła o jednolitym stężeniu masowym).
* Zbiór węzłów $V = \{v_1, v_2, \dots, v_{|V|}\}$, gdzie każdy węzeł posiada:
  * unikalny identyfikator tekstowy oraz czytelną etykietę inżynierską,
  * zadeklarowaną rolę topologiczną: **źródło zasilające**, **odbiornik końcowy (ujście)**, **węzeł przelotowy** (np. redukcja średnicy, zawór liniowy, zmiana kierunku/rzędnej) albo **trójnik / kolektor węzłowy** (rozdzielający lub łączący),
  * opcjonalną rzędną geodezyjną $z_v$ ($\text{m}$) mierzoną względem wspólnego poziomu odniesienia instalacji.
* Zbiór krawędzi skierowanych $E = \{e_1, e_2, \dots, e_{|E|}\}$, gdzie każda krawędź $e = (u \to v)$ reprezentuje pojedynczy odcinek rurociągu zorientowany zgodnie z nominalnym kierunkiem przepływu masy ($\dot{m}_e \ge 0$) i zawiera:
  * unikalny identyfikator odcinka, węzeł początkowy $u \in V$ oraz węzeł końcowy $v \in V$,
  * pełną migawkę fizyczną rury (średnica wewnętrzna $d_e$ w $\text{m}$, chropowatość bezwzględna $k_e$ w $\text{m}$, dopuszczalne ciśnienie robocze $p_{\text{maks}, e}$ w $\text{Pa}$, kompatybilność materiałowa),
  * długość geometryczną $L_e > 0$ ($\text{m}$), zmianę wysokości $\Delta z_e$ ($\text{m}$, opcjonalnie wyprowadzaną z rzędnych węzłów), wykaz zainstalowanej armatury miejscowej, zmian przekroju i dodatkowych współczynników oporu $\zeta_{\text{dod}, e} \ge 0$,
  * opcjonalny strumień ciepła wymienianego z otoczeniem $\dot{Q}_{\text{ot}, e}$ ($\text{W}$, domyślnie $0\text{ W}$ dla rurociągu adiabatycznego).

### 1.2. Dane wyjściowe i gwarancje
* Zweryfikowany topologicznie acykliczny graf skierowany (drzewo skierowane) wraz z wyznaczonym:
  * jednoznacznym archetypem sieci (**drzewo rozdzielające** lub **drzewo zbierające**),
  * węzłem korzeniowym $v_{\text{korz}} \in V$, zbiorem liści brzegowych $V_{\text{liście}} \subset V$, uporządkowaniem topologicznym węzłów i krawędzi od źródeł do ujść oraz jednoznaczną ścieżką prostą łączącą korzeń z każdym liściem,
  * uzgodnionymi przyrostami wysokości $\Delta z_e$ ($\text{m}$) na wszystkich krawędziach oraz spójnymi rzędnymi $z_v$ ($\text{m}$) we wszystkich węzłach (względem korzenia $z_{\text{korz}} = 0\text{ m}$, jeśli rzędnych węzłowych nie podano jawnie).
* Lista ostrzeżeń inżynierskich lub ustrukturyzowany wykaz błędów topologicznych wskazujących dokładne identyfikatory wadliwych węzłów i krawędzi.

### 1.3. Mechanizm wewnętrzny i reguły poprawności krok po kroku
1. **Podstawowa integralność identyfikatorów i referencji:**
   * Wymagana liczność $|V| \ge 2$ oraz $|E| \ge 1$. Duplikaty identyfikatorów węzłów lub krawędzi oraz krawędzie wskazujące na nieistniejące węzły są odrzucane na wejściu.
   * Pętle własne ($u = v$) oraz krawędzie wielokrotne (równoległe połączenie tej samej pary węzłów $\{u, v\}$) są niedozwolone w topologii drzewa (podwójny pion wznoszący modelowany jest jako dedykowany wariant odcinka na pojedynczej krawędzi logicznej).
2. **Spójność i drzewiastość grafu nieskierowanego:**
   * Graf po zignorowaniu orientacji strzałek musi być spójny (jedna składowa spójności — brak odizolowanych podukładów oraz węzłów wiszących o $\text{deg}^-(v) + \text{deg}^+(v) = 0$) i bezcykliczny, co równoważnie oznacza spełnienie warunku:
     $$|E| = |V| - 1$$
   * Wykrycie $|E| \ge |V|$ przy zachowaniu spójności oznacza istnienie pętli (cyklu zamkniętego) i skutkuje błędem walidacji ze wskazaniem krawędzi tworzących cykl.
3. **Klasyfikacja archetypu kierunkowego i stopni węzłów:**
   * Dla każdego węzła wyznaczany jest stopień wejściowy $\text{deg}^-(v)$ (liczba krawędzi wchodzących) oraz stopień wyjściowy $\text{deg}^+(v)$ (liczba krawędzi wychodzących).
   * **Archetyp A — Drzewo rozdzielające (dywergentne, 1 źródło $\to N$ odbiorników):**
     * istnieje dokładnie jeden węzeł korzeniowy $v_{\text{korz}}$ o $\text{deg}^-(v_{\text{korz}}) = 0$ oraz $\text{deg}^+(v_{\text{korz}}) \ge 1$ (rola: źródło zasilające),
     * każdy pozostały węzeł $v \neq v_{\text{korz}}$ posiada dokładnie jedno wejście: $\text{deg}^-(v) = 1$,
     * węzły o $\text{deg}^+(v) = 0$ muszą mieć rolę odbiornika końcowego (liście drzewa), węzły o $\text{deg}^+(v) = 1$ rolę węzła przelotowego, a węzły o $\text{deg}^+(v) \ge 2$ rolę trójnika/kolektora rozdzielającego.
   * **Archetyp B — Drzewo zbierające (konwergentne, $N$ źródeł $\to 1$ ujście zbiorcze):**
     * istnieje dokładnie jeden węzeł korzeniowy $v_{\text{korz}}$ o $\text{deg}^+(v_{\text{korz}}) = 0$ oraz $\text{deg}^-(v_{\text{korz}}) \ge 1$ (rola: ujście zbiorcze),
     * każdy pozostały węzeł $v \neq v_{\text{korz}}$ posiada dokładnie jedno wyjście: $\text{deg}^+(v) = 1$,
     * węzły o $\text{deg}^-(v) = 0$ muszą mieć rolę źródła gałęziowego (liście drzewa), węzły o $\text{deg}^-(v) = 1$ rolę węzła przelotowego, a węzły o $\text{deg}^-(v) \ge 2$ rolę trójnika/kolektora łączącego.
   * **Przypadek ciągu czysto szeregowego ($1$ źródło $\to$ węzły przelotowe $\to 1$ ujście):** spełnia topologicznie oba archetypy naraz. O wyborze archetypu decyduje jawna deklaracja strefy, a przy jej braku — lokalizacja zadanego ciśnienia odniesienia (domyślnie drzewo rozdzielające z korzeniem w źródle).
4. **Uzgodnienie rzędnych wysokościowych $z_v$ i przyrostów $\Delta z_e$:**
   * Dla krawędzi $e = (u \to v)$ fizyczny przyrost wysokości definiowany jest jako $\Delta z_e = z_v - z_u$ ($\Delta z_e > 0$ dla przepływu w górę, $\Delta z_e < 0$ dla przepływu w dół) przy ograniczeniu geometrycznym $|\Delta z_e| \le L_e + \varepsilon_L$ ($\varepsilon_L = 10^{-6}\text{ m}$).
   * Jeśli oba końce krawędzi mają jawnie zadane rzędne $z_u, z_v$:
     * przy braku jawnego $\Delta z_e$ przyjmuje się $\Delta z_e = z_v - z_u$,
     * przy podanym $\Delta z_e$ sprawdza się zgodność $|(z_v - z_u) - \Delta z_e| \le 10^{-4}\text{ m}$; przekroczenie progu powoduje błąd niespójności wysokościowej.
   * Brakujące rzędne węzłów uzupełniane są jednoznacznie przejściem po drzewie (przyjmując $z_{\text{korz}} = 0\text{ m}$, jeśli żaden węzeł w sieci nie miał zadanej rzędnej odniesienia).

### 1.4. Sytuacje brzegowe i awaryjne
* Odwrócona strzałka pojedynczej krawędzi wewnątrz gałęzi (powodująca powstanie węzła o $\text{deg}^- = 2$ w drzewie rozdzielającym lub pozornego drugiego źródła o $\text{deg}^- = 0$): wykrywana jako naruszenie reguły stopni archetypu ze wskazaniem konkretnego węzła konfliktu.
* Węzeł wewnętrzny oznaczony rolą odbiornika końcowego mimo $\text{deg}^+(v) \ge 1$ (lub liść oznaczony jako węzeł przelotowy, czyli „urwana rura”): odrzucany jako błąd niezgodności roli węzła ze stopniem połączeń.
* Krawędź pionowa o $|\Delta z_e| > L_e + 10^{-6}\text{ m}$: odrzucana błędem niemożliwej geometrii odcinka (zmiana wysokości większa niż długość rury).

### 1.5. Trwałość i zależności logiczne
* Obszar 1 stanowi obowiązkową bramkę wejściową dla bilansowania masy/entalpii (Obszar 2) oraz solvera ciśnień (Obszar 3); żaden algorytm przepływowy nie uruchamia się na grafie niespełniającym niezmienników drzewa skierowanego.

---

## Obszar 2: Bilansowanie strumieni masy, obciążenia częściowego i entalpii w węzłach

### 2.1. Dane wejściowe i jednostki
* Zweryfikowane drzewo skierowane z Obszaru 1.
* Zadane wydatki brzegowe w liściach sieci:
  * w drzewie rozdzielającym: wymagane nominalne strumienie masy w odbiornikach końcowych $\dot{m}_{\text{nom}, v} \ge 0$ ($\text{kg/s}$) dla każdego $v \in V_{\text{liście}}$ (wyznaczone wcześniej z bilansu mocy chłodniczej parowników/chłodnic lub podane wprost) oraz opcjonalny kontrolny strumień w źródle $\dot{m}_{\text{kontrolny, korz}}$,
  * w drzewie zbierającym: wydatki nominalne źródeł gałęziowych $\dot{m}_{\text{nom}, v} \ge 0$ ($\text{kg/s}$) dla każdego $v \in V_{\text{liście}}$ oraz opcjonalny kontrolny strumień w ujściu zbiorczym.
* Parametry pracy częściowej (*part-load*):
  * tryb wyznaczania przepływu minimalnego na wspólnych magistralach: **regulacja proporcjonalna** całej strefy współczynnikiem $f_{\text{min, strefy}} \in (0, 1]$ albo **scenariusz pojedynczego najmniejszego aktywnego urządzenia** z indywidualnymi ułamkami $f_{\text{min}, v} \in (0, 1]$ w liściach.
* Warunki energetyczne (entalpie właściwe $h$ w $\text{J/kg}$ na brzegach dopływowych):
  * w drzewie rozdzielającym: entalpia właściwa czynnika w korzeniu $h_{\text{korz}}$ ($\text{J/kg}$),
  * w drzewie zbierającym: wektor entalpii właściwych czynnika opuszczającego poszczególne źródła gałęziowe $h_v$ ($\text{J/kg}$) dla $v \in V_{\text{liście}}$,
  * opcjonalne zyski lub straty ciepła na krawędziach $\dot{Q}_{\text{ot}, e}$ ($\text{W}$).

### 2.2. Dane wyjściowe i gwarancje
* Dla każdej krawędzi $e \in E$:
  * nominalny strumień masy $\dot{m}_{\text{nom}, e} \ge 0$ ($\text{kg/s}$), flaga aktywności przepływowej ($\dot{m}_{\text{nom}, e} > \dot{m}_{\text{prog}}$, gdzie $\dot{m}_{\text{prog}} = 10^{-9}\text{ kg/s}$) oraz minimalny strumień masy przy obciążeniu częściowym $\dot{m}_{\text{min}, e} \ge 0$ ($\text{kg/s}$) wraz z efektywnym ułamkiem obciążenia krawędzi $f_{\text{min}, e} = \dot{m}_{\text{min}, e} / \dot{m}_{\text{nom}, e}$ (dla krawędzi aktywnych),
  * entalpia właściwa na wlocie odcinka $h_{\text{wl}, e}$ ($\text{J/kg}$) oraz na wylocie odcinka $h_{\text{wyl}, e}$ ($\text{J/kg}$).
* Dla każdego węzła $v \in V$: całkowity strumień masy przechodzący przez węzeł $\dot{m}_v$ ($\text{kg/s}$) oraz ustalona entalpia właściwa po ewentualnym wymieszaniu $h_v$ ($\text{J/kg}$).
* Ścisłe zachowanie masy w każdym węźle wewnętrznym z dokładnością numeryczną rzędu $10^{-12}\text{ kg/s}$ oraz ścisłe zachowanie strumienia entalpii $\sum \dot{m}_{\text{we}} h_{\text{we}} + \dot{Q} = \sum \dot{m}_{\text{wy}} h_{\text{wy}}$.

### 2.3. Mechanizm wewnętrzny i wzory krok po kroku
1. **Normalizacja progowa i agregacja nominalnych strumieni masy:**
   * Wydatki brzegowe z przedziału $[0, 10^{-9}\text{ kg/s}]$ są zerowane ($\dot{m} = 0\text{ kg/s}$ — odstawiony odbiornik lub zamknięta gałąź), a wartości ujemne odrzucane błędem walidacji.
   * **W drzewie rozdzielającym** sumowanie postępuje **od liści pod prąd do korzenia**: dla każdego węzła wewnętrznego i jego jedynej krawędzi wchodzącej $e_{\text{we}}(v) = (u \to v)$:
     $$\dot{m}_{\text{nom}, e_{\text{we}}(v)} = \sum_{e_{\text{wy}} \in E^+(v)} \dot{m}_{\text{nom}, e_{\text{wy}}}$$
     a w liściu $v \in V_{\text{liście}}$: $\dot{m}_{\text{nom}, e_{\text{we}}(v)} = \dot{m}_{\text{nom}, v}$. Całkowity wydatek korzenia wynosi $\dot{m}_{\text{korz}} = \sum_{v \in V_{\text{liście}}} \dot{m}_{\text{nom}, v}$.
   * **W drzewie zbierającym** sumowanie postępuje **od liści z prądem do korzenia**: w liściu $u \in V_{\text{liście}}$ dla jedynej krawędzi wychodzącej $e_{\text{wy}}(u)$ zachodzi $\dot{m}_{\text{nom}, e_{\text{wy}}(u)} = \dot{m}_{\text{nom}, u}$, a w każdym węźle pośrednim/łączącym $v \neq v_{\text{korz}}$:
     $$\dot{m}_{\text{nom}, e_{\text{wy}}(v)} = \sum_{e_{\text{we}} \in E^-(v)} \dot{m}_{\text{nom}, e_{\text{we}}}$$
   * Jeśli podano kontrolny strumień w korzeniu $\dot{m}_{\text{kontrolny, korz}}$, musi być spełniona zgodność:
     $$|\dot{m}_{\text{korz}} - \dot{m}_{\text{kontrolny, korz}}| \le \max\left(10^{-9}\text{ kg/s},\; 10^{-6}\cdot \dot{m}_{\text{korz}}\right)$$
2. **Wyznaczenie minimalnych przepływów częściowych na gałęziach i magistralach:**
   * Dla krawędzi nieaktywnej ($\dot{m}_{\text{nom}, e} = 0$): $\dot{m}_{\text{min}, e} = 0$, $f_{\text{min}, e} = 1{,}0$.
   * Dla krawędzi aktywnej ($\dot{m}_{\text{nom}, e} > 0$):
     * w trybie **regulacji proporcjonalnej**: $\dot{m}_{\text{min}, e} = f_{\text{min, strefy}} \cdot \dot{m}_{\text{nom}, e}$, więc $f_{\text{min}, e} = f_{\text{min, strefy}}$,
     * w trybie **pojedynczego najmniejszego aktywnego urządzenia**: dla danej krawędzi $e$ wyznacza się zbiór aktywnych liści zależnych od niej $L_{\text{akt}}(e) \subseteq V_{\text{liście}}$ (odbiorników zasilanych przez $e$ w drzewie rozdzielającym albo źródeł spływających przez $e$ w drzewie zbierającym), a następnie:
       $$\dot{m}_{\text{min}, e} = \min_{w \in L_{\text{akt}}(e)} \left( f_{\text{min}, w} \cdot \dot{m}_{\text{nom}, w} \right), \qquad f_{\text{min}, e} = \frac{\dot{m}_{\text{min}, e}}{\dot{m}_{\text{nom}, e}}$$
       Odwzorowuje to najtrudniejszy warunek powrotu oleju na wspólnej magistrali, gdy pozostałe parowniki/sprężarki przeszły w stan postoju.
3. **Propagacja entalpii właściwej z prądem czynnika:**
   * Przejście realizowane jest zawsze w porządku topologicznym zgodnym z kierunkiem krawędzi (od korzenia do liści w drzewie rozdzielającym; od liści do korzenia w drzewie zbierającym).
   * **Na krawędzi $e = (u \to v)$:** entalpia wlotowa równa jest entalpii węzła początkowego $h_{\text{wl}, e} = h_u$.
     * Jeśli krawędź jest aktywna ($\dot{m}_{\text{nom}, e} > 10^{-9}\text{ kg/s}$):
       $$h_{\text{wyl}, e} = h_{\text{wl}, e} + \frac{\dot{Q}_{\text{ot}, e}}{\dot{m}_{\text{nom}, e}}$$
     * Jeśli krawędź jest nieaktywna ($\dot{m}_{\text{nom}, e} = 0$): przyjmuje się przemianę izentalpową $h_{\text{wyl}, e} = h_{\text{wl}, e}$ (a przy $\dot{Q}_{\text{ot}, e} \neq 0$ rejestruje ostrzeżenie o pominięciu wymiany ciepła na martwej gałęzi, unikając dzielenia przez zero).
   * **W węźle przelotowym lub rozdzielającym ($\text{deg}^-(v) = 1$):** podział jednorodnego strumienia nie zmienia jego entalpii właściwej:
     $$h_v = h_{\text{wyl}, e_{\text{we}}(v)}$$
   * **W węźle łączącym ($\text{deg}^-(v) \ge 2$, izobaryczno-adiabatyczne mieszanie strumieni):**
     * niech $E_{\text{akt}}^-(v) = \{e \in E^-(v) : \dot{m}_{\text{nom}, e} > 10^{-9}\text{ kg/s}\}$; jeśli zbiór ten jest niepusty:
       $$h_v = \frac{\sum_{e \in E_{\text{akt}}^-(v)} \dot{m}_{\text{nom}, e} \, h_{\text{wyl}, e}}{\sum_{e \in E_{\text{akt}}^-(v)} \dot{m}_{\text{nom}, e}}$$
     * jeśli wszystkie dopływy do węzła są w stanie spoczynku ($E_{\text{akt}}^-(v) = \emptyset$), entalpia referencyjna węzła przyjmuje średnią arytmetyczną entalpii dopływów: $h_v = \frac{1}{|E^-(v)|} \sum_{e \in E^-(v)} h_{\text{wyl}, e}$.
4. **Reguła niepowielania oporów miejscowych w węzłach (trójniki i redukcje średnic):**
   * Opory trójników (przelot prosty albo odgałęzienie boczne) przypisywane są jako kształtki miejscowe bezpośrednio do odpowiednich krawędzi odchodzących (w rozdziale) lub dochodzących (w łączeniu).
   * Jeżeli w węźle przelotowym ($\text{deg}^-(v) = \text{deg}^+(v) = 1$) stykają się rury o różnych średnicach wewnętrznych ($d_{\text{we}} \neq d_{\text{wy}}$) i włączona jest opcja automatycznego rozliczania zmian przekroju na węzłach, geometryczna strata nagłej/stożkowej zmiany przekroju doliczana jest do krawędzi wychodzącej **wyłącznie wtedy**, gdy krawędź ta nie ma już jawnie zdefiniowanego elementu zmiany przekroju na liście własnych oporów.

### 2.4. Sytuacje brzegowe i awaryjne
* Całkowity postój sieci ($\dot{m}_{\text{nom}, v} = 0$ we wszystkich liściach): dozwolony poprawny stan statyczny — wszystkie krawędzie mają $\dot{m}_{\text{nom}, e} = 0$, straty tarcia i opory miejscowe są równe zeru, a w sieci występują wyłącznie różnice ciśnień hydrostatycznych $\Delta p_{\text{stat}}$.
* Zbyt duży ujemny strumień ciepła $\dot{Q}_{\text{ot}, e} < 0$ lub błędna entalpia wejściowa wyprowadzająca czynnik poza fizyczny zakres równania stanu $[T_{\text{min}}, T_{\text{maks}}]$: przechwytywana w trakcie ewaluacji stanu węzłowego ze wskazaniem krawędzi.

### 2.5. Trwałość i zależności logiczne
* W przypadkach, gdy w liściach źródłowych drzewa zbierającego zadano bezpośrednio entalpie (lub w drzewie rozdzielającym znamy ciśnienie i stan korzenia), Obszar 2 wykonuje się jednokrotnie przed propagacją ciśnień. Gdy entalpia w źródłach zależy od nieznanego jeszcze ciśnienia w tych źródłach (np. zadano stałe przegrzanie $\Delta T_{\text{sh}}$ na wylotach parowników przy zadanym ciśnieniu w kolektorze ssawnym), krok propagacji entalpii wywoływany jest wewnątrz pętli zbieżności Obszaru 3.

---

## Obszar 3: Solver propagacji ciśnień w drzewie i pętla zbieżności gęstości

### 3.1. Dane wejściowe i jednostki
* Zbilansowane masowo drzewo strefy z Obszarów 1–2.
* Jeden z **czterech inżynierskich wariantów warunków brzegowych ciśnienia**:
  1. **Wariant R-1 (Drzewo rozdzielające — znane ciśnienie w korzeniu):** zadane ciśnienie absolutne $p_{\text{korz}}$ ($\text{Pa}$) oraz stan termodynamiczny w źródle (temperatura $T_{\text{korz}}$, dochłodzenie $\Delta T_{\text{sub}}$, przegrzanie $\Delta T_{\text{sh}}$, entalpia $h_{\text{korz}}$ lub stopień suchości $x_{\text{korz}}$ dla strefy dwufazowej).
  2. **Wariant R-2 (Drzewo rozdzielające — wymagane minimalne ciśnienia w odbiornikach):** zadany parametr termiczny w źródle (np. temperatura $T_{\text{korz}}$ lub wymagane dochłodzenie $\Delta T_{\text{sub, korz}}$, albo stała entalpia $h_{\text{korz}}$) oraz wymagane minimalne ciśnienia absolutne $p_{\text{wym}, v}$ ($\text{Pa}$) dla aktywnych odbiorników $v \in V_{\text{liście, akt}}$; szukane jest minimalne wystarczające ciśnienie w źródle $p_{\text{korz}}^*$.
  3. **Wariant Z-1 (Drzewo zbierające — znane ciśnienie w ujściu zbiorczym):** zadane ciśnienie absolutne na wspólnym wyjściu $p_{\text{korz}}$ ($\text{Pa}$, np. ciśnienie na króćcu ssawnym zespołu sprężarkowego lub wejściu skraplacza) oraz stany termiczne w źródłach gałęziowych $v \in V_{\text{liście}}$ (zadane przez entalpię $h_v$, temperaturę $T_v$ lub przegrzanie $\Delta T_{\text{sh}, v}$ względem lokalnego ciśnienia w źródle $p_v$).
  4. **Wariant Z-2 (Drzewo zbierające — dopuszczalne maksymalne ciśnienia w źródłach):** zadane maksymalne dopuszczalne ciśnienia absolutne w aktywnych źródłach $p_{\text{dop}, v}$ ($\text{Pa}$, np. wymagane ciśnienia parowania w poszczególnych meblach/komorach chłodniczych) oraz ich parametry termiczne ($h_v$, $T_v$ lub $\Delta T_{\text{sh}, v}$); szukane jest najwyższe dopuszczalne ciśnienie w ujściu zbiorczym $p_{\text{korz}}^*$, które zapewnia $p_v \le p_{\text{dop}, v}$ we wszystkich aktywnych źródłach.
* Parametry sterujące zbieżnością numeryczną: tolerancja ciśnienia $\varepsilon_p = 1{,}0\text{ Pa}$, tolerancja entalpii $\varepsilon_h = 1{,}0\text{ J/kg}$, maksymalna liczba iteracji zewnętrznych $N_{\text{maks}} = 50$.

### 3.2. Dane wyjściowe i gwarancje
* Ustalone ciśnienie absolutne $p_v$ ($\text{Pa}$), temperatura $T_v$ ($\text{K}$), gęstość $\rho_v$ ($\text{kg/m}^3$), entalpia właściwa $h_v$ ($\text{J/kg}$) oraz obszar fazowy w każdym węźle $v \in V$.
* Pełny wynik hydrauliczno-termodynamiczny dla każdej krawędzi $e \in E$: stany na wlocie i wylocie, prędkości, liczba Reynoldsa, liczba Macha (dla gazów), udział pustek $\alpha$ (dla dwufazy) oraz składowe spadku ciśnienia ($\Delta p_{\text{lin}, e}$, $\Delta p_{\text{miejsc}, e}$, $\Delta p_{\text{tarc}, e}$, $\Delta p_{\text{stat}, e}$, $\Delta p_{\text{przysp}, e}$, $\Delta p_{\text{całk}, e}$) spełniające w całej sieci ciągłość potencjału ciśnienia:
  $$|p_u - p_v - \Delta p_{\text{całk}, (u \to v)}| \le \varepsilon_p \quad \forall (u \to v) \in E$$
* W Wariantach R-2 oraz Z-2: wyznaczona nadwyżka dyspozycyjna ciśnienia $\Delta p_{\text{rezerwa}, v} \ge 0$ ($\text{Pa}$) dla każdego aktywnego liścia (w Wariancie Z-2 odpowiadająca wymaganemu dławieniu zaworem regulacji ciśnienia parowania na mniej obciążonych gałęziach) oraz liczba wykonanych iteracji pętli zbieżności.

### 3.3. Mechanizm wewnętrzny i wzory krok po kroku
1. **Rozwiązywanie pojedynczej krawędzi $e = (u \to v)$:**
   * Dla stref jednofazowych (ssawna, tłoczna, cieczowa, spływ skroplin jednofazowy, nośnik ciepła) wywoływany jest silnik odcinka jednofazowego w kierunku `w przód` (gdy znane jest $p_u$ i $h_{\text{wl}, e}$) albo `wstecz` (gdy znane jest $p_v$ i $h_{\text{wl}, e}$; jeżeli $\dot{Q}_{\text{ot}, e} = 0$, entalpia na obu końcach jest identyczna, a przy $\dot{Q}_{\text{ot}, e} \neq 0$ stan tylny wyznaczany jest z $p_v$ i $h_{\text{wyl}, e}$). Sprzężenie zmian gęstości z ciśnieniem wzdłuż długiej rury realizowane jest wewnętrznie przez adaptacyjną dyskretyzację odcinka.
   * Dla strefy dwufazowej wywoływany jest silnik odcinka dwufazowego (w trybie izentalpowym z $h_{\text{wl}, e}$). Jeżeli wymagane jest przejście `wstecz` na krawędzi dwufazowej (znane ciśnienie końcowe $p_v$ i entalpia $h_{\text{wl}, e}$), ciśnienie wlotowe $p_u$ wyznaczane jest metodą siecznych z równania $p_{\text{wyl}}(p_u, h_{\text{wl}, e}) - p_v = 0$ z tolerancją wewnętrzną $0{,}1\text{ Pa}$.
2. **Wariant R-1 (bezpośrednia propagacja w przód po drzewie rozdzielającym):**
   * Wyznaczany jest stan w korzeniu $(p_{\text{korz}}, h_{\text{korz}})$ oraz propagowane są entalpie w dół drzewa.
   * Przechodząc krawędzie w porządku topologicznym od korzenia do liści, dla każdej krawędzi $(u \to v)$ znane jest już ciśnienie $p_u$, więc jedno wywołanie silnika odcinka `w przód` daje $p_v = p_u - \Delta p_{\text{całk}, e}$. Ze względu na $\text{deg}^-(v) = 1$ rozwiązanie jest dokładne w 1 przebiegu bez iteracji zewnętrznych.
3. **Wariant R-2 (pętla zbieżności wymaganego ciśnienia źródła w drzewie rozdzielającym):**
   * Poszukiwane jest $p_{\text{korz}}^*$, dla którego najniższy margines ciśnienia wśród aktywnych odbiorników wynosi zero:
     $$F_{\text{R2}}(p_{\text{korz}}) = \min_{v \in V_{\text{liście, akt}}} \left( p_v(p_{\text{korz}}) - p_{\text{wym}, v} \right) = 0$$
   * **Krok startowy ($n = 0$):** dolna granica fizyczna $p_{\text{dolne}} = \max(p_{\text{min, czynnika}}, \text{próg nasycenia cieczy dla zadanego } T_{\text{korz}})$; przybliżenie początkowe $p_{\text{korz}}^{(0)}$ wyznaczane przez pojedynczą propagację `wstecz` wzdłuż gałęzi o najwyższym $p_{\text{wym}, v}$ (lub $\max_v p_{\text{wym}, v}$ powiększone o bezpieczny naddatek $5 \cdot 10^4\text{ Pa}$).
   * **Krok iteracyjny ($n \ge 0$):**
     1. Dla próbnego $p_{\text{korz}}^{(n)}$ aktualizowana jest entalpia źródła $h_{\text{korz}}^{(n)}$ (jeśli stan źródła zadano przez $\Delta T_{\text{sub}}$ lub $T_{\text{korz}}$) i wykonywany jest pełny przebieg Wariantu R-1.
     2. Jeżeli podczas przebiegu na którejkolwiek gałęzi wystąpi utrata fazy (*flash gas*), spadek ciśnienia poniżej $p_{\text{min}}$ lub dławienie akustyczne ($\text{Ma} \ge 0{,}8$), próbne ciśnienie $p_{\text{korz}}^{(n)}$ uznawane jest za zbyt niskie — podnoszone jest dolne ograniczenie przedziału $p_{\text{dolne}} \leftarrow p_{\text{korz}}^{(n)}$ i wykonywany krok w górę.
     3. W przeciwnym razie obliczany jest deficyt $\delta^{(n)} = -F_{\text{R2}}(p_{\text{korz}}^{(n)}) = \max_{v \in V_{\text{liście, akt}}} (p_{\text{wym}, v} - p_v^{(n)})$.
     4. Warunek stopu: $|\delta^{(n)}| \le \varepsilon_p$. Aktualizacja kolejnego przybliżenia metodą punktu stałego $p_{\text{korz}}^{(n+1)} = p_{\text{korz}}^{(n)} + \delta^{(n)}$ wspomaganą metodą siecznych/bisekcji w zawężanym przedziale $[p_{\text{dolne}}, p_{\text{górne}}]$ (gdy $\delta^{(n)}$ zmienia znak).
   * Nadwyżki ciśnienia w odbiornikach wynoszą $\Delta p_{\text{rezerwa}, v} = p_v(p_{\text{korz}}^*) - p_{\text{wym}, v} \ge 0$.
4. **Wariant Z-1 (propagacja wsteczna od ujścia ze sprzężeniem entalpii w drzewie zbierającym):**
   * Ponieważ w każdym węźle łączącym $v$ panuje jedno wspólne ciśnienie statyczne $p_v$, a na ujściu korzeniowym zadane jest $p_{\text{korz}}$, rozkład ciśnień wyznaczany jest przejściem **od korzenia pod prąd do liści** (w odwrotnym porządku topologicznym): na każdej krawędzi $(u \to v)$ znane jest ciśnienie końcowe $p_v$, więc wywołanie silnika odcinka w trybie `wstecz` daje ciśnienie początkowe $p_u = p_v + \Delta p_{\text{całk}, e}$.
   * **Przypadek Z-1a (entalpie we wszystkich źródłach niezależne od ich ciśnienia — zadane bezpośrednio $h_v$):** najpierw jednokrotnie liczony jest bilans entalpii z prądem (Obszar 2), a następnie pojedynczy przebieg `wstecz` od $p_{\text{korz}}$ wyznacza dokładne ciśnienia w całej sieci w 1 iteracji.
   * **Przypadek Z-1b (entalpia w co najmniej jednym źródle zależy od lokalnego ciśnienia $p_v$ — np. zadano przegrzanie $\Delta T_{\text{sh}, v}$ lub temperaturę $T_v$ gazu rzeczywistego):** uruchamiana jest pętla zbieżności termodynamiczno-hydraulicznej:
     1. Inicjalizacja $p_v^{(0)} = p_{\text{korz}}$ dla wszystkich $v \in V_{\text{liście}}$.
     2. W iteracji $n$: wyznaczenie entalpii źródeł $h_v^{(n)} = h(p_v^{(n)}, \text{parametr termiczny}_v)$, propagacja entalpii mieszania z prądem (Obszar 2) do wszystkich krawędzi i węzłów, a następnie propagacja ciśnień `wstecz` od $p_{\text{korz}}$ dająca nowe ciśnienia $p_u^{(n+1)}$ dla wszystkich $u \in V$.
     3. Warunek stopu:
        $$\max_{u \in V} |p_u^{(n+1)} - p_u^{(n)}| \le \varepsilon_p \quad \text{oraz} \quad \max_{u \in V} |h_u^{(n+1)} - h_u^{(n)}| \le \varepsilon_h$$
5. **Wariant Z-2 (wyznaczenie wymaganego ciśnienia ujścia zbiorczego w drzewie zbierającym):**
   * Poszukiwane jest najwyższe ciśnienie w korzeniu $p_{\text{korz}}^*$, przy którym żaden aktywny liść źródłowy nie przekracza dopuszczalnego progu $p_{\text{dop}, v}$:
     $$F_{\text{Z2}}(p_{\text{korz}}) = \max_{v \in V_{\text{liście, akt}}} \left( p_v(p_{\text{korz}}) - p_{\text{dop}, v} \right) = 0$$
     gdzie $p_v(p_{\text{korz}})$ wyznaczane jest procedurą Wariantu Z-1.
   * Górne ograniczenie startowe wynosi $p_{\text{górne}} = \min_{v \in V_{\text{liście, akt}}} p_{\text{dop}, v} - \min(\text{korekty hydrostatyczne opadające})$ (lub bezpiecznie weryfikowane pierwszym wywołaniem). W każdym kroku nadmiar $\delta^{(n)} = F_{\text{Z2}}(p_{\text{korz}}^{(n)})$ koryguje próbne ciśnienie ujścia $p_{\text{korz}}^{(n+1)} = p_{\text{korz}}^{(n)} - \delta^{(n)}$ (z zabezpieczeniem bisekcyjnym w przedziale $[p_{\text{dolne}}, p_{\text{górne}}]$), aż $|\delta^{(n)}| \le \varepsilon_p$.
   * Dla każdego aktywnego źródła $v$ wyznaczana jest wymagana rezerwa dławienia $\Delta p_{\text{rezerwa}, v} = p_{\text{dop}, v} - p_v(p_{\text{korz}}^*) \ge 0$ (osiągająca zero na gałęzi krytycznej).

### 3.4. Sytuacje brzegowe i awaryjne
* **Fizyczna nieosiągalność warunku brzegowego w Wariancie Z-2:** jeżeli opory hydrauliczne którejkolwiek gałęzi są tak duże, że nawet przy obniżeniu ciśnienia w ujściu do dolnej granicy stosowalności czynnika $p_{\text{min}}$ nadal zachodzi $p_v(p_{\text{min}}) > p_{\text{dop}, v}$ lub dochodzi do dławienia akustycznego ($\text{Ma} \ge 0{,}8$), solver przerywa poszukiwania i zwraca ustrukturyzowany błąd fizycznej niewydolności średnicy ze wskazaniem blokującej gałęzi.
* **Wykroplenie cieczy w węźle mieszania strefy gazowej (ssawnej lub tłocznej):** jeżeli po wyznaczeniu pary $(p_v, h_v)$ w trójniku łączącym entalpia mieszaniny spadnie w obszar dwufazowy lub cieczowy ($h_v \le h''(p_v)$), solver rejestruje alarm krytyczny o zagrożeniu uderzeniem cieczowym.
* **Brak aktywnych liści w Wariantach R-2 / Z-2 ($\dot{m} = 0$ w całej sieci):** przyjmowany jest liść o najbardziej rygorystycznym warunku statycznym z uwzględnieniem wyłącznie słupa hydrostatycznego $\Delta p_{\text{stat}}$.
* Przekroczenie $N_{\text{maks}} = 50$ iteracji bez osiągnięcia $\varepsilon_p$: zgłoszenie błędu niezbieżności numerycznej wraz z ostatnim residuum.

### 3.5. Trwałość i zależności logiczne
* Wynik Obszaru 3 stanowi kompletny obraz termodynamiczno-hydrauliczny strefy i jest przekazywany bezpośrednio do wyznaczenia ścieżki krytycznej, diagnostyki strefowej i bilansu masy czynnika w Obszarze 4.

---

## Obszar 4: Ścieżka krytyczna, zagregowana diagnostyka strefowa i ładunek czynnika

### 4.1. Dane wejściowe i jednostki
* Kompletne rozwiązanie sieci z Obszaru 3 (ciśnienia i stany węzłowe, wyniki hydrauliczne wszystkich krawędzi, minimalne ułamki obciążenia krawędzi $f_{\text{min}, e}$).
* Kryteria projektowe dla danej strefy rurociągowej:
  * kryteria odcinkowe (maksymalna prędkość przepływu $v_{\text{maks}}$, minimalne kryteria porywania oleju w poziomach i pionach przy obciążeniu nominalnym i częściowym $f_{\text{min}, e}$, minimalny wymagany zapas dochłodzenia cieczy $\Delta T_{\text{sub, min}}$),
  * strefowy limit sumarycznego spadku temperatury nasycenia wzdłuż całej trasy od korzenia do najniekorzystniejszego liścia $\Delta T_{\text{sat, maks, strefy}}$ ($\text{K}$).

### 4.2. Dane wyjściowe i gwarancje
* Zestawienie charakterystyk wszystkich ścieżek od korzenia do liści $P_v$ ($v \in V_{\text{liście}}$): uporządkowana sekwencja węzłów i krawędzi trasy, długość sumaryczna $L_{\text{ścieżki}, v}$ ($\text{m}$), różnica rzędnych $\Delta z_{\text{ścieżki}, v}$ ($\text{m}$), sumaryczny spadek tarcia $\Delta p_{\text{tarc, ścieżki}, v}$ ($\text{Pa}$), całkowita zmiana ciśnienia $\Delta p_{\text{całk, ścieżki}, v}$ ($\text{Pa}$) oraz (dla czynników chłodniczych w stanie podkrytycznym) równoważna strata temperatury nasycenia całej trasy $\Delta T_{\text{sat, ścieżki}, v}$ ($\text{K}$).
* Wskazany identyfikator liścia i pełny opis **ścieżki krytycznej** strefy (oraz w strefie cieczowej dodatkowo wskazanie odbiornika o najmniejszym zapasie dochłodzenia $\Delta T_{\text{sub, wyl}}$).
* Wyniki diagnostyki inżynierskiej dla każdej aktywnej krawędzi (wraz z kontrolą wytrzymałości ciśnieniowej rury $p_{\text{rob}, e} \le p_{\text{maks}, e}$) oraz zbiorcza lista ostrzeżeń i błędów diagnostycznych całej strefy z jawnym przypisaniem do identyfikatorów odcinków lub węzłów.
* Bilans pojemnościowy i masowy strefy: całkowita objętość wewnętrzna rurociągów $V_{\text{całk}}$ ($\text{m}^3$) oraz szacunkowa masa czynnika roboczego znajdującego się w strefie $m_{\text{całk}}$ ($\text{kg}$) z rozbiciem na poszczególne odcinki.

### 4.3. Mechanizm wewnętrzny i wzory krok po kroku
1. **Agreagacja parametrów wzdłuż ścieżek korzeń–liść:**
   * Dla każdego liścia $v \in V_{\text{liście}}$ wyznaczana jest jedyna skierowana trasa $P_v = (e_1, e_2, \dots, e_m)$ łącząca go z korzeniem (w drzewie rozdzielającym od $v_{\text{korz}}$ do $v$; w drzewie zbierającym od $v$ do $v_{\text{korz}}$):
     $$L_{\text{ścieżki}, v} = \sum_{e \in P_v} L_e, \qquad \Delta p_{\text{tarc, ścieżki}, v} = \sum_{e \in P_v} \Delta p_{\text{tarc}, e}, \qquad \Delta p_{\text{całk, ścieżki}, v} = \sum_{e \in P_v} \Delta p_{\text{całk}, e} = p_{\text{pocz}(P_v)} - p_{\text{końc}(P_v)}$$
   * Dla czynników chłodniczych poniżej punktu krytycznego całkowita strata temperatury nasycenia wzdłuż ścieżki wyznaczana jest dokładnie z krzywej prężności par dla właściwej linii odniesienia strefy (linia rosy dla strefy ssawnej, tłocznej i dwufazowej; linia wrzenia dla strefy cieczowej i spływu skroplin):
     $$\Delta T_{\text{sat, ścieżki}, v} = T_{\text{sat}}\!\left(p_{\text{pocz}(P_v)}\right) - T_{\text{sat}}\!\left(p_{\text{końc}(P_v)}\right)$$
     Również wyznaczana jest czysto tarciowa składowa $\Delta T_{\text{sat, tarc, ścieżki}, v} = T_{\text{sat}}(p_{\text{pocz}(P_v)}) - T_{\text{sat}}(\max(p_{\text{min}}, p_{\text{pocz}(P_v)} - \Delta p_{\text{tarc, ścieżki}, v}))$.
2. **Wybór ścieżki krytycznej strefy:**
   * Rozpatrywane są aktywne liście $V_{\text{liście, akt}}$ (a wyłącznie wtedy, gdy cała sieć jest w spoczynku — wszystkie liście $V_{\text{liście}}$):
     * w **Wariantach R-1 oraz Z-1** ścieżką krytyczną jest trasa osiągająca maksymalny całkowity spadek ciśnienia $\max_{v} \Delta p_{\text{całk, ścieżki}, v}$ (przy remisie w granicach $0{,}1\text{ Pa}$ rozstrzyga większe $\Delta p_{\text{tarc, ścieżki}, v}$, następnie większa długość $L_{\text{ścieżki}, v}$ i porządek leksykograficzny identyfikatora liścia — pełny determinizm wyniku!),
     * w **Wariantach R-2 oraz Z-2** ścieżką krytyczną jest trasa o najmniejszej rezerwie brzegowej $\min_{v} \Delta p_{\text{rezerwa}, v}$ (równa $0\text{ Pa}$ z dokładnością do $\varepsilon_p$, z identyczną regułą rozstrzygania remisów).
3. **Diagnostyka odcinkowa i strefowa:**
   * Na każdej aktywnej krawędzi jednofazowej wywoływana jest standardowa diagnostyka chłodnicza z jej indywidualnym współczynnikiem obciążenia częściowego $f_{\text{min}, e}$ wyznaczonym w Obszarze 2 (dzięki czemu wspólne magistrale i piony oceniane są pod kątem powrotu oleju dla rzeczywistego minimalnego przepływu częściowego w sieci, a nie tylko dla przepływu nominalnego).
   * Na każdej krawędzi (także nieaktywnej) sprawdzany jest warunek wytrzymałościowy $p_{\text{maks, rob}, e} = \max(p_{\text{wl}, e}, p_{\text{wyl}, e}) \le p_{\text{maks}, e}$.
   * Na poziomie całej strefy weryfikowany jest warunek $\Delta T_{\text{sat, tarc, ścieżki}^*} \le \Delta T_{\text{sat, maks, strefy}}$ (oraz raportowane $\Delta T_{\text{sat, ścieżki}^*}$ całkowite); przekroczenie limitu na ścieżce krytycznej generuje ostrzeżenie/alarm na poziomie strefy nawet wtedy, gdy żaden pojedynczy krótki odcinek składowy sam nie przekroczył limitu.
4. **Objętość geometryczna i ładunek masy czynnika w strefie:**
   * Objętość wewnętrzna odcinka: $V_e = \frac{\pi d_e^2}{4} L_e$ ($\text{m}^3$), objętość strefy: $V_{\text{całk}} = \sum_{e \in E} V_e$.
   * Masa czynnika w odcinku $m_e = \bar{\rho}_e V_e$ ($\text{kg}$):
     * dla odcinka jednofazowego: średnia gęstość końców $\bar{\rho}_e = \frac{1}{2}(\rho_{\text{wl}, e} + \rho_{\text{wyl}, e})$,
     * dla odcinka dwufazowego: średnia gęstość poślizgowa uwzględniająca udział pustek fazowych $\alpha$: $\bar{\rho}_e = \frac{1}{2}(\rho_{\text{pośl, wl}, e} + \rho_{\text{pośl, wyl}, e})$, gdzie $\rho_{\text{pośl}} = \alpha \rho_v + (1 - \alpha)\rho_l$.
   * Całkowita masa czynnika w strefie: $m_{\text{całk}} = \sum_{e \in E} m_e$.

### 4.4. Sytuacje brzegowe i awaryjne
* Strefa nadkrytyczna (np. linia gazu chłodzonego $\text{CO}_2$ powyżej $p_{\text{kryt}}$) lub obieg nośnika wtórnego (woda/glikol): wielkości $\Delta T_{\text{sat, ścieżki}}$ nie mają definicji fizycznej i przyjmują wartość pustą (brak sztucznych błędów), a wybór ścieżki krytycznej oraz ocena poprawności opierają się na spadkach ciśnienia $\Delta p$, prędkościach i marginesie zamarzania.
* Ujemny całkowity spadek ciśnienia $\Delta p_{\text{całk, ścieżki}, v} < 0$ (np. pion opadający cieczy, w którym przyrost ciśnienia hydrostatycznego przewyższa straty tarcia): w pełni poprawny fizycznie przypadek — $\Delta T_{\text{sat, ścieżki}, v} < 0$ informuje o wzroście ciśnienia i powiększeniu zapasu dochłodzenia w dół pionu, natomiast kryterium tarciowe $\Delta T_{\text{sat, tarc, ścieżki}, v} \ge 0$ nadal rzetelnie mierzy straty nieodwracalne.

### 4.5. Trwałość i zależności logiczne
* Ustrukturyzowany wynik Obszaru 4 zasila bezpośrednio generator raportu tabelarycznego w interfejsie wiersza poleceń (bramka jakościowa Etapu M3), warstwę zapisu/odczytu projektu (Zeszyt 07) oraz wizualizację ostrzeżeń i dymków diagnostycznych na płótnie schematu w Etapie M4.