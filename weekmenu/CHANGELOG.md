# Changelog

## 0.6.3
- Nieuw statuspaneel bovenaan elk tabblad: zodra de app iets doet, zie je de stappen van die taak, welke stap bezig is, hoeveel er al gedaan is (bijvoorbeeld 49 van 74), hoe lang het nog ongeveer duurt en wat er daarna nog komt.
- Wanneer AI aan het werk is, staat dat erbij, met hoe lang het al duurt.
- Na afloop blijft het resultaat staan ("69 producten gekozen, 5 niet gevonden") tot je het sluit; een fout of een pauze van Collect&Go staat er met de reden bij.
- Ook korte acties zoals de Collect&Go-test tonen een balk zolang de app op antwoord wacht.

## 0.6.2
- Boodschappenlijnen die hetzelfde Colruyt-product kregen (dooiers, eierdooier en eieren worden alle drie "eieren 12 st") gaan nu samen als één product in de winkelmand, met het aantal verpakkingen voor de opgetelde hoeveelheid. Vroeger kreeg elke lijn haar eigen verpakking.
- Bij zulke lijnen staat erbij met welke andere lijnen ze samengaan; de geschatte prijs telt het product één keer.

## 0.6.1
- Een mix die niet gevuld kan worden (bijvoorbeeld geen vis en geen vegetarisch, met te weinig gerechten "gemengd") gaf elke week toch een vis- of vegetarisch gerecht. De app neemt nu een extra gerecht van een soort dat je wel eet, en legt in een tip uit welk soort tekortschiet.
- Bij zo'n mix werden de keuzes van AI stilzwijgend weggegooid en kwam het menu van de regels alleen. De AI-keuzes blijven nu staan.
- De kaart "Online site voor andere gezinnen" op het tabblad Status verschijnt alleen nog als die site is ingesteld.

## 0.6.0
- Nieuw: de app kan de receptencatalogus publiceren naar een online Weekmenu-site op je eigen Cloudflare-account, waar andere gezinnen hun eigen weekmenu en boodschappenlijst maken. Instellen met `online_url`, `online_client_id` en `online_client_secret` in de configuratie; publiceren gebeurt vanzelf na het ophalen van recepten en alleen als er iets veranderd is.
- Tabblad Status toont wanneer de catalogus laatst gepubliceerd is, met een knop "Nu publiceren".
- Alleen de catalogus wordt doorgestuurd; menu's, instellingen en boodschappen van dit gezin blijven op de Pi.

## 0.5.2
- Collect&Go blokkeerde de app na een honderdtal zoekopdrachten kort na elkaar (HTTP 405). De app zoekt en vult de winkelmand nu veel trager en onregelmatiger, bewaart zoekresultaten enkele dagen, en zoekt alleen nog in het assortiment van je eigen winkel.
- Bij een blokkade stopt de app netjes: wat gevonden is blijft bewaard, de app blijft 30 minuten weg (bij herhaling langer) en toont "Collect&Go pauzeert" in plaats van "Laatste taak mislukt".
- Betere productkeuze: AI bepaalt eerst de zoekterm, krijgt meer kandidaten te zien, kiest in kleinere groepen en mag erover nadenken. Vers boven blik of beleg, en geen product dat het ingrediënt alleen maar bevat.
- Vindt de eerste zoekterm niets bruikbaars, dan wordt een tweede geprobeerd.
- Nieuwe knop "Alles opnieuw zoeken". De keuzes die de vorige versie zelf maakte worden bij deze update eenmalig gewist; je eigen keuzes blijven.

## 0.5.1
- AI: het model dacht eerst na en gebruikte daarmee de hele antwoordruimte op, zodat er geen antwoord meer kwam ("geen JSON in het AI-antwoord", "AI-antwoord is geen lijst"). Nadenken staat nu uit voor deze taken; een model dat dat niet toelaat krijgt extra ruimte.
- Een afgekapt AI-antwoord wordt als zodanig gemeld in het logboek.

## 0.5.0
- Boodschappen: koppel de lijst aan Colruyt-producten (uit het assortiment van je winkel) met een voorstel voor product en aantal verpakkingen.
- Je kunt elk product en aantal aanpassen of een lijn overslaan; keuzes worden onthouden voor volgende weken.
- "Zet in winkelmand" plaatst de gekoppelde producten in je Collect&Go-winkelmand. Bestellen en betalen blijft bij jou.
- Instellingen: voorkeur (goedkoopste, Boni of bio) en kiezen met AI.

## 0.4.5
- Collect&Go: een lege winkelmand wordt herkend. De winkel antwoordt dan met een fout (HTTP 500) in plaats van een lege lijst.

## 0.4.4
- Collect&Go: een lijn uit de winkelmand verwijderen werkt nu met de aanroep die de winkel verwacht, met "aantal 0" als tweede weg.
- Winkelmand toont productnamen in plaats van artikelnummers; beschikbaarheid en prijs worden correct gelezen.

## 0.4.3
- Collect&Go: zoekt eerst in het assortiment van je eigen winkel.
- Collect&Go-test: probeert een ander testproduct wanneer Collect&Go er een weigert, en toont de reden die Collect&Go zelf geeft.

## 0.4.2
- De app heet in de zijbalk nu "Weekmenu beheer" (eigen icoon), zodat ze niet verward wordt met een dashboard "Weekmenu" voor het gezin.
- Handleiding: dashboard met de gezinsweergave op volledige hoogte.

## 0.4.1
- Collect&Go-test: het testproduct wordt nu teruggevonden en weer verwijderd, ook als het al in de winkelmand stond (dan wordt het aantal teruggezet).
- Technische details van de test zijn te kopiëren.

## 0.4.0
- Nieuwe weergave voor het gezin: het gerecht van vandaag groot in beeld, met de volgende dagen eronder. Alleen lezen, bedoeld voor een dashboard of tablet.
- Bereikbaar via de knop "Weergave voor het gezin" en rechtstreeks op poort 8100 (voor een webpagina-kaart in Home Assistant).
- Bij gerechten op het menu wordt de korte beschrijving van het recept opgehaald.

## 0.3.0
- Nieuw tabblad Colruyt: verbind de app met je Collect&Go-account (sessie plakken, geen wachtwoord), met status en tests voor lezen, zoeken en toevoegen/verwijderen.
- Dagelijkse controle van de sessie; `sensor.weekmenu_status` toont of de koppeling verbonden of verlopen is.
- Nog geen automatisch vullen van de winkelmand: dat volgt zodra de tests op jouw toestel slagen.

## 0.2.1
- Menu: onder elk gerecht staan de ingrediënten, omgerekend naar jouw aantal personen (knop om ze te verbergen).

## 0.2.0
- Nieuw tabblad Boodschappen: lijst per weekmenu, omgerekend naar het aantal personen, zelfde producten samengevoegd, per rayon gegroepeerd en afvinkbaar.
- Instellingen: aantal personen, producten die je in huis hebt, vaste producten voor elke week.
- Optioneel: lijst opschonen met AI bij het goedkeuren van een menu (één oproep); de hoeveelheden telt de app zelf op.
- Sensor `sensor.weekmenu_boodschappen`.

## 0.1.1
- Seizoensfilter: geen zomergerechten (barbecue…) in de winter en omgekeerd.
- Filter "alleen alledaagse ingrediënten": geen wild, orgaanvlees, kreeft, oesters, truffel…
- Beide woordenlijsten zijn aanpasbaar bij Instellingen.
- AI-keuze krijgt een ruimere shortlist en mijdt gerechten buiten het seizoen en feestgerechten.

## 0.1.0
- First version: catalogue crawl, rule-based typing, weekly menu proposal, settings page, Home Assistant sensors.
