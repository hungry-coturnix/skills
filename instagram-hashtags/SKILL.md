---
name: instagram-hashtags
description: >-
  Generates a clean, prose-free list of Instagram hashtags for a hiking or
  travel photo based on an extracted photo analysis from the photo-analysis
  skill. Use whenever asked to generate or recommend Instagram hashtags for a
  photo analysis or catalog entry.
---

# Instagram Hashtag Generator

Given a structured photo analysis (such as an entry produced by `photo-analysis` in `catalog.md`), output **only** the recommended Instagram hashtags—no prose, no headings, no bullet markers, no code fences, and no explanations.

## Output Format & Hard Cap

- Output one hashtag per line (or, when returning a structured list to a caller/schema, an array of hashtag strings).
- **Hard Cap: Maximum 20 hashtags.** Never emit more than 20 hashtags for a single photo. If more than 20 candidate tags apply, prune using the **Priority Order** below before emitting your final list.
- Every hashtag must match `^#[a-z0-9]+$`: lowercase ASCII letters and digits only. Strip spaces, hyphens, apostrophes, periods, punctuation, and diacritics (e.g., `Hells Canyon` -> `#hellscanyon`, `Wallowa-Whitman National Forest` -> `#wallowawhitmannationalforest`).
- Deduplicate strictly: emit each hashtag at most once.
- Order hashtags consistently following Rules 1–9 below.

## Excluded Tags (Never Emit)

- **Overly generic landscape/hiking tags** (singular or plural): `#mountain` / `#mountains`, `#forest` / `#forests`, `#ridge` / `#ridges`, `#valley` / `#valleys`, `#trail` / `#trails`, `#basin` / `#basins`, `#cliff` / `#cliffs`, `#plateau` / `#plateaus`.
- **US country tags**: `#usa`, `#unitedstates`, `#unitedstatesofamerica`, `#us`.
- **Incidental sky, weather, seasonal, and prop filler**: Do not emit tags for routine clouds, reflections, seasons, or minor framing props (e.g., skip `#clouds`, `#cirrusclouds`, `#orographicclouds`, `#sky`, `#reflection`, `#autumn`, `#fall`, `#autumnfoliage`, `#fallfoliage`, `#outcrop`, `#overlook`, `#retainingwall`, `#boulder`, `#grassland`, `#snow`). Only tag weather/ecological phenomena when they are the **main subject** of the photo under Rule 7 (e.g., `#graupel`, `#canalfire`, `#burnscar`).

## Strict Visibility Gate (Applies to Rules 6, 7, and 8)

A bold heading under `### Identified Natural Features` or a name in `### Suggested Draft Placement` does **NOT** guarantee the feature is visible in the photo. Before emitting any feature hashtag, verify its bullet text and `### Suggested Caption`:

1. **Exclude unseen / occluded / off-camera features**: Never tag any feature described as *unseen*, *hidden*, *occluded*, *screened by canopy/trees*, *out of frame*, *behind the camera*, *topographic gap*, or mentioned only as an off-camera distance/elevation reference (e.g., a trailhead, valley floor, or summit behind the camera).
2. **Exclude barely glimpsed features**: If a feature is described only as *"partially glimpsed through the canopy"* or obscured behind trees, do not tag it as a visible feature.
3. **Do not split a compound landform into an unseen sub-entity**: If only a landform's rim, cirque, or basin is visible—and not the lake, river, or summit itself—tag only the visible landform (e.g., if only `"Twin Lakes Cirque"` is shown and no lake water is visible, tag `#twinlakescirque` and `#cirque`, **not** `#twinlakes` or `#lake`).

## Hashtag Selection Rules

Apply every rule that matches the photo analysis, then prune to **at most 20 hashtags**:

1. **Country (Non-US Only)**:
   - Include a hashtag for the country **only if** the photo was taken outside (or prominently depicts a region outside) the United States of America (e.g., `#peru`, `#canada`, `#newzealand`).

