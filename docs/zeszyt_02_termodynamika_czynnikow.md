# ZESZYT TEMATYCZNY 02: WŁAŚCIWOŚCI TERMODYNAMICZNE I TRANSPORTOWE CZYNNIKÓW

## Zakres i zasady nadrzędne
Dokument definiuje wyznaczanie stanu termodynamicznego oraz parametrów transportowych (gęstości i lepkości dynamicznej) w podstawowych jednostkach SI. Obejmuje jednorodne czynniki chłodnicze, mieszaniny azeotropowe i zeotropowe, układy transkrytyczne ($\text{CO}_2$) oraz jednofazowe nośniki ciepła: wodę i wodne roztwory glikolu etylenowego oraz propylenowego (bez solanek solnych w wersji bazowej). Obliczenia referencyjne bazują na równaniach stanu energii swobodnej Helmholtza (standard NIST REFPROP / CoolProp, Bell et al., *Ind. Eng. Chem. Res.* 2014) oraz normie odniesienia sprężarkowego PN-EN 12900.

---

## Moduł 2.1: Identyfikacja czynnika chłodniczego i klasyfikacja poślizgu

1. **Dane wejściowe i jednostki:**
   * Oznaczenie czynnika chłodniczego (np. `R134a`, `R404A`, `R407C`, `R410A`, `R448A`, `R449A`, `R452A`, `R507A`, `R290`, `R600a`, `R717`, `R744`, `R1234yf`, `R1234ze(E)`).
2. **Dane wyjściowe i gwarancje:**
   * Metadane fizyczne czynnika w SI: masa molowa $M$ ($\text{kg/mol}$), temperatura krytyczna $T_{\text{crit}}$ ($\text{K}$), ciśnienie krytyczne $p_{\text{crit}}$ ($\text{Pa}$), temperatura punktu potrójnego / minimalna $T_{\text{min}}$ ($\text{K}$), maksymalna temperatura $T_{\text{max}}$ ($\text{K}$) i ciśnienie $p_{\text{max}}$ ($\text{Pa}$).
   * Klasyfikacja fazowa: **czynnik jednorodny / azeotropowy** albo **mieszanina zeotropowa (z poślizgiem)**.
   * Potwierdzenie dostępności korelacji lepkości dynamicznej w fazie ciekłej i gazowej.
3. **Mechanizm wewnętrzny i wzory krok po kroku:**
   * Normalizacja popularnych synonimów inżynierskich (np. `CO2` $\rightarrow$ `R744`, `NH3` $\rightarrow$ `R717`) do kanonicznego identyfikatora.
   * Wyznaczenie poślizgu kontrolnego dla ciśnienia testowego $p_{\text{test}} = \min(101\,325\text{ Pa}, 0.5 \cdot p_{\text{crit}})$:
     $$\Delta T_{\text{glide, test}} = T_{\text{dew}}(p_{\text{test}}) - T_{\text{bubble}}(p_{\text{test}})$$
     Przy $\Delta T_{\text{glide, test}} > 0.05\text{ K}$ czynnik jest klasyfikowany jako mieszanina zeotropowa.
   * Test dostępności modelu lepkości dla cieczy i pary jeszcze przed dopuszczeniem czynnika do obliczeń hydraulicznych.
4. **Sytuacje brzegowe i awaryjne:**
   * Nieznane oznaczenie czynnika zwraca błąd katalogowy.
   * Brak modelu lepkości w bazie równań stanu przełącza czynnik na zdefiniowaną tablicę offline (Moduł 2.5) lub blokuje obliczenia jawnym komunikatem o braku danych transportowych.
5. **Trwałość i zależności logiczne:**
   * Kanoniczne oznaczenie czynnika i jego tryb obliczeniowy podlegają zapisowi w pliku projektu.

---

## Moduł 2.2: Krzywe nasycenia (wrzenie i rosa) oraz poślizg temperaturowy (*glide*)

1. **Dane wejściowe i jednostki:**
   * Identyfikator czynnika chłodniczego oraz jeden z wariantów:
     * **Wariant A:** ciśnienie absolutne $p$ ($\text{Pa}$).
     * **Wariant B:** zadana temperatura nasycenia $T_{\text{sat, zad}}$ ($\text{K}$) oraz punkt odniesienia: **linia rosy** ($x = 1$), **linia wrzenia** ($x = 0$) lub **średnia arytmetyczna** (*midpoint*). Domyślnie: linia rosy dla strefy ssawnej i tłocznej, linia wrzenia dla oceny dochłodzenia cieczy.
