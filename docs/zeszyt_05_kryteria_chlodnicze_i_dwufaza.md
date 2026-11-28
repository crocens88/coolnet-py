# ZESZYT TEMATYCZNY 05: KRYTERIA CHŁODNICZE, DOBÓR ŚREDNIC I PRZEPŁYW DWUFAZOWY

## Zakres i zasady nadrzędne
Dokument definiuje warstwę inżynierii chłodniczej oraz przepływu dwufazowego ciecz–para budowaną na bazie fundamentów z Zeszytów 01–04. Wszystkie obliczenia wewnętrzne realizowane są w podstawowych jednostkach układu SI ($\text{Pa}$, $\text{K}$, $\text{m}$, $\text{kg/s}$, $\text{J/kg}$, $\text{W}$, $\text{N/m}$). Zależności fizyczne i kryteria projektowe oparto na publikacjach:
* H. Müller-Steinhagen, K. Heck, *A simple friction pressure drop correlation for two-phase flow in pipes*, Chemical Engineering and Processing, Vol. 20, Issue 6, 1986, s. 297–308,
* S.Z. Rouhani, E. Axelsson, *Calculation of void volume fraction in the subcooled and quality boiling regions*, International Journal of Heat and Mass Transfer, Vol. 13, Issue 2, 1970, s. 383–393,
* D. Steiner, w: *VDI Heat Atlas*, wyd. 2, Springer, 2010, sekcja Hbb (udział pustek w rurach poziomych i nachylonych) oraz sekcja L2 (spadki ciśnienia w przepływie dwufazowym),
* G.B. Wallis, *One-Dimensional Two-Phase Flow*, McGraw-Hill, 1969, rozdz. 11 (bezwymiarowe kryterium zalewania filmu cieczowego $j_g^*$),
* M.L. Jacobs, F.C. Scheideman, S.M. Kazem, N.A. Macken, *Oil Transport by Refrigerant Vapor*, ASHRAE Transactions, Vol. 82, Part 2, 1976, s. 318–329,
* *ASHRAE Handbook — Refrigeration* (rozdziały *Refrigerant Piping* oraz *System Practices for Halocarbon Refrigerants* / *Ammonia Refrigerant Systems* / *Carbon Dioxide Refrigerant Systems*),
* Norma PN-EN 12900 (punkty odniesienia parametrów obiegu sprężarkowego).

---

## Moduł 5.1: Bilans mocy chłodniczej parownika i wyznaczanie strumienia masy czynnika

1. **Dane wejściowe i jednostki:**
   * Identyfikator czynnika chłodniczego (z Zeszytu 02, Moduł 2.1) oraz moc chłodnicza parownika $\dot{Q}_0 \ge 0$ ($\text{W}$).
   * Parametry niskiego ciśnienia (parownika) w jednym z wariantów:
     * zadana temperatura nasycenia parowania $T_{0\text{, sat}}$ ($\text{K}$) wraz z punktem odniesienia poślizgu (domyślnie **linia rosy** $x = 1$), albo
     * zadane wprost ciśnienie absolutne parowania $p_0$ ($\text{Pa}$).
   * Tryb zasilania parownika:
     * **Wariant A — Rozprężanie bezpośrednie (układ podkrytyczny, $p_{\text{wys}} < p_{\text{crit}}$):** użyteczne przegrzanie na wylocie parownika $\Delta T_{\text{sh, uż}} \ge 0$ ($\text{K}$) ponad linię rosy oraz stan cieczy przed elementem rozprężnym zadany przez ciśnienie skraplania $p_k$ ($\text{Pa}$) lub temperaturę skraplania $T_{k\text{, sat}}$ ($\text{K}$, domyślnie linia rosy wg PN-EN 12900) i dochłodzenie cieczy $\Delta T_{\text{sc}} \ge 0$ ($\text{K}$) poniżej linii wrzenia $T_{\text{bubble}}(p_k)$ — alternatywnie jawna temperatura cieczy $T_{\text{ciecz}}$ ($\text{K}$) po dochładzaczu. Opcjonalnie dodatkowe przegrzanie nieużyteczne w rurociągu ssawnym $\Delta T_{\text{sh, rur}} \ge 0$ ($\text{K}$) do wyznaczenia stanu na króćcu ssawnym sprężarki.
     * **Wariant B — Rozprężanie bezpośrednie (układ transkrytyczny, np. $\text{CO}_2$ przy $p_{\text{gc}} \ge p_{\text{crit}}$):** przegrzanie użyteczne w parowniku $\Delta T_{\text{sh, uż}} \ge 0$ ($\text{K}$), ciśnienie absolutne chłodnicy gazu $p_{\text{gc}}$ ($\text{Pa}$) oraz temperatura czynnika na wylocie z chłodnicy gazu $T_{\text{gc, wyj}}$ ($\text{K}$).
     * **Wariant C — Układ pompowy z recyrkulacją cieczy:** krotność obiegu $N_{\text{rec}} \ge 1.0$ (bezwymiarowa) przy zadanym ciśnieniu parowania $p_0$ ($\text{Pa}$) i opcjonalnym dochłodzeniu cieczy zasilającej $\Delta T_{\text{sc, pomp}} \ge 0$ ($\text{K}$).