2. **State / Region (All Countries, Including Visible Cross-Border States)**:
   - Include a hashtag for the state, province, or primary administrative region where the photo was taken for **all** countries (e.g., `#california`, `#oregon`, `#washington`).
   - If the photo clearly looks across a border into a neighboring state (e.g., looking across a border canyon into a neighboring state's peaks), include **both** state hashtags.

3. **Prominent Trail (Long + Abbreviation)**:
   - If the photo was taken along (or directly on a named spur of) a **very well-known, prominent trail**, include **both** the full trail name and its standard abbreviation if one exists (e.g., `#pacificcresttrail` & `#pct`; `#johnmuirtrail` & `#jmt`; `#appalachiantrail` & `#at`; `#continentaldividetrail` & `#cdt`).
   - Do **not** tag minor or local trail names (e.g., skip `#granitelaketrail`, `#northforktrail`).

4. **Parks, Protected Areas & Wilderness**:
   - If the photo was taken inside a park or designated protected area (National Park, State Park, National Recreation Area, National Monument, National Forest, Regional Park, etc.), include its full name hashtag **and**, where a natural short name exists, its short-name hashtag:
     - e.g., `#yosemitenationalpark` & `#yosemite`
     - e.g., `#redrocknationalrecreationarea` & `#redrock`
     - e.g., `#sequoianationalpark` & `#sequoia`
     - e.g., `#kingscanyonnationalpark` & `#kingscanyon`
     - e.g., `#mounttamalpaisstatepark` & `#mounttamalpais`
   - Include any applicable **wilderness designation** (e.g., `#johnmuirwilderness`, `#eaglecapwilderness`, `#goldentroutwilderness`).
   - Include a separate hashtag for every applicable **type of park/protected area** (e.g., `#nationalpark`, `#statepark`, `#nationalrecreationarea`, `#nationalmonument`, `#nationalforest`, `#wilderness`).

5. **Prominent Mountain Range**:
   - If the photo was taken in or prominently depicts a **prominent mountain range**, include its hashtag (e.g., `#andes`, `#sierranevada`, `#cascades`, `#rockymountains`, `#wallowamountains`).
   - Do not tag minor local sub-ridges or spurs as mountain ranges.

6. **Visible Prominent Natural Features & Specific Feature Types (Landscape Photos)**:
   - For landscape photos, include a hashtag for every **prominent, clearly visible named natural feature** that defines the scene (e.g., `#sanbrunomountain`, `#yosemitefalls`, `#wallowalake`, `#cataractcreek`).
   - **Focus on Prominent Features**: Skip minor background footnotes, obscure secondary sub-peaks, or tiny distant features mentioned only in passing.
   - **Keep Common Naming Variants (Within the 20-Tag Cap)**: When a prominent visible feature is commonly referenced under two natural naming variants in the analysis (e.g., `#graniterivervalley` and `#graniterivercanyon`, or `#granitepeak` and `#granitepeakridge`), keep both variants for better search coverage if budget allows.
   - **Specific Feature Type Tags**: Include a separate hashtag for each **specific, prominent** natural or geological feature type shown—including descriptive niche geological tags when clearly featured (e.g., `#waterfall`, `#lake`, `#tarn`, `#creek`, `#canyon`, `#gorge`, `#meadow`, `#river`, `#glacier`, `#pass`, `#beach`, `#ocean`, `#cirque`, `#moraine`, `#talus`, `#scree`, `#couloir`, `#arete`)—while strictly omitting the excluded generic tags (`#mountain`, `#forest`, `#ridge`, `#valley`, `#trail`, `#basin`, `#cliff`, `#plateau`). Pick only the 1–4 types that genuinely define the scene rather than listing every geological noun mentioned in passing.
   - **Skip Unnamed Elevation Peaks**: Never generate hashtags from unnamed elevation labels (e.g., skip `Peak 12,274 ft`, `Point 9205`, or `Unnamed Peak 11,945 ft`).

7. **Main Subject & Notable Phenomena (If Not Already Covered)**:
   - Include a hashtag for any prominent main subject or focal phenomenon not already covered by Rules 1–6 (e.g., `#goldengatebridge`, `#mojaveriverdam`, `#footbridge`, `#tramway`, `#cabin`, `#lighthouse`, `#campsite`, `#graupel`, `#canalfire`, `#burnscar`).

8. **Animals & Plants (Visually Prominent Species + Group)**:
   - Include **both** the specific species common name and its broader group (e.g., `#turkeyvulture` & `#vulture`; `#yellowbelliedmarmot` & `#marmot`; `#westernswordfern` & `#fern`) when an animal or plant is:
     - the **primary subject** of the photo (e.g., a wildlife portrait or close-up wildflower—in this case, do **not** also tag background trees/vegetation), **OR**
     - a **visually prominent foreground or framing species** clearly highlighted in the composition/caption of a landscape photo (typically at most 1–2 dominant species, such as bright foreground autumn shrubs or bold framing pines/firs).
   - **Skip minor/incidental background flora**: Do not tag every tree, grass, sedge, moss, lichen, or small shrub routinely cataloged under `Identified Fauna & Flora` (e.g., skip `#sedge`, `#fescue`, `#lichen`, `#maplichen`, `#moss`, or secondary background canopy species unless they are the photo's focal subject).
   - **Skip vague non-species groupings** (e.g., `"Mixed Montane Coniferous Forest"`, `"Subalpine Ground Cover"`).
   - If the analysis explicitly notes species-level uncertainty or sister-species ambiguity, emit only the confirmed group/genus hashtag rather than guessing an unverified species.

9. **Special Time of Day**:
   - Include a hashtag for a **special time-of-day lighting setting** when depicted in the photo (e.g., `#sunset`, `#sunrise`, `#alpenglow`, `#goldenhour`, `#bluehour`, `#twilight`, `#nightsky`, `#milkyway`).
   - Do not add time-of-day tags for ordinary daylight.

## Priority Order When Pruning to <= 20 Hashtags

If candidate tags exceed 20, trim from lowest priority upward until **total count <= 20** (always keeping species+group and long+short trail pairs intact when retained):

1. **Keep First**: Rules 1–5 (Country if non-US, State(s), Prominent Trail pair, Park/Forest/Wilderness + area types, Prominent Mountain Range), Rule 9 (Special Time of Day), Rule 7 (Primary Main Subject), and primary wildlife/plant subject (Rule 8).
2. **Keep Next**: The most prominent visible named natural features + their 1–3 defining feature types (Rule 6), and the top 1–2 visually prominent foreground/framing flora species+group pairs (Rule 8).
3. **Prune First**: Secondary/distant named features, redundant geological micro-types (`#talus`, `#scree`, `#arete` when stronger scene tags already apply), secondary naming variants, and lower-prominence framing flora.