2. **Dane wyjściowe i gwarancje:**
   * Ciśnienie nasycenia $p_{\text{sat}}$ ($\text{Pa}$), temperatura wrzenia $T_{\text{bubble}}$ ($\text{K}$), temperatura rosy $T_{\text{dew}}$ ($\text{K}$) oraz poślizg $\Delta T_{\text{glide}} = \max(0, T_{\text{dew}} - T_{\text{bubble}})$ ($\text{K}$).
   * Właściwości na linii wrzenia ($x = 0$): $\rho_L$ ($\text{kg/m}^3$), $\mu_L$ ($\text{Pa}\cdot\text{s}$), $h_L$ ($\text{J/kg}$).
   * Właściwości na linii rosy ($x = 1$): $\rho_V$ ($\text{kg/m}^3$), $\mu_V$ ($\text{Pa}\cdot\text{s}$), $h_V$ ($\text{J/kg}$).
   * Ciepło parowania $\Delta h_{\text{vap}} = h_V - h_L$ ($\text{J/kg}$) oraz napięcie powierzchniowe $\sigma$ ($\text{N/m}$).
3. **Mechanizm wewnętrzny i wzory krok po kroku:**
   * Dla czynników jednorodnych: $T_{\text{bubble}}(p) = T_{\text{dew}}(p) = T_{\text{sat}}(p)$, $\Delta T_{\text{glide}} = 0\text{ K}$.
   * W Wariancie B wyznaczenie ciśnienia $p_{\text{sat}}$:
     * odniesienie do rosy: z warunku $T_{\text{dew}}(p) = T_{\text{sat, zad}}$;
     * odniesienie do wrzenia: z warunku $T_{\text{bubble}}(p) = T_{\text{sat, zad}}$;
     * odniesienie do średniej: iteracyjnie (bisekcja/sieczne) z warunku $\frac{1}{2}[T_{\text{bubble}}(p) + T_{\text{dew}}(p)] = T_{\text{sat, zad}}$ z tolerancją $\le 10^{-4}\text{ K}$.
4. **Sytuacje brzegowe i awaryjne:**
   * Dla $p \ge p_{\text{crit}}$ lub $T_{\text{sat, zad}} \ge T_{\text{crit}}$ moduł nie zgłasza awarii, lecz zwraca jednoznaczny status **obszaru nadkrytycznego** (brak przemiany fazowej).
   * Dla parametrów poniżej $T_{\text{min}}$ lub punktu potrójnego (np. ryzyko powstawania suchego lodu w $\text{CO}_2$ poniżej $5.18\text{ bar(a)}$) zwracany jest twardy błąd wyjścia poza zakres fazy ciekłej/gazowej.
5. **Trwałość i zależności logiczne:**
   * Wykorzystuje Moduł 2.1; zasila przeliczenia $\Delta p \rightarrow \Delta T_{\text{sat}}$, ocenę dochłodzenia i obliczenia dwufazowe.

---

## Moduł 2.3: Stan punktu pracy czynnika chłodniczego i ochrona osobliwości

1. **Dane wejściowe i jednostki:**
   * Identyfikator czynnika chłodniczego oraz jedna z par zmiennych stanu w SI:
     1. $(p, T)$ — ciśnienie absolutne ($\text{Pa}$) i temperatura rzeczywista ($\text{K}$) + opcjonalna oczekiwana faza.
     2. $(p, \Delta T_{\text{sh}})$ — ciśnienie absolutne ($\text{Pa}$) i przegrzanie pary ponad linię rosy ($\text{K}$, $\Delta T_{\text{sh}} \ge 0$).
     3. $(p, \Delta T_{\text{sc}})$ — ciśnienie absolutne ($\text{Pa}$) i dochłodzenie cieczy poniżej linii wrzenia ($\text{K}$, $\Delta T_{\text{sc}} \ge 0$).
     4. $(p, h)$ — ciśnienie absolutne ($\text{Pa}$) i entalpia właściwa ($\text{J/kg}$).
2. **Dane wyjściowe i gwarancje:**
   * Stan w SI: $p$ ($\text{Pa}$), $T$ ($\text{K}$), $\rho$ ($\text{kg/m}^3$), $\mu$ ($\text{Pa}\cdot\text{s}$), $h$ ($\text{J/kg}$), $s$ ($\text{J/(kg}\cdot\text{K)}$), stopień suchości $x$ (dla dwufazy $0 \le x \le 1$, poza dwufazą nieokreślony/znacznik jednofazowy) oraz jawny identyfikator strefy fazowej (**ciecz przechłodzona**, **ciecz nasycona**, **dwufaza**, **para nasycona**, **para przegrzana**, **płyn nadkrytyczny**).
3. **Mechanizm wewnętrzny i wzory krok po kroku:**
   * Wyznaczenie temperatury rzeczywistej w obszarze podkrytycznym ($p < p_{\text{crit}}$):
     * dla przegrzania: $\Delta T_{\text{sh}} = 0 \implies$ stan nasycony $x = 1$; $\Delta T_{\text{sh}} > 0 \implies T = T_{\text{dew}}(p) + \Delta T_{\text{sh}}$;
     * dla dochłodzenia: $\Delta T_{\text{sc}} = 0 \implies$ stan nasycony $x = 0$; $\Delta T_{\text{sc}} > 0 \implies T = T_{\text{bubble}}(p) - \Delta T_{\text{sc}}$.
   * **Pasmo ochronne linii nasycenia ($\delta T_{\text{guard}} = 0.02\text{ K}$):**
     * Dla czynnika czystego przy wejściu $(p, T)$, gdy $|T - T_{\text{sat}}(p)| < 0.02\text{ K}$: jeśli znana jest oczekiwana faza jednofazowa (ciecz lub para), temperatura obliczeniowa zostaje odsunięta od $T_{\text{sat}}(p)$ o $0.02\text{ K}$ w głąb tej fazy z wygenerowaniem ostrzeżenia o pracy na granicy nasycenia. Gdy oczekiwana faza nie została podana, zgłaszany jest błąd niejednoznaczności fazowej.
     * Dla mieszaniny zeotropowej warunek $T_{\text{bubble}}(p) < T < T_{\text{dew}}(p)$ jednoznacznie wyznacza stan w obszarze dwufazowym ($0 < x < 1$).
   * **Ochrona otoczenia punktu krytycznego:**
     * Gdy jednocześnie $|p - p_{\text{crit}}| / p_{\text{crit}} < 0.01$ oraz $|T - T_{\text{crit}}| / T_{\text{crit}} < 0.005$, w przypadku braku zbieżności równania stanu stosowana jest bezpieczna interpolacja liniowa z granicy strefy okołokrytycznej z ostrzeżeniem diagnostycznym.
4. **Sytuacje brzegowe i awaryjne:**
   * Pojawienie się stanu dwufazowego ($0 < x < 1$) na wejściu modułu jednofazowego jest jawnie oznaczane flagą dwufazy (zakaz cichego traktowania mieszaniny parowo-cieczowej jako czystej cieczy lub gazu).
5. **Trwałość i zależności logiczne:**
   * Dostarcza gęstość $\rho$ i lepkość $\mu$ do obliczeń hydraulicznych odcinka (Zeszyt 04).

---

## Moduł 2.4: Woda i wodne roztwory glikoli (jednofazowe nośniki ciepła)

1. **Dane wejściowe i jednostki:**
   * Rodzaj nośnika: **woda czysta**, **wodny roztwór glikolu etylenowego**, **wodny roztwór glikolu propylenowego**.
   * Stężenie glikolu dla roztworów: ułamek masowy $w_g \in (0, 0.60]$ (prezentowany użytkownikowi w $\% \text{ mas.}$, z opcjonalnym przeliczeniem ze stężenia objętościowego w warunkach odniesienia $20^\circ\text{C}$).
   * Ciśnienie absolutne $p$ ($\text{Pa}$) oraz temperatura pracy $T$ ($\text{K}$).
2. **Dane wyjściowe i gwarancje:**
   * Gęstość $\rho$ ($\text{kg/m}^3$), lepkość dynamiczna $\mu$ ($\text{Pa}\cdot\text{s}$), ciepło właściwe $c_p$ ($\text{J/(kg}\cdot\text{K)}$), entalpia właściwa $h$ ($\text{J/kg}$), temperatura krzepnięcia roztworu $T_{\text{freeze}}$ ($\text{K}$) oraz zapas bezpieczeństwa od zamarzania $\Delta T_{\text{freeze}} = T - T_{\text{freeze}}$ ($\text{K}$).
3. **Mechanizm wewnętrzny i wzory krok po kroku:**
   * Dla czystej wody właściwości pobierane są w stanie cieczy przechłodzonej dla pary $(p, T)$ z kontrolą $T_{\text{freeze}} = 273.15\text{ K}$ oraz $T < T_{\text{sat}}(p)$.
   * Dla wodnych roztworów glikoli wyznaczane są właściwości cieczy nieściśliwej w funkcji $(T, w_g)$ wraz z krzywą krzepnięcia $T_{\text{freeze}}(w_g)$ (wg korelacji ASHRAE Fundamentals / tablic płynów nieściśliwych).
   * Przeliczanie mocy cieplnej na strumień masy w obiegu pośrednim o zadanym $\Delta T_{\text{medium}}$:
     $$\dot{m} = \frac{\dot{Q}}{c_p \cdot \Delta T_{\text{medium}}}$$
4. **Sytuacje brzegowe i awaryjne:**
   * Temperatura pracy $T \le T_{\text{freeze}}(w_g)$ zgłasza twardy błąd fizyczny (zamarzanie / krystalizacja nośnika w rurociągu).
   * Mały zapas od krzepnięcia ($0 < T - T_{\text{freeze}} < 5\text{ K}$) generuje ostrzeżenie eksploatacyjne o gwałtownym wzroście lepkości i ryzyku przymarzania na ściankach wymiennika.
   * Temperatura przekraczająca temperaturę wrzenia przy zadanym ciśnieniu $p$ zgłasza błąd kawitacji / wygotowania nośnika.
   * Stężenie glikolu powyżej $60\%\text{ mas.}$ jest blokowane lub ostrzegane (powyżej punktu eutektycznego temperatura krzepnięcia glikolu etylenowego zaczyna ponownie rosnąć).
5. **Trwałość i zależności logiczne:**
   * W pliku projektu zapisywany jest rodzaj nośnika oraz dokładny ułamek masowy $w_g$. Solanki solne pozostają poza zakresem wersji bazowej i mogą zostać dodane w przyszłości przez Moduł 2.5.

---

## Moduł 2.5: Buforowanie zapytań i tryb tablicowy offline

1. **Dane wejściowe i jednostki:**
   * Zapytania o stan termodynamiczny z Modułów 2.2–2.4 lub zewnętrzne stabelaryzowane karty właściwości w jednostkach SI.
2. **Dane wyjściowe i gwarancje:**
   * Wyniki zgodne z kontraktem wyjściowym Modułów 2.2–2.4; dla tablic offline błąd interpolacji w obszarze jednofazowym $\le 0.2\%$ względem siatki źródłowej.
3. **Mechanizm wewnętrzny i wzory krok po kroku:**
   * **Bufor pamięciowy sesji:** zapamiętuje obliczone stany dla zdyskretyzowanego klucza (ciśnienie z rozdzielczością $0.1\text{ Pa}$, temperatura $10^{-4}\text{ K}$, entalpia $0.01\text{ J/kg}$), przyspieszając wielokrotne iteracje sieciowe w Etapie M3.
   * **Interpolacja tablic offline:**
     * krzywa nasycenia 1D po ciśnieniu $p$ — interpolacja odcinkami monotoniczna;
     * obszar jednofazowy 2D — interpolacja dwuliniowa na siatce $(p, \Delta T_{\text{względem nasycenia}})$, co zapobiega niefizycznemu uśrednianiu właściwości w poprzek linii przemiany fazowej.
4. **Sytuacje brzegowe i awaryjne:**
   * Całkowity zakaz ekstrapolacji poza granice zdefiniowanej tablicy offline (przekroczenie zakresu przerywa obliczenia błędem zakresu danych).
5. **Trwałość i zależności logiczne:**
   * Niestandardowa tablica offline użyta w projekcie jest kopiowana w całości do pliku projektu, zachowując jego pełną przenośność.