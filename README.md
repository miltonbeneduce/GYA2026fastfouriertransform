# Tone Spectrum Analyzer

Ett lokalt skrivbordsprogram i Python för att analysera och jämföra klangspektra från inspelade toner. Projektet är en del av ett gymnasiearbete inom ljudanalys.

Programmet är tänkt att användas för att jämföra exempelvis samma ton spelad på olika gitarrer eller pianon. Målet är att kunna se grundtoner, övertoner och undertoner i frekvensdomänen utan att förlora den harmoniska strukturen vid brusreducering.

## Projektstatus

Projektet byggs stegvis. Följande delar är klara just nu:

- [x] Körbart lokalt PySide6-program
- [x] Huvudfönster med fem separata flikar
- [x] Guidad inspelning av enskilda toner som FLAC (piano, gitarr, eget instrument)
- [x] Automatisk skapning av programmets datamappar
- [x] Ljudinläsning för WAV, MP3 och FLAC
- [x] Spektral brusreducering med STFT
- [x] Före- och eftervisning av spektrum i brusreduceringsfliken
- [x] Sparande av brusreducerad ljudfil som WAV
- [x] Grundläggande kontrolltest av harmonisk bevaring
- [x] Fullständig FFT-analysflik
- [x] Sparande av FFT-grafer och rådata
- [x] Lagerjämförelse av flera FFT-resultat
- [x] Av/på-kontroller för enskilda lager
- [x] Export av sammanslagna lagergrafer
- [x] Numerisk jämförelse av övertonstoppar mellan flera inspelningar
- [ ] Mer omfattande tester med riktiga inspelningar

## Funktioner

### 1. Toninspelning

Fliken `Note recorder` gör det snabbt att spela in många enskilda toner, till exempel alla tangenter på ett piano eller band 0-12 på alla strängar på en gitarr. Användaren kan:

- Välja instrument: piano med valbart omfång (A0-C8 som standard), gitarr i standardstämning (band 0-12, sträng för sträng från låga E, 78 toner) eller ett eget instrument med namn och tonomfång.
- Välja mikrofon och ett eget mappnamn, exempelvis `Eriks gitarr`.
- Mäta rummets brusnivå så att tröskeln för anslag ställs in automatiskt.
- Se vilken ton som ska spelas härnäst. Efter en nedräkning (3 s som standard, kan ändras eller stängas av med 0) startar inspelningen automatiskt vid anslaget och stoppar när tonen har klingat ut. Nedräkningen gör att klicket från musen eller tangentbordet inte tas upp som anslag.
- Lyssna på tagningen (`L`), ta om den (`R`) och gå vidare till nästa ton (mellanslag).

Varje ton sparas som en FLAC-fil (48 kHz, 24 bit, mono) i `data/raw_audio/<mappnamn>/`, så att filerna direkt kan öppnas i brusreduceringen och FFT-analysen. Filnamnen innehåller instrument, ton och MIDI-nummer, till exempel `piano_C4_060.flac` och `guitar_string6_fret03_G2_043.flac`.

Efterbearbetningen är försiktig så att den inte påverkar klangen:

- Tystnaden före anslaget klipps bort, med 5 ms marginal.
- Tystnaden efter utklingningen klipps bort. 0,3 s svans behålls och avslutas med en mjuk fade-out på 50 ms.
- Ingen normalisering görs, så den naturliga dynamiken mellan tonerna bevaras.

Om signalen klipper, eller om maxlängden nås innan tonen klingat ut, visas en varning.

### 2. Brusreducering

Brusreduceringen är den första färdigbyggda funktionen. Användaren kan:

1. Välja en eller flera ljudfiler (Ctrl/Shift-klick i filväljaren) eller en hel mapp med **Select folder…**. Filerna visas i en lista sorterad efter namn.
2. Klicka på en fil i listan för att läsa in den som en monosignal utan att ändra samplingsfrekvensen.
3. Visa ett spektrum före och efter brusreduceringen.
4. Spara den behandlade signalen som en ny WAV-fil, eller brusreducera och spara alla filer i listan på en gång med **Reduce noise and save all**.

Filer från `data/raw_audio/<mappnamn>/` sparas i `data/cleaned_audio/<mappnamn>/`, så att en inspelningsomgång hålls samlad.