2. **Dane wyjściowe i gwarancje:**
   * Ciśnienie parowania $p_0$ ($\text{Pa}$) oraz ciśnienie strony wysokiej $p_{\text{wys}}$ ($\text{Pa}$, w Wariantach A i B).
   * Entalpia właściwa na wlocie do parownika $h_{0\text{, wej}}$ ($\text{J/kg}$), entalpia na wylocie z parownika $h_{0\text{, wyj}}$ ($\text{J/kg}$) oraz jednostkowa wydajność chłodnicza $\Delta h_0 = h_{0\text{, wyj}} - h_{0\text{, wej}}$ ($\text{J/kg}$).
   * Masowy strumień czynnika chłodniczego $\dot{m}$ ($\text{kg/s}$).
   * Stopień suchości mieszaniny za elementem rozprężnym $x_{0\text{, wej}} \in [0, 1)$ (w Wariantach A i B) lub na wylocie mokrego powrotu $x_{0\text{, wyj}} = 1 / N_{\text{rec}}$ (w Wariancie C) oraz pełne stany czynnika dla zasilenia odcinków: cieczowego, dwufazowego za zaworem i ssawnego.
3. **Mechanizm wewnętrzny i wzory krok po kroku:**
   * **Wariant A i B (dławienie izentalpowe w elemencie rozprężnym):**
     * Wyznaczenie stanu przed elementem rozprężnym i jego entalpii $h_{\text{przed ZR}}$: w obszarze podkrytycznym dla $(p_k, \Delta T_{\text{sc}})$ lub $(p_k, T_{\text{ciecz}})$, a w obszarze nadkrytycznym dla $(p_{\text{gc}}, T_{\text{gc, wyj}})$.
     * Przemiana izentalpowa na elemencie rozprężnym: $h_{0\text{, wej}} = h_{\text{przed ZR}}$.
     * Wyznaczenie stanu wylotu parownika w punkcie $(p_0, \Delta T_{\text{sh, uż}})$ dającego entalpię $h_{0\text{, wyj}}$.
     * Jednostkowy efekt chłodniczy i strumień masy:
       $$\Delta h_0 = h_{0\text{, wyj}} - h_{0\text{, wej}}, \qquad \dot{m} = \frac{\dot{Q}_0}{\Delta h_0}$$
     * Stopień suchości za zaworem rozprężnym:
       $$x_{0\text{, wej}} = \frac{h_{0\text{, wej}} - h_L(p_0)}{h_V(p_0) - h_L(p_0)}$$
   * **Wariant C (obieg pompowy):**
     * Strumień odparowujący $\dot{m}_{\text{par}} = \frac{\dot{Q}_0}{h_V(p_0) - h_{0\text{, wej}}}$ oraz całkowity strumień krążący w pętli pompowej:
       $$\dot{m} = N_{\text{rec}} \cdot \dot{m}_{\text{par}}, \qquad x_{0\text{, wyj}} = \frac{1}{N_{\text{rec}}}$$
4. **Sytuacje brzegowe i awaryjne:**
   * Dla $\dot{Q}_0 = 0\text{ W}$ zwracany jest poprawny stan spoczynkowy $\dot{m} = 0\text{ kg/s}$ (z zachowaniem normalizacji progu zerowego z Zeszytu 01, Moduł 1.4).
   * Ciśnienie parowania $p_0 \ge p_{\text{crit}}$ zgłasza twardy błąd termodynamiczny (brak przemiany fazowej wrzenia w parowniku).
   * W Wariantach A i B warunek $p_{\text{wys}} \le p_0$ zgłasza twardy błąd sprzeczności poziomów ciśnień obiegu sprężarkowego.
   * Gdy w Wariancie A stan przed zaworem rozprężnym nie jest cieczą przechłodzoną ani nasyconą ($h_{\text{przed ZR}} > h_L(p_k)$), zgłaszany jest błąd obecności pary przed zaworem rozprężnym.
   * Gdy $\Delta h_0 \le 0\text{ J/kg}$ lub $x_{0\text{, wej}} \ge 1$ (np. zbyt wysoka temperatura wylotowa chłodnicy gazu w układzie transkrytycznym powodująca całkowite odparowanie podczas dławienia), obliczenia przerywane są twardym błędem niewykonalności termodynamicznej obiegu.
5. **Trwałość i zależności logiczne:**
   * Korzysta z Zeszytu 01 (Moduł 1.4) oraz Zeszytu 02 (Moduły 2.1–2.3; dla obiegów pośrednich wody i glikoli równoległy wzór bilansu mocy zdefiniowano w Zeszycie 02, Moduł 2.4). Zasila strumieniem masy $\dot{m}$ i stanami brzegowymi Zeszyt 04 oraz Moduły 5.2–5.5.

---

## Moduł 5.2: Równoważna strata temperatury nasycenia ($\Delta T_{\text{sat}}$) oraz zapas dochłodzenia cieczy

1. **Dane wejściowe i jednostki:**
   * Identyfikator czynnika, rodzaj strefy rurociągu (**strefa ssawna**, **strefa tłoczna**, **strefa cieczowa**, **spływ skroplin**, **rurociąg dwufazowy**, **nośnik pośredni**), ciśnienie wlotowe $p_{\text{wej}}$ ($\text{Pa}$), ciśnienie wylotowe $p_{\text{wyj}}$ ($\text{Pa}$), całkowita strata tarciowa $\Delta p_{\text{f}} = \Delta p_{\text{lin}} + \Delta p_{\text{loc}}$ ($\text{Pa}$) oraz entalpia właściwa na odcinku $h$ ($\text{J/kg}$).
   * Opcjonalne progi projektowe: maksymalna dopuszczalna strata $\Delta T_{\text{sat, max}}$ ($\text{K}$) oraz minimalny wymagany zapas dochłodzenia cieczy na końcu odcinka $\Delta T_{\text{sc, min}}$ ($\text{K}$, domyślnie $2.0\text{ K}$).
2. **Dane wyjściowe i gwarancje:**
   * Całkowita równoważna zmiana temperatury nasycenia $\Delta T_{\text{sat, tot}}$ ($\text{K}$) oraz składowa czysto tarciowa $\Delta T_{\text{sat, f}}$ ($\text{K}$) — albo jawny znacznik nieokreśloności dla płynów bez przemiany fazowej (obszar nadkrytyczny, woda/glikol).
   * Dla strefy cieczowej (podkrytycznej): dochłodzenie na wlocie $\Delta T_{\text{sc, wej}}$ ($\text{K}$), dochłodzenie na wylocie $\Delta T_{\text{sc, wyj}}$ ($\text{K}$), ciśnienie początku wrzenia przy danej entalpii $p_{\text{flash}}$ ($\text{Pa}$), zapas ciśnienia od wtórnego odparowania $\Delta p_{\text{zapas, flash}} = p_{\text{wyj}} - p_{\text{flash}}$ ($\text{Pa}$) oraz ewentualny brakujący przyrost dochłodzenia $\Delta T_{\text{sc, brak}}$ ($\text{K}$).
   * Zbiór ustrukturyzowanych komunikatów diagnostycznych (ostrzeżenia i przekroczenia kryteriów).
3. **Mechanizm wewnętrzny i wzory krok po kroku:**
   * **Wybór krzywej odniesienia nasycenia $T_{\text{sat, ref}}(p)$ (z uwzględnieniem poślizgu *glide* mieszanin zeotropowych):**
     * Dla stref parowych (ssawnej i tłocznej) oraz dwufazowej domyślnie przyjmowana jest **linia rosy** $T_{\text{dew}}(p)$.
     * Dla strefy cieczowej i spływu skroplin domyślnie przyjmowana jest **linia wrzenia** $T_{\text{bubble}}(p)$.
   * **Dokładne wyznaczenie $\Delta T_{\text{sat}}$ (bez przybliżenia liniowego):**
     Gdy $p_{\text{wej}} < p_{\text{crit}}$ oraz $p_{\text{wyj}} < p_{\text{crit}}$:
     $$\Delta T_{\text{sat, tot}} = T_{\text{sat, ref}}(p_{\text{wej}}) - T_{\text{sat, ref}}(p_{\text{wyj}})$$
     $$\Delta T_{\text{sat, f}} = T_{\text{sat, ref}}(p_{\text{wej}}) - T_{\text{sat, ref}}(\max(p_{\text{min}}, p_{\text{wej}} - \Delta p_{\text{f}}))$$
     Wartość dodatnia oznacza stratę temperatury nasycenia wskutek spadku ciśnienia; wartość ujemna (np. w opadającym pionie cieczowym) oznacza przyrost temperatury nasycenia wskutek zysku hydrostatycznego.
   * **Domyślne limity projektowe $\Delta T_{\text{sat, max}}$:**
     * Strefa ssawna: $\Delta T_{\text{sat, tot}} \le 1.0\text{ K}$.
     * Strefa tłoczna: $\Delta T_{\text{sat, tot}} \le 1.0\text{ K}$.
     * Strefa cieczowa: składowa tarciowa $\Delta T_{\text{sat, f}} \le 0.5\text{ K}$ (nadrzędnym kryterium dla całości $\Delta p_{\text{tot}}$ ze słupem cieczy jest brak *flash gasu*).
   * **Analiza zapasu dochłodzenia i progu *flash gasu* w rurociągu cieczowym ($p_{\text{wej}} < p_{\text{crit}}$):**
     * Wyznaczenie ciśnienia nasycenia cieczy $p_{\text{flash}}$ spełniającego warunek $h_L(p_{\text{flash}}) = h$ (metodą bisekcji/siecznych po krzywej wrzenia w granicach $[p_{\text{min}}, p_{\text{crit}})$ z tolerancją $\le 0.1\text{ Pa}$).
     * Jeżeli $p_{\text{wyj}} > p_{\text{flash}}$ i $h < h_L(p_{\text{wyj}})$: wyznaczenie $T_{\text{wyj}} = T(p_{\text{wyj}}, h)$ oraz zapasu dochłodzenia:
       $$\Delta T_{\text{sc, wyj}} = T_{\text{bubble}}(p_{\text{wyj}}) - T_{\text{wyj}}, \qquad \Delta T_{\text{sc, brak}} = \max(0, \Delta T_{\text{sc, min}} - \Delta T_{\text{sc, wyj}})$$
     * Jeżeli $p_{\text{wyj}} \le p_{\text{flash}}$ ($h \ge h_L(p_{\text{wyj}})$): dochłodzenie spada do zera ($\Delta T_{\text{sc, wyj}} = 0\text{ K}$), a wymagana temperatura cieczy na wylocie do utrzymania bezpiecznego zapasu wynosi $T_{\text{wym}} = T_{\text{bubble}}(p_{\text{wyj}}) - \Delta T_{\text{sc, min}}$, co określa brakujące dochłodzenie w układzie.
4. **Sytuacje brzegowe i awaryjne:**
   * Dla stanów nadkrytycznych ($p_{\text{wej}} \ge p_{\text{crit}}$ lub $p_{\text{wyj}} \ge p_{\text{crit}}$) oraz nośników jednofazowych (woda, glikole) pola $\Delta T_{\text{sat}}$ oraz dochłodzenia zwracają status nieokreślony bez przerywania diagnostyki.
   * Zapas $0 < \Delta T_{\text{sc, wyj}} < \Delta T_{\text{sc, min}}$ generuje ostrzeżenie inżynierskie o zbyt małej rezerwie dochłodzenia przed zaworem rozprężnym, natomiast $p_{\text{wyj}} \le p_{\text{flash}}$ generuje alarm krytyczny wtórnego odparowania (*flash gas*).
5. **Trwałość i zależności logiczne:**
   * Wykorzystuje krzywe nasycenia z Zeszytu 02 (Moduł 2.2) oraz wyniki hydrauliki z Zeszytu 04 (Moduł 4.5). Zasila automatyczny dobór średnic w Module 5.4 oraz raportowanie diagnostyczne.

---

## Moduł 5.3: Kryteria prędkości przepływu oraz porywania oleju w poziomach i pionach

1. **Dane wejściowe i jednostki:**
   * Rodzaj strefy rurociągu, identyfikator czynnika, średnica wewnętrzna rury $d_w$ ($\text{m}$), długość odcinka $L$ ($\text{m}$), zmiana rzędnej wysokości $\Delta z$ ($\text{m}$), gęstość pary/płynu $\rho$ ($\text{kg/m}^3$), obliczona prędkość minimalna i maksymalna w odcinku $v_{\text{min, odc}}, v_{\text{max, odc}}$ ($\text{m/s}$) przy obciążeniu znamionowym.
   * Parametry olejowe i eksploatacyjne: gęstość efektywna oleju sprężarkowego $\rho_{\text{oil}}$ ($\text{kg/m}^3$, domyślnie $950\text{ kg/m}^3$), flaga wymagalności transportu oleju z czynnikiem oraz minimalny ułamek obciążenia częściowego układu $r_{\text{min}} \in (0, 1]$ (domyślnie $1.0$ dla stałej wydajności, np. $0.30$ dla układów regulowanych).
   * Konfigurowalny górny limit prędkości $v_{\text{max, lim}}$ ($\text{m/s}$).
2. **Dane wyjściowe i gwarancje:**
   * Klasyfikacja orientacji odcinka pod kątem powrotu oleju (**odcinek wznoszący / pion** vs **odcinek poziomy lub opadający**).
   * Wymagana minimalna prędkość porywania oleju $v_{\text{min, oil}}$ ($\text{m/s}$, gdy kryterium jest aktywne), rzeczywista prędkość przy obciążeniu minimalnym $v_{\text{part}}$ ($\text{m/s}$), bezwymiarowy parametr Wallisa $j_g^*$, status powrotu oleju przy $100\%$ i przy obciążeniu częściowym $r_{\text{min}}$ oraz status nieprzekroczenia $v_{\text{max, lim}}$.
3. **Mechanizm wewnętrzny i wzory krok po kroku:**
   * **Klasyfikacja nachylenia rurociągu:**
     * Dla $L > 0$ i $\Delta z / L > 0.02$ (wznios powyżej $2\%$ przeciwnie do grawitacji) odcinek traktowany jest pod kątem powrotu oleju jako **wznoszący (pion)**; dla $\Delta z / L \le 0.02$ (poziomy oraz spadki zgodne z kierunkiem przepływu) lub $L = 0$ — jako **poziomy/opadający**.
   * **Minimalna prędkość porywania oleju w rurociągach parowych (strefa ssawna i tłoczna):**
     Oparta na bezwymiarowym kryterium Wallisa / Froude'a dla filmu olejowego na ściance (Wallis 1969; Jacobs i in. 1976):
     * Dla odcinka wznoszącego (pionu) przy $\rho < \rho_{\text{oil}}$:
       $$v_{\text{min, pion}} = j_{g\text{, pion}}^* \cdot \sqrt{\frac{g \cdot d_w \cdot (\rho_{\text{oil}} - \rho)}{\rho}}, \qquad j_{g\text{, pion}}^* = 0.80$$
     * Dla odcinka poziomego lub opadającego przy $\rho < \rho_{\text{oil}}$:
       $$v_{\text{min, poziom}} = \max\left(v_{\text{min, próg}}, \; j_{g\text{, poziom}}^* \cdot \sqrt{\frac{g \cdot d_w \cdot (\rho_{\text{oil}} - \rho)}{\rho}}\right), \qquad j_{g\text{, poziom}}^* = 0.50, \quad v_{\text{min, próg}} = 1.0\text{ m/s}$$
     * Ocena przy obciążeniu znamionowym sprawdza $v_{\text{min, odc}} \ge v_{\text{min, oil}}$, a przy obciążeniu częściowym ($r_{\text{min}} < 1$) wyznacza prędkość $v_{\text{part}} = r_{\text{min}} \cdot v_{\text{min, odc}}$ i sprawdza warunek $v_{\text{part}} \ge v_{\text{min, oil}}$.
   * **Domyślne górne limity prędkości $v_{\text{max, lim}}$ (ochrona akustyczna, erozyjna i przed uderzeniem hydraulicznym):**
     * Strefa ssawna: $15.0\text{ m/s}$ (dla wysokociśnieniowego $\text{R744}$: $10.0\text{ m/s}$).
     * Strefa tłoczna: $18.0\text{ m/s}$ (dla $\text{R744}$: $12.0\text{ m/s}$).
     * Strefa cieczowa przed zaworem rozprężnym: $1.5\text{ m/s}$.
     * Spływ skroplin ze skraplacza do zbiornika: $0.5\text{ m/s}$.
     * Obiegi wody lodowej i wodnych roztworów glikoli: $2.0\text{ m/s}$.
4. **Sytuacje brzegowe i awaryjne:**
   * Dla amoniaku (`R717` — olej niemieszający się, odprowadzany w odolejaczach i punktach spustowych), a także dla rurociągów cieczowych, spływu skroplin i nośników pośrednich kontrola porywania oleju jest domyślnie wyłączona (chyba że użytkownik jawnie wymusi ją w konfiguracji).
   * Gdy w stanie nadkrytycznym gęstość płynu osiągnie lub przekroczy gęstość oleju ($\rho \ge \rho_{\text{oil}}$), siła wyporu nie cofa filmu olejowego w dół pionu i minimalna prędkość przyjmuje dolny próg ścinania $v_{\text{min, próg}} = 1.0\text{ m/s}$.
   * Dla stanu spoczynku ($\dot{m} = 0\text{ kg/s}$) kontrola minimalnej prędkości porywania oleju jest pomijana (brak fałszywego alarmu dla wyłączonej gałęzi).
5. **Trwałość i zależności logiczne:**
   * Korzysta ze stałej $g$ z Zeszytu 01 (Moduł 1.4) oraz kinematyki z Zeszytu 04 (Moduł 4.1). Zasila dobór średnic i detekcję podwójnych pionów w Module 5.4.

---

## Moduł 5.4: Automatyczny dobór średnicy rury z typoszeregu i podwójne piony (*double riser*)

1. **Dane wejściowe i jednostki:**
   * Wybrany typoszereg rur z katalogu (Zeszyt 03, Moduły 3.1–3.2), wymagane minimalne ciśnienie dopuszczalne rury $p_{\text{proj}}$ ($\text{Pa}$), geometria odcinka ($L$, $\Delta z$, zestaw armatury miejscowej), czynnik i warunki brzegowe oraz znamionowy strumień masy $\dot{m}_{\text{nom}} > 0$ ($\text{kg/s}$) wraz z ułamkiem obciążenia minimalnego $r_{\text{min}} \in (0, 1]$.
   * Aktywne kryteria doboru dla danej strefy: $\Delta T_{\text{sat, max}}$ ($\text{K}$), opcjonalny limit spadku ciśnienia $\Delta p_{\text{max}}$ ($\text{Pa}$) lub jednostkowego spadku tarciowego $R_{\text{max}}$ ($\text{Pa/m}$, np. dla wody/glikolu i transkrytycznego $\text{CO}_2$), $v_{\text{max, lim}}$ ($\text{m/s}$) oraz $\Delta T_{\text{sc, min}}$ ($\text{K}$).
2. **Dane wyjściowe i gwarancje:**
   * Rekomendowana migawka rury z typoszeregu wraz z pełnym wynikiem hydraulicznym i diagnostycznym, albo rekomendacja układu **podwójnego pionu (*double riser*)** złożonego z pary rur `(pion mały, pion pomocniczy)`, albo jednoznaczny status braku rury spełniającej wszystkie kryteria.
   * Uporządkowana tabela porównawcza wszystkich przeanalizowanych średnic typoszeregu z powodami odrzucenia każdego kandydata.
3. **Mechanizm wewnętrzny i wzory krok po kroku:**
   * **Krok 1 — Wstępna filtracja katalogowa:**
     * Kontrola kompatybilności chemicznej materiału typoszeregu z czynnikiem (Zeszyt 03, Moduł 3.2).
     * Odrzucenie rur o dopuszczalnym ciśnieniu roboczym $p_{\text{max}} < \max(p_{\text{proj}}, p_{\text{wej}})$ oraz posortowanie pozostałych kandydatów rosnąco według średnicy wewnętrznej $d_{w, 1} < d_{w, 2} < \dots < d_{w, M}$.
   * **Krok 2 — Ocena pojedynczej rury dla każdego kandydata $i = 1, \dots, M$:**
     * Uruchomienie solvera odcinka jednofazowego (Zeszyt 04, Moduł 4.5) dla $\dot{m}_{\text{nom}}$ (przechwycenie zdławienia akustycznego $\text{Ma} > 0.8$, zdławienia ciśnienia lub *flash gasu* oznacza odrzucenie kandydata $i$ z zapisaniem przyczyny).
     * Sprawdzenie kryteriów górnych przy $\dot{m}_{\text{nom}}$: $v_{\text{max, odc}} \le v_{\text{max, lim}}$, $\Delta T_{\text{sat}} \le \Delta T_{\text{sat, max}}$ (gdy określone), $\Delta p_{\text{f}} \le \Delta p_{\text{max}}$ / $R \le R_{\text{max}}$ (gdy zadane) oraz $\Delta T_{\text{sc, wyj}} \ge \Delta T_{\text{sc, min}}$ (w strefie cieczowej).
     * Sprawdzenie powrotu oleju przy $\dot{m}_{\text{nom}}$ oraz (gdy $r_{\text{min}} < 1$) przy $\dot{m}_{\text{min}} = r_{\text{min}} \cdot \dot{m}_{\text{nom}}$.
     * Wybierana jest **najmniejsza średnica wewnętrzna $d_{w, i}$** spełniająca jednocześnie wszystkie powyższe warunki (minimalizacja kosztu i zładu czynnika).
   * **Krok 3 — Detekcja i dobór podwójnego pionu (*double riser*):**
     Gdy w wznoszącym rurociągu parowym ($\Delta z / L > 0.02$) z aktywnym powrotem oleju i $r_{\text{min}} < 1$ żadna pojedyncza rura nie spełnia wszystkich warunków, lecz istnieje rura spełniająca kryteria przy $100\%$ obciążenia (która zawodzi tylko na powrocie oleju przy obciążeniu częściowym $r_{\text{min}}$):
     1. **Dobór małego pionu ($d_{w\text{, A}}$):** wybierana jest największa średnica zapewniająca przy strumieniu $\dot{m}_{\text{min}} = r_{\text{min}} \cdot \dot{m}_{\text{nom}}$ prędkość $v_{\text{A}}(\dot{m}_{\text{min}}) \ge v_{\text{min, pion}}(d_{w\text{, A}})$ przy zachowaniu $\Delta T_{\text{sat}}(\dot{m}_{\text{min}}) \le \Delta T_{\text{sat, max}}$ i $v_{\text{A}}(\dot{m}_{\text{min}}) \le v_{\text{max, lim}}$ (gdy dolny syfon zamyka pion pomocniczy olejem).
     2. **Dobór pionu pomocniczego ($d_{w\text{, B}}$):** spośród rur typoszeregu wyszukiwana jest najmniejsza średnica $d_{w\text{, B}}$, dla której przy pracy równoległej obu pionów na pełnym obciążeniu ($\dot{m}_{\text{A}} + \dot{m}_{\text{B}} = \dot{m}_{\text{nom}}$ oraz równych spadkach ciśnienia $\Delta p_{\text{tot, A}}(\dot{m}_{\text{A}}) = \Delta p_{\text{tot, B}}(\dot{m}_{\text{B}})$ wyznaczanych metodą bisekcji/siecznych dla podziału strumienia) spełnione są jednocześnie: $\Delta T_{\text{sat}} \le \Delta T_{\text{sat, max}}$, $v_{\text{max}} \le v_{\text{max, lim}}$ oraz $v_{\text{A}}(\dot{m}_{\text{A}}) \ge v_{\text{min, pion}}(d_{w\text{, A}})$ i $v_{\text{B}}(\dot{m}_{\text{B}}) \ge v_{\text{min, pion}}(d_{w\text{, B}})$.
4. **Sytuacje brzegowe i awaryjne:**
   * Niekompatybilność chemiczna materiału z czynnikiem (np. miedź z amoniakiem) przerywa dobór błędem bezpieczeństwa z Zeszytu 03.
   * Jeżeli w wysokim pionie cieczowym sam ciężar słupa hydrostatycznego $\rho_L g \Delta z$ przekracza dostępny zapas dochłodzenia niezależnie od średnicy rury, algorytm zwraca czytelny wniosek diagnostyczny o konieczności zwiększenia dochłodzenia cieczy lub ciśnienia wlotowego zamiast pozornego powiększania rury.
5. **Trwałość i zależności logiczne:**
   * Integruje katalog Zeszytu 03, solver Zeszytu 04 oraz kryteria Modułów 5.2–5.3. Przekazuje wybraną migawkę rury bezpośrednio do definicji odcinka.

---

## Moduł 5.5: Hydraulika i hydrostatyka przepływu dwufazowego ciecz–para

1. **Dane wejściowe i jednostki:**
   * Identyfikator czynnika chłodniczego, migawka rury ($d_w, A, k$), długość $L$ ($\text{m}$), zmiana wysokości $\Delta z$ ($\text{m}$), zestaw armatury miejscowej, strumień masy $\dot{m} \ge 0$ ($\text{kg/s}$), ciśnienie absolutne na wlocie $p_{\text{wej}} < p_{\text{crit}}$ ($\text{Pa}$) oraz stan wejściowy zadany przez stopień suchości $x_{\text{wej}} \in [0, 1]$ albo entalpię właściwą $h_{\text{wej}} \in [h_L(p_{\text{wej}}), h_V(p_{\text{wej}})]$ ($\text{J/kg}$).
   * Tryb przemiany wzdłuż rurociągu: **przemiana izentalpowa ($h = \text{const}$)** z aktualizacją stopnia suchości $x(p)$ wraz ze spadkiem ciśnienia (domyślnie) albo **stały stopień suchości ($x = \text{const}$)**.
2. **Dane wyjściowe i gwarancje:**
   * Na wlocie i wylocie: ciśnienie $p$ ($\text{Pa}$), temperatura nasycenia, stopień suchości $x \in [0, 1]$, przekrojowy udział objętościowy pary (*void fraction*) $\alpha \in [0, 1]$, gęstość z poślizgiem $\rho_{\text{slip}}$ ($\text{kg/m}^3$), gęstość homogeniczna $\rho_{\text{hom}}$ ($\text{kg/m}^3$) oraz prędkość homogeniczna $v_{\text{hom}}$ ($\text{m/s}$) i prędkości rzeczywiste faz $v_L, v_V$ ($\text{m/s}$).
   * Składowe bilansu ciśnienia w $\text{Pa}$: strata liniowa $\Delta p_{\text{lin, 2P}}$, strata miejscowa $\Delta p_{\text{loc, 2P}}$, składowa hydrostatyczna $\Delta p_{\text{stat, 2P}}$, składowa przyspieszenia pędu $\Delta p_{\text{acc, 2P}}$, całkowita zmiana ciśnienia $\Delta p_{\text{tot, 2P}}$, równoważna strata $\Delta T_{\text{sat}}$ ($\text{K}$) oraz liczba użytych podsegmentów dyskretyzacji $N$.
3. **Mechanizm wewnętrzny i wzory krok po kroku:**
   * **Udział pustek $\alpha$ (korelacja Rouhaniego-Axelssona 1970 z parametrem rozkładu Steinera):**
     Dla $x = 0 \implies \alpha = 0$; dla $x = 1 \implies \alpha = 1$. Dla $0 < x < 1$ przy $G = \dot{m} / A > 0$ oraz znanym napięciu powierzchniowym $\sigma > 0$:
     $$C_0 = 1 + 0.12(1 - x), \qquad u_{GU} = 1.18(1 - x)\left[\frac{g \cdot \sigma \cdot (\rho_L - \rho_V)}{\rho_L^2}\right]^{0.25}$$
     $$\alpha = \frac{x}{\rho_V}\left[C_0\left(\frac{x}{\rho_V} + \frac{1 - x}{\rho_L}\right) + \frac{u_{GU}}{G}\right]^{-1}$$
     Gęstości mieszaniny oraz objętość właściwa pędu $v_{\text{mom}}$ ($\text{m}^3/\text{kg}$):
     $$\rho_{\text{slip}} = \alpha \cdot \rho_V + (1 - \alpha) \cdot \rho_L, \qquad \frac{1}{\rho_{\text{hom}}} = \frac{x}{\rho_V} + \frac{1 - x}{\rho_L}, \qquad v_{\text{mom}} = \frac{x^2}{\alpha \cdot \rho_V} + \frac{(1 - x)^2}{(1 - \alpha) \cdot \rho_L}$$
   * **Jednostkowy spadek tarciowy liniowy — korelacja Müllera-Steinhagena i Hecka (1986):**
     Wyznaczenie jednofazowych gradientów ciśnienia dla całego strumienia masy $G$ płynącego jako czysta ciecz nasycona ($A_{\text{MSH}}$ przy $\text{Re}_{L0} = G d_w / \mu_L$) oraz jako czysta para nasycona ($B_{\text{MSH}}$ przy $\text{Re}_{V0} = G d_w / \mu_V$), z użyciem ciągłego współczynnika tarcia $\lambda$ z Zeszytu 04 (Moduł 4.2):
     $$A_{\text{MSH}} = \lambda_{L0} \cdot \frac{G^2}{2 \cdot \rho_L \cdot d_w}, \qquad B_{\text{MSH}} = \lambda_{V0} \cdot \frac{G^2}{2 \cdot \rho_V \cdot d_w}$$
     $$\left(\frac{\mathrm{d}p}{\mathrm{d}L}\right)_{\text{lin, 2P}} = \left[A_{\text{MSH}} + 2(B_{\text{MSH}} - A_{\text{MSH}})x\right](1 - x)^{1/3} + B_{\text{MSH}} \cdot x^3$$
     Dla $x = 0$ oraz $x = 1$ wzór przechodzi dokładnie w równania jednofazowe z Zeszytu 04 bez skoku na granicy faz.
   * **Opory miejscowe oraz składowa hydrostatyczna na segmencie o długości $\Delta L$ i wzniosie $\Delta z_k$:**
     * Opory miejscowe liczone są w modelu homogenicznym z gęstością $\rho_{\text{hom}}$ (oraz efektywnym współczynnikiem tarcia $\lambda_{\text{eff}} = \left(\frac{\mathrm{d}p}{\mathrm{d}L}\right)_{\text{lin, 2P}} \frac{2 \rho_{\text{hom}} d_w}{G^2}$ dla kształtek typu $L_{\text{eq}}/d_w$):
       $$\Delta p_{\text{loc, 2P}} = \left(\sum_i n_i \zeta_{\text{eff, }i}\right) \frac{G^2}{2 \cdot \rho_{\text{hom}}}$$
     * Składowa hydrostatyczna wykorzystuje rzeczywistą gęstość przekrojową z poślizgiem:
       $$\Delta p_{\text{stat, 2P}} = \rho_{\text{slip}} \cdot g \cdot \Delta z_k$$
   * **Dyskretyzacja i składowa przyspieszenia pędu:**
     * Gdy wstępny względny spadek ciśnienia spełnia $|\Delta p_{\text{tot, 1}}| / p_{\text{wej}} > 0.02$, rurociąg dzielony jest automatycznie na $N = \min\left(100, \max\left(5, \lceil |\Delta p_{\text{tot, 1}}| / (0.01 \cdot p_{\text{wej}}) \rceil\right)\right)$ równych podsegmentów.
     * W każdym podsegmencie uwzględniana jest zmiana pędu strugi:
       $$\Delta p_{\text{acc, }k} = G^2 \cdot \left(v_{\text{mom, }k\text{, wyj}} - v_{\text{mom, }k\text{, wej}}\right)$$
4. **Sytuacje brzegowe i awaryjne:**
   * Dla spoczynku ($\dot{m} = 0\text{ kg/s}$) straty tarciowe i przyspieszenia wynoszą $0\text{ Pa}$, a do hydrostatyki przyjmowany jest udział homogeniczny $\alpha_{\text{hom}} = \frac{x / \rho_V}{x / \rho_V + (1 - x) / \rho_L}$. Ten sam bezpieczny wariant $\alpha_{\text{hom}}$ z ostrzeżeniem diagnostycznym stosowany jest, gdy karta tablicowa offline nie zawiera napięcia powierzchniowego $\sigma$.
   * Gdy w trybie izentalpowym wskutek odzysku hydrostatycznego lub rozprężania mieszanina opuści obszar dwufazowy ($x_k < 0$ — pełne skroplenie w pionie opadającym, albo $x_k > 1$ — całkowite odparowanie), stopień suchości w granicy dwufazy jest bezpiecznie ograniczany z wygenerowaniem ostrzeżenia o przejściu fazowym wzdłuż rury.
   * Spadek ciśnienia poniżej $p_{\text{min}}$ czynnika lub utrata zbieżności członu przyspieszenia ($G^2 |\Delta v_{\text{mom}} / \Delta p| \ge 0.8$) przerywa obliczenia błędem zdławienia przepływu dwufazowego.
5. **Trwałość i zależności logiczne:**
   * Izolowany moduł oparty na Zeszycie 02 (Moduł 2.2), Zeszycie 03 (Moduł 3.3) oraz Zeszycie 04 (Moduł 4.2), przeznaczony dla odcinków za zaworem rozprężnym, mokrych powrotów pompowych i spływu skroplin.