Brusreduceringen använder inte ett enkelt lågpassfilter. Ett lågpassfilter skulle kunna ta bort höga övertoner även om de tillhör själva tonen. I stället används en försiktig spektral gate:

- Signalen delas upp i tids- och frekvensfönster med STFT.
- De tystaste 20 procenten av fönstren används för att uppskatta brusgolvet.
- Frekvenskomponenter nära brusgolvet dämpas med en mjuk mask.
- En maskgolvnivå på 20 procent förhindrar hård bortklippning.
- Lokalt tydliga spektrala toppar skyddas för att bevara grundtoner och övertoner.
- Masken jämnas försiktigt ut för att minska risken för så kallat musikaliskt brus.

Algoritmen kan fortfarande behöva finjusteras för olika typer av inspelningar. Särskilt varierande eller icke-stationärt brus bör testas med riktiga ljudfiler innan slutliga slutsatser dras i rapporten.

### 3. FFT-analys

FFT-fliken är implementerad som en självständig funktion. Användaren kan:

- Välja en eller flera WAV-, MP3- eller FLAC-filer, eller en hel mapp, och klicka på en fil i listan för att analysera den.
- Ange ett tonnamn, exempelvis `A4`, och instrument, exempelvis `guitar`.
- Beräkna en ensidig FFT över hela ljudsignalen.
- Visa frekvens på x-axeln och amplitud i dB på y-axeln.
- Normalisera spektrumet så att den starkaste toppen visas som 0 dB.
- Visa och exportera frekvensområdet 0 till 5000 Hz.
- Spara både diagrammet som PNG och frekvens/amplitud-paren som CSV.
- Analysera och spara PNG och CSV för alla filer i listan på en gång med **Analyze and save all** (filnamnet används som tonnamn).
- Zooma och panorera i diagrammet, markera flera datapunkter och spara urvalet som CSV.

FFT:n använder ett Hann-fönster för att minska läckage från signalens ändpunkter. En fönsterkorrigering används före amplitudberäkningen. Det starkaste synliga FFT-värdet normaliseras till 0 dB, och övriga värden visas relativt toppen. Resultatet sparas i `data/fft_results/` med tonnamn, instrument och tidsstämpel i filnamnet. Filer från en undermapp, till exempel `data/raw_audio/Eriks gitarr/`, sparas i `data/fft_results/Eriks gitarr/`. Om samplingsfrekvensen ger en lägre Nyquistfrekvens än 5000 Hz används den lägre gränsen automatiskt.

### 4. Lagerjämförelse

Lagerjämförelsefliken är implementerad och arbetar med CSV-filerna från FFT-fliken. Användaren kan:

- Lägga till flera sparade FFT-resultat samtidigt, eller alla CSV-filer i en mapp med **Add folder…**. Nya filer läggs till bland de lager som redan finns, så att resultat från olika mappar (till exempel olika instrument) kan jämföras. Har två filer samma namn visas mappnamnet framför.
- Visa eller dölja alla lager på en gång med **Show all** och **Hide all**.
- Visa kurvorna överlagrade i samma diagram.
- Slå av och på varje lager med en individuell checkbox.
- Se en legend med lagrens filnamn (döljs när fler än 20 lager visas samtidigt, eftersom den annars täcker diagrammet).
- Zooma och panorera, markera datapunkter från flera lager och spara urvalet som CSV.
- Exportera de synliga lagren som en ny PNG-fil.

Lagren visas med kontrasterande färger och lätt transparens inom 0-5000 Hz. Exporterna sparas i `data/layered_exports/` med tidsstämpel i filnamnet.

### 5. Övertonsjämförelse

Fliken `Harmonic comparison` jämför övertonerna i flera inspelningar av samma ton med siffror i stället för grafer. Det kan vara instrument av samma typ (flera gitarrer) eller av olika typ (gitarr och piano). Både originalfiler och brusreducerade filer fungerar, och de kan ligga i samma jämförelse. Användaren:

- Lägger till filer med **Add files…** och **Add folder…**. Filerna läggs till i listan i stället för att ersätta den, så att till exempel alla A4 från olika instrumentmappar kan samlas. **Remove selected** tar bort en fil.
- Anger tonen som tonnamn (`A4`, `Bb3`, `C#5`) eller som frekvens (`440`, `440 Hz`, `261,63`). Den tolkade frekvensen visas bredvid fältet (A4 = 440 Hz, liksvävande stämning).
- Ändrar vid behov inställningarna och klickar **Analyze all**.

Resultatet visas i två tabeller. Saknade övertoner visas som "–", inte som 0. Håll muspekaren över en kolumnrubrik för en förklaring av måttet, och över en cell för detaljer (till exempel hur många dB över brusgolvet en topp låg).

#### Så går analysen till

1. **Inläsning.** Filen läses in som mono (kanalerna medelvärdesbildas) i sin egen samplingsfrekvens. Allt räknas i Hz och sekunder, så filer med olika samplingsfrekvens kan jämföras utan omsampling.
2. **Samma del av varje inspelning.** Anslaget är det första 10 ms-blocket vars nivå ligger inom 30 dB från det starkaste blocket. Analysfönstret börjar `Skip attack` (0,20 s) efter anslaget och är `Window` (0,50 s) långt, lika långt för alla filer. Räcker inte filen till kortas fönstret och raden får en varning.
3. **Spektrum.** Samma FFT-funktion som FFT-fliken används (Hann-fönster), men över hela frekvensområdet upp till Nyquistfrekvensen och med zero-padding ×8: nollor läggs till efter fönstret så att FFT:n blir 8 gånger längre. Upplösningen blir inte bättre (den är 1 / fönsterlängden = 2 Hz), men spektrumet beräknas i ett tätare rutnät (0,25 Hz), så topparna kan mätas noggrannare.
4. **Toppar.** Grundtonen söks inom ±3 % av den angivna frekvensen och överton n inom ±3 % av n · f0, där f0 är den *uppmätta* grundtonen. Sökområdet blir aldrig bredare än ±½ f0, så att två övertoners områden inte överlappar. Toppens frekvens och nivå förfinas med **parabolisk interpolation**: en parabel läggs genom de tre dB-värdena kring maximum, och parabelns topp ger frekvens och nivå mellan FFT-punkterna. En topp räknas bara om inget inom ±3 FFT-bins är högre, inte heller utanför sökområdet. Annars kunde sidoloben från en stark topp strax utanför området tas för en överton.
5. **Brusgolv och tröskel.** Brusgolvet mäts lokalt kring varje överton, eftersom bruset sällan är lika starkt vid alla frekvenser. Det mäts i bandet ±½ f0 runt toppen, utan toppen själv (±3 bins). Golvet är brusets medelnivå, uppskattad som medianen + 1,6 dB. För slumpmässigt brus ligger medeleffekten 1,6 dB över medianen, och medianen påverkas inte av toppar och sidolober. En överton räknas som hittad om toppen ligger minst `Threshold` (10 dB) över golvet. Att jämföra direkt mot medianen visade sig ge för många falska övertoner: den högsta av många bruspunkter i ett brett sökområde ligger ofta 8–10 dB över medianen. I tester med rent brus gav det 1–4 falska övertoner per fil mot 0,15–0,25 med medelnivån.

Övertonerna numreras som deltoner: H1 är grundtonen, H2 den första övertonen och så vidare. `Max harmonic` = 15 betyder att H2–H15 analyseras.

#### Tabell 1: en rad per fil

- **f0 (Hz)**: uppmätt grundton.
- **Δ cent**: grundtonens avvikelse från den angivna tonen. Cent = 1200 · log2(f / f_ref); 100 cent är ett halvtonsteg och positivt betyder för högt.
- **Found**: antal hittade övertoner (H2 och uppåt; grundtonen räknas inte).
- **Hn dB**: övertonens styrka relativt grundtonen, Ln − L1 i dB. Eftersom allt mäts mot grundtonen påverkar inspelningsvolymen inte värdet. −6 dB är halva grundtonens amplitud, och ett positivt värde betyder att övertonen är starkare än grundtonen.
- **Hn ¢**: övertonens avvikelse från exakt n · f0 i cent, alltså inharmonicitet. Strängar är lite styva, så deras övertoner hamnar något för högt, och mer ju högre n är. Det syns tydligast hos piano.
- **Centroid (Hz)**: spektral tyngdpunkt, Σ fn·An / Σ An över de hittade topparna inklusive grundtonen. An är den linjära amplituden relativt grundtonen, 10^(Hn/20). Ett högre värde betyder en ljusare klang.
- **Centroid ×f0**: tyngdpunkten delad med f0, så att den kan jämföras mellan olika toner.
- **Odd/even (dB)**: 10 · log10(Σ An² för udda övertoner H3, H5 … / Σ An² för jämna H2, H4 …). Grundtonen räknas inte, eftersom den är referens för alla nivåer. Positivt betyder att de udda övertonerna dominerar, vilket ger en ihålig klang som hos en klarinett. Värdet är "–" om någon av grupperna saknar hittade övertoner.
- **Warnings**: för kort fönster, möjlig klippning i fönstret eller att grundtonen inte hittades. En fil utan hittad grundton får "–" i alla mått.

Kryssrutan **Show cent columns** döljer eller visar ¢-kolumnerna.

#### Tabell 2: alla mot alla

Matrisen visar hur lika två filers övertonsprofiler är. Med **Show** väljs vilket mått cellerna visar, och tooltipen visar alltid båda måtten och hur många övertoner som jämfördes.

- **Similarity (%)**: cosinuslikhet, (a · b) / (|a| · |b|), mellan vektorerna med övertonernas linjära relativa amplituder H2, H3 …. Grundtonen tas inte med eftersom den alltid är 1 och bara skulle höja likheten. 100 % betyder samma form på övertonsprofilen.
- **Mean |ΔdB|**: medelvärdet av |Hn(a) − Hn(b)| i dB över de jämförda övertonerna.

**Saknade övertoner** hanteras så här:

- Om en överton hittas i den ena filen men inte i den andra används den andra filens lokala brusgolv som nivå. Övertonen kan där vara högst så stark som bruset.
- Om övertonen saknas i båda filerna, eller ligger över någon av filernas Nyquistfrekvens, hoppas den över för det paret.
- Filer där grundtonen inte hittades kan inte jämföras och får "–".

Färgen är en blå skala där mörkare betyder mer lika, i båda visningarna. Skalan sträcker sig från det lägsta till det högsta värdet i den aktuella matrisen (diagonalen räknas inte), så den visar skillnader inom just den jämförelsen.

**Tolkning.** De två måtten svarar på olika frågor. Cosinuslikheten domineras av de starkaste övertonerna, medan Mean |ΔdB| väger alla övertoner lika, även de svaga. I provinspelningarna fick till exempel en akustisk gitarr och pianot (A4) 96 % likhet men 20 dB i medelskillnad, eftersom H2 är den klart starkaste övertonen i båda.

#### Inställningar

- **Tone**: den spelade tonen.
- **Max harmonic**: högsta delton som analyseras (15).
- **Threshold**: minsta avstånd över brusgolvet (10 dB).
- **Search range ±**: sökområdet runt den förväntade frekvensen (3 %).
- **Skip attack** och **Window**: var analysfönstret börjar efter anslaget (0,20 s) och hur långt det är (0,50 s).
- **Zero padding**: hur mycket längre FFT:n görs (×8).
- **Follow inharmonicity** (av som standard) är till för piano. Pianosträngar är så styva att de höga övertonerna kan ligga mer än 3 % från n · f0. Då missas de, eller så hamnar fel delton i sökområdet. Med rutan ikryssad används modellen för en styv sträng, fn = n · F · √(1 + B · n²). Konstanten B anpassas med minsta kvadratmetoden till de övertoner som redan hittats, och nästa sökområde flyttas dit modellen förutsäger att övertonen ligger.

## Teknisk struktur

```text
project_root/
├── main.py
├── README.md
├── requirements.txt
├── gui/
│   ├── __init__.py
│   ├── main_window.py
│   ├── note_recorder_tab.py
│   ├── noise_reduction_tab.py
│   ├── fft_analysis_tab.py
│   ├── layer_comparison_tab.py
│   ├── harmonic_comparison_tab.py
│   └── file_list.py
├── core/
│   ├── __init__.py
│   ├── audio_io.py
│   ├── notes.py
│   ├── note_recording.py
│   ├── noise_reduction.py
│   ├── fft_processing.py
│   ├── layer_export.py
│   └── harmonic_analysis.py
├── tests/
│   ├── test_note_recording.py
│   ├── test_noise_reduction.py
│   ├── test_notes.py
│   └── test_harmonic_analysis.py
└── data/
	├── raw_audio/
	├── cleaned_audio/
	├── fft_results/
	└── layered_exports/
```

### Ansvarsfördelning

- `main.py`: startar QApplication och huvudfönstret.
- `gui/main_window.py`: skapar huvudfönstret, de fem flikarna och datamapparna.
- `gui/note_recorder_tab.py`: gränssnitt för guidad inspelning av enskilda toner.
- `gui/noise_reduction_tab.py`: gränssnitt för ljudval, förhandsvisning och sparande.
- `gui/fft_analysis_tab.py`: gränssnitt för FFT-analys och export.
- `gui/layer_comparison_tab.py`: gränssnitt för att välja, toggla och exportera FFT-lager.
- `gui/harmonic_comparison_tab.py`: gränssnitt för övertonsjämförelsen (inställningar och de två tabellerna).
- `gui/file_list.py`: gemensam fillista med knappar för filer och mappar.
- `core/audio_io.py`: läser ljudfiler och sparar WAV-filer.
- `core/notes.py`: tonnamn, MIDI-nummer och frekvenser, till exempel `parse_tone("A4")` = 440 Hz.
- `core/note_recording.py`: tonlistor, detektering av anslag och tystnad, klippning och FLAC-export.
- `core/noise_reduction.py`: innehåller den spektrala brusreduceringen.
- `core/fft_processing.py`: FFT-beräkning samt PNG- och CSV-export.
- `core/layer_export.py`: läser FFT-CSV-filer och sparar överlagrade PNG-grafer.
- `core/harmonic_analysis.py`: övertonsanalysen och jämförelsen. Modulen innehåller inga Qt-importer, så alla funktioner kan testas fristående.

## Installation

Projektet är avsett för Python 3.10 eller senare. På Windows kan den lokala virtuella miljön skapas och aktiveras så här:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Om PowerShell hindrar aktivering i den aktuella terminalen kan den här inställningen användas tillfälligt för processen:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
```

Det går även att köra programmets Python direkt utan att aktivera miljön:

```powershell
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Starta programmet

Från projektroten körs:

```powershell
.\venv\Scripts\python.exe main.py
```

Vid programstart skapas följande mappar automatiskt om de saknas:

- `data/raw_audio/`: originalinspelningar som användaren vill analysera.
- `data/cleaned_audio/`: sparade brusreducerade WAV-filer.
- `data/fft_results/`: PNG- och CSV-resultat från FFT-analysen.
- `data/layered_exports/`: exporter från lagerjämförelsen.

## Använd toninspelningen

1. Starta programmet och öppna fliken `Note recorder`.
2. Välj instrument och, för piano eller eget instrument, lägsta och högsta ton.
3. Välj mikrofon och skriv ett mappnamn, exempelvis `Eriks gitarr`.
4. Var tyst och klicka på `Measure noise` så att tröskeln ställs in. Den röda linjen i nivåmätaren visar tröskeln.
5. Klicka på `Start session` och spela tonen som visas.
6. När det står `Saved ✓`: tryck mellanslag för nästa ton, `R` för att ta om eller `L` för att lyssna. `Skip` hoppar över en ton.

Tips: dämpa strängen eller släpp tangenten innan du trycker mellanslag, så att nästa inspelning inte startar av den förra tonen. Höj `Max length per note` för långa pianotoner i basen.

## Använd brusreduceringen

1. Starta programmet.
2. Öppna fliken `Noise reduction`.
3. Klicka på `Select audio file`.
4. Välj en WAV-, MP3- eller FLAC-fil. Originalinspelningar kan exempelvis ligga i `data/raw_audio/`.
5. Kontrollera före- och efterkurvorna i spektrumdiagrammet.
6. Klicka på `Reduce noise and save` när resultatet är rimligt.
7. Den nya filen sparas i `data/cleaned_audio/` med tidsstämpel i filnamnet.

Diagrammet visar hela det analyserade frekvensområdet i brusreduceringsfliken. Begränsningen till 0-5000 Hz gäller den separata FFT-analysen, inte brusreduceringens preview.

## Använd FFT-analysen

1. Starta programmet.
2. Öppna fliken `FFT analysis`.
3. Klicka på `Select audio file` och välj en WAV-, MP3- eller FLAC-fil.
4. Ange tonnamn och instrument för ett tydligt filnamn.
5. Klicka på `Analyze FFT`.
6. Kontrollera spektrumet mellan 0 och 5000 Hz; den starkaste toppen är 0 dB.
7. Använd diagramverktygen för att zooma eller panorera. Klicka på kurvpunkter för att markera dem och välj `Save selected points` för att exportera urvalet separat.
8. Klicka på `Save PNG and CSV`.

Två filer sparas i `data/fft_results/`: en PNG-bild och en CSV-fil med kolumnerna `frequency_hz` och `amplitude_db`. CSV-filen är den rådata som senare ska användas av lagerjämförelsen.

## Använd lagerjämförelsen

1. Skapa och spara minst två FFT-resultat från fliken `FFT analysis`.
2. Öppna fliken `Layer comparison`.
3. Klicka på `Select FFT CSV files`.
4. Markera en eller flera CSV-filer i `data/fft_results/`.
5. Använd checkboxarna för att slå av eller på enskilda kurvor.
6. Zooma eller panorera och klicka på kurvpunkter för att markera punkter från olika lager. Välj `Save selected points` för att exportera urvalet med lagernamn.
7. Klicka på `Export layered PNG` för att spara den synliga jämförelsen.

Den exporterade bilden sparas i `data/layered_exports/`. `Clear layers` tömmer den aktuella jämförelsen så att en ny uppsättning filer kan väljas.

## Använd övertonsjämförelsen

1. Öppna fliken `Harmonic comparison`.
2. Klicka på `Add files…` eller `Add folder…` och lägg till inspelningar av samma ton, gärna från flera instrumentmappar. Upprepa för varje mapp.
3. Skriv tonen i fältet `Tone`, till exempel `A4` eller `440 Hz`.
4. Klicka på `Analyze all`.
5. Läs av tabellen `Per file` och matrisen `All against all`. Byt mått i matrisen med `Show`, och håll muspekaren över rubriker och celler för förklaringar och detaljer.

Ändras filer eller inställningar efter analysen visas en påminnelse om att klicka på `Analyze all` igen.

## Testning

Kompilera alla Python-moduler:

```powershell
.\venv\Scripts\python.exe -m compileall -q main.py gui core
```

Kör alla enhetstester:

```powershell
.\venv\Scripts\python.exe -m unittest discover -s tests
```

Den första signaltesten använder en syntetisk signal med 440 Hz och 880 Hz samt tillagt brus. Den kontrollerar att:

- den behandlade signalen har samma längd som originalet,
- brusreduceringen sänker den totala energin,
- de tydliga tonkomponenterna fortfarande finns kvar efter behandlingen.

Övertonsjämförelsen testas i `tests/test_harmonic_analysis.py` med syntetiska toner där svaret är känt: 440 Hz plus övertoner med valda dB-nivåer och lite brus. Testerna kontrollerar bland annat att:

- grundtonen mäts inom ±0,5 cent och övertonernas nivåer inom ±0,5 dB,
- en överton som är förskjuten +15 cent mäts till 15 ± 1 cent,
- pianolik inharmonicitet, fn = n · F · √(1 + B · n²), ger de teoretiska centvärdena, och att `Follow inharmonicity` hittar övertoner som ligger utanför ±3 %,
- en överton under brusgolvet räknas som saknad,
- samma ton i 44,1 och 48 kHz, i stereo och i mono, och med en tiondel av volymen ger samma resultat,
- ett kraftigt anslag i början inte påverkar resultatet,
- spektral tyngdpunkt, udda/jämn-kvot, cosinuslikhet och dB-skillnad stämmer med handräknade värden, och att regeln för saknade övertoner följs,
- sidoloben från en stark topp utanför sökområdet inte räknas som överton,
- `calculate_fft` utan zero-padding ger exakt samma resultat som tidigare, så att FFT-fliken inte påverkas.

`tests/test_notes.py` testar tolkningen av tonnamn och frekvenser.

## Roadmap

### Etapp 1: Projektgrund

- [x] Skapa Python-projektets mappstruktur.
- [x] Skapa startfilen `main.py`.
- [x] Skapa ett lokalt PySide6-fönster.
- [x] Skapa oberoende flikar (fem i dag).
- [x] Skapa `data/`-mappstrukturen automatiskt vid start.
- [x] Lägga till beroenden i `requirements.txt`.

### Etapp 2: Brusreducering

- [x] Läsa WAV, MP3 och FLAC.
- [x] Behålla originalets samplingsfrekvens vid inläsning.
- [x] Implementera STFT-baserad brusprofil.
- [x] Implementera mjuk spektral mask.
- [x] Skydda lokalt tydliga tonala toppar.
- [x] Visa före- och efter-spektrum.
- [x] Spara resultatet som tidsstämplad WAV.
- [x] Testa signalens längd och harmoniska bevaring med syntetisk signal.
- [ ] Utvärdera algoritmen på flera riktiga inspelningar.
- [ ] Göra brusparametrar justerbara i gränssnittet.

### Etapp 3: FFT-analys

- [x] Implementera FFT-beräkning i `core/fft_processing.py`.
- [x] Bygga filväljare och analysknapp i FFT-fliken.
- [x] Visa frekvensområdet 0-5000 Hz.
- [x] Visa amplitud på logaritmisk dB-skala.
- [ ] Lägga till val av hela signalen eller ett tidsutsnitt.
- [x] Spara graf som PNG.
- [x] Spara frekvens/amplitud som CSV eller JSON.
- [x] Använda tydliga filnamn med ton, instrument och tidsstämpel.

### Etapp 4: Lagerjämförelse

- [x] Implementera laddning av sparade FFT-resultat.
- [x] Visa flera spektrum som överlagrade kurvor.
- [x] Ge varje lager en egen färg och legendtext.
- [x] Lägga till av/på-kontroll för varje lager.
- [x] Exportera den sammanslagna vyn som PNG.
- [x] Spara exporter i `data/layered_exports/`.

### Etapp 5: Övertonsjämförelse

- [x] Mäta grundton och övertoner med Hann-fönster, zero-padding och parabolisk interpolation.
- [x] Analysera samma tidsfönster efter anslaget i varje inspelning.
- [x] Lokalt brusgolv och inställbar tröskel för hittade övertoner.
- [x] Tabell per fil: grundton, cent, övertonernas nivåer och inharmonicitet, spektral tyngdpunkt och udda/jämn-kvot.
- [x] Matris alla mot alla: cosinuslikhet och genomsnittlig dB-skillnad.
- [x] Följa pianots inharmonicitet (valbart).
- [x] Tester med syntetiska signaler.
- [ ] Exportera tabellerna som CSV.

### Etapp 6: Kvalitet och rapportunderlag

- [ ] Lägga till automatiserade enhetstester för core-funktionerna.
- [ ] Testa olika samplingsfrekvenser och korta ljudfiler.
- [ ] Testa felmeddelanden för korrupta och tomma ljudfiler.
- [ ] Dokumentera metod, parametrar och begränsningar i gymnasiearbetet.
- [ ] Göra ett reproducerbart testprotokoll för jämförelser mellan instrument.
- [ ] Kontrollera paketering och distribution som fristående desktopprogram.

## Begränsningar just nu

- FFT-analysen arbetar över hela signalen; tidsutsnitt är ännu inte implementerat.
- Lagerjämförelsen kräver att CSV-filer först skapas via FFT-fliken.
- Brusreduceringen antar i praktiken att delar av inspelningen representerar bakgrundsbrus.
- En mycket svag eller konstant ton kan påverka uppskattningen av brusgolvet.
- MP3-avkodning kräver att alla ljudberoenden i `requirements.txt` är korrekt installerade.
- Programmet är ännu inte paketerat som en installerbar `.exe`.
- Övertonsjämförelse, piano: varje tangent har två eller tre strängar som svävar mot varandra, så grundtonens och övertonernas styrka kan variera kraftigt över tid. I provinspelningen av A4 var grundtonen cirka 20 dB svagare än H2 i fönstret 0,2–0,7 s men ungefär lika stark före och efter det. Prova olika värden för `Skip attack` innan slutsatser dras.
- Övertonsjämförelse: med tröskeln 10 dB kan enstaka slumpmässiga bruspikar räknas som övertoner. I tester med rent brus hände det 0,15–0,25 gånger per fil (H2–H15), oftast för svaga höga övertoner nära tröskeln. Höj `Threshold` till exempelvis 15 dB om resultaten ska vara säkrare.
- Övertonsjämförelse: vid stark inharmonicitet utan `Follow inharmonicity` kan en överton hamna i grannens sökområde och få fel nummer.
- Övertonsjämförelse: i provinspelningarna gav originalfiler och brusreducerade filer nästan samma nivåer (inom cirka 0,5 dB) och lika många hittade övertoner.

## Licens och källor

Detta repository är ett skolprojekt. Licens och eventuella externa källhänvisningar kompletteras när projektets rapport och distributionsform är fastställda.