# Accessibility

## What this document is

This is a statement of what the page has been **measured** to do, what it
deliberately does not do, and what has never been checked at all. Every claim
below names the test that proves it, by file and test id, so any sentence here
can be re-run rather than believed.

**Posture.** This app **targets WCAG 2.2 Level AA** and documents its
exceptions. It does **not** claim conformance. A conformance claim asserts that
every success criterion is met on every page in every state, and nobody here has
grounds to assert that: the checks below are automated, they run in one browser
engine at two widths, and no screen reader and no disabled rider has ever been
put in front of this page. The list of exceptions in
[What is not covered](#what-is-not-covered) is part of the statement, not a
footnote to it.

## How the claims are checked

A page-wide axe-core scan runs in CI on every change
(`tests/e2e/a11y.spec.js`, test `A1w`). Its scope is the whole **document**, at
**1280x720** and **375x667**, across six states: the map alone, the station panel
listing results, the panel showing one station's arrivals, a vehicle popup open,
the alert banner active, and the full-screen mobile overlay. Zero violations is
required in all eleven instantiations.

Three things stop that gate from being decoration:

- **It is proven to have teeth.** `A1l` injects an unnamed button into the
  station panel and into the legend and requires axe to report `button-name` in
  both. The legend half exists because the legend used to be outside the scan's
  scope, and a gate that has stopped reaching a surface reports zero violations
  exactly like a clean page does.
- **It counts what it examined.** `assertScanned` requires a floor of rules and
  nodes and requires named targets to appear in the pass list, so a scan that
  silently stopped reaching the popup or the banner fails rather than passes.
- **Each of this phase's fixes was mutation-tested.** Reverting a fix must
  redden the gate. This is how the page-wide widening was validated: reverting the `<main>`/`<h1>`
  landmark fix fails every state, removing the popup pan fails the 375 popup
  state, neutering the inert sweep fails three mobile states.

## What the page does, and what proves it

### Keyboard

- A skip link is the **first** thing focus reaches, at both widths, and pressing
  it opens the station panel it skips to.
  `a11y.spec.js A1y`, `mobile.spec.js A6g` (375). At desktop the panel is
  already docked open, and `mobile.spec.js A6h` asserts the native fragment
  behaviour the link keeps there.
- **No keyboard trap was found in any state we walk.** A real Tab walk from the
  top of the document runs to the end and hands focus back to the browser, at
  both widths and with the full-screen mobile overlay open. `a11y.spec.js A1y`.
  Three states are walked, not every state.
  The overlay uses the platform's `inert` rather than a focus trap precisely
  because `inert` does not wrap: `mobile.spec.js A6n` measures that Tab leaves
  the panel rather than cycling inside it.
- Every keyboard stop **announces itself**: it has an accessible name from an
  explicit source, or from its own content where the role takes a name from
  content. `a11y.spec.js A1y`.
- Every keyboard stop has a **non-zero box while focused**, which rules out
  zero-size stops. `a11y.spec.js A1y`. It does not rule out a stop that is
  clipped, transparent or scrolled out of sight, and nothing here checks WCAG
  2.2's 2.4.11 Focus Not Obscured on a page with three overlays.
- **Tab order follows the document.** No element on the page carries a positive
  `tabindex`. `a11y.spec.js A1y`.
- **The controls this app owns are still reachable.** The same walk checks that
  every control it owns that is on screen and not inert actually appears in the
  walk, so a control that quietly leaves the tab order fails rather than passing
  by absence. Inert controls are excluded because unreachable is what `inert`
  means: with the 375 overlay up, twelve owned controls sit painted behind it and
  every one of them is deliberately out of the tab order. Each state also states
  which controls it offers, so a control dropping out of the requirement is a
  failure rather than a silent narrowing. `a11y.spec.js A1y`. The list of owned
  controls is explicit, not derived: "everything focusable" would include
  Leaflet's own controls and the tile attribution, which this app does not own.
- Six sampled controls draw a focus ring of at least 2px at 3:1 or better
  against their own surface, and one of them is checked for the other half: a
  **mouse click does not** draw one. `mobile.spec.js A6f`, at 375 only.
  Two controls fall back to the browser's own 1px outline and are not covered by
  that rule: the skip link and the map container. Measured, both report
  `outline-style: auto, width 1`.
- **Escape closes the topmost transient only**, and which one that is depends on
  where the rider is standing: the popup first from inside a popup, the panel
  first from inside the panel. One press never closes two surfaces. The whole
  ladder is one document-level listener, which `frontend/keyboard.test.js` pins
  at the source. `escape.spec.js A9a` through `A9n`.
- Closing a popup the rider was standing in lands them on the map container,
  **quietly**, whether they closed it with Escape or with the popup's own close
  button, and whether or not they asked for reduced motion. `escape.spec.js A9i`,
  `A9j`, `A9n`. Closing one they were not standing in does not move them at all.
  `escape.spec.js A9l`.
- The banner is deliberately **not** Escape-dismissable, because it is not
  transient: it carries service alerts and has its own dismiss button.

### Focus, on a page that rewrites itself every fifteen seconds

- A popup refreshing under the rider **returns focus** to the control they were
  on. `crosslink.spec.js A3e`, `A3g`.
- A banner rebuilt because the MTA reworded an incident returns focus to the
  dismiss button, and does **not** grab focus from a rider who was elsewhere.
  `layout.spec.js A4d`, `A4e`.
- When the thing being held **genuinely disappears**, focus moves to the map
  container and the page says so once, politely: "The 1 train you were following
  left the feed. Focus moved to the map.", or "Alerts cleared. Focus moved to the
  map." `vanish.spec.js A8a` through `A8h`. A railroad train the map stopped drawing
  because its own position is more than ten minutes old is still in the feed, so its
  sentence says instead what the status line counts it as, not shown and last seen over
  ten minutes ago: "The LIRR Babylon Branch you were following is no longer shown, last
  seen over 10m ago. Focus moved to the map." `announce.spec.js A2j`.
- Nothing is announced and nothing is moved when the rider was **not** inside the
  thing that vanished. `vanish.spec.js A8b`, `A8g`.
- Closing the mobile overlay un-inerts the background **before** restoring focus,
  because restoring focus into an inert subtree silently does nothing.
  `mobile.spec.js A6o`.
- Closing the panel never strands focus on the body, by any closing path.
  `stations.spec.js A1b`.
- **When a system's new publication replaces the stations the page holds**, the page
  follows it and says nothing of it, though an alert that comes or clears with it is announced
  ("Announcements", below) (Release 2, Step 3 for NJ Transit, Step 4c for the subway, the
  railroads, PATH and the ferry). An open station popup moves to the same
  station's new entry, its last board on screen, and focus stays where it was; the panel's
  open station does the same. A result row the rider is on is rebuilt with the rest, and
  focus moves to that station's new row, or to the search box where the station is gone. A
  board whose station is gone closes as the rider's own close does, focus on the map, and
  nothing is announced: this is the rider's close path, not the vanishing door above, which
  speaks. The same station is matched by its name and system, never by its id alone, since
  a renumbering hands ids to other stations, and one the publication gives no name is the
  same as none. `reload.spec.js R2a`, `R2b`, `R2c`, `R2d`, `R2e`, `R2f`, measured on NJ
  Transit's, and `R3l`, on every system's; one function replaces them all. Nor is a route the
  new publication only renumbers announced, under the same departures; one it renames is,
  once (`R3m`, the five systems whose routes have names).

### The station panel, which is the text equivalent of the map

- Each loader registers its stations as it draws them, and the panel searches
  that registry. A subway station's arrivals read as sentences
  (`stations.spec.js A1a`), the empty, no-match and capped cases say so in words
  (`A1e`), a ferry dock states its accessibility (`A1g`) and AirTrain labels its
  numbers as scheduled (`A1h`). No test enumerates all six systems or checks that
  the registry matches everything the map drew.
- Arrivals that are stale, still warming, failed, or scheduled rather than live
  say so **in words**. `stations.spec.js A1f`, `A1h`, `A1n`, `A1o`, `A1q`.
- A ferry dock's wheelchair accessibility is stated in words, not left as a
  glyph. `stations.spec.js A1g`.
- Selecting a station pans the map and opens that station's popup, so a
  screen-reader rider and a sighted rider are looking at the same place, and it
  never steals focus. `stations.spec.js A1c`.

### Announcements

- The page has **three** live regions: `#page-announce` for status and agency-wide alerts,
  `#stations-announce` for the open station's arrivals and its alerts, and `#stations-status`, which restates the
  result count as a rider types in the search box. `announce.spec.js A2i` pins
  the first one's attributes and that it is a different element from the second.
  That `announcePage` is its only writer is a convention in the source, not
  something a test enforces, and `#stations-status`'s chattiness is unmeasured,
  except across a replaced station table (below).
- A station table replaced by a new publication says **nothing** of itself in any
  region: every write to `#page-announce`, `#stations-announce` and
  `#stations-status` is counted across the swap, and `#stations-status` is written
  only where the count for the rider's query differs under the new table.
  `reload.spec.js R2a`, `R2b`, `R2c`, `R2e`. An alert that stands across the swap is
  not announced either way, though it can leave the station while its table, the
  alerts and the open board disagree, and return when they agree. An alert that is
  new to the feed and arrives with the swap is announced **once**, and one that has
  left the feed with it is announced as cleared **once** (unless the swap brings a new
  one as well: then the new one alone is announced, as with no swap), whichever of the
  three lands first; and not before the board the swap asked for has answered or failed,
  so that the board's own announcement does not replace it. Where the panel was
  closed, it is announced when the panel is opened. That holds for every system whose
  alerts join a stamped table, by one function: `reload.spec.js R5a` (subway and NJ
  Transit, every order), `R5b` (LIRR, Metro-North and the ferry, for a new alert that
  comes before the table), `R5n` (all five, at a station picked meanwhile); on the
  subway and NJ Transit `R5d`, `R5g`, `R5h`, `R5l`, `R5m`; and on NJ Transit `R2h`,
  `R2x`. PATH publishes no alerts feed. At a station picked
  before the page's first answer about alerts has come, the alerts that answer brings
  are announced once, as new ones are: `reload.spec.js R5o`, on all five systems.
  Those already on the page when a station is picked are not announced: they stand in
  its text, above its board (`R5o`). With no table replaced, an alert that a
  board's own departures bring to the station, or take from it, is announced as it
  always was: `R5c`, `R5k`. **Four cases are not announced as
  they should be:** an alert the feed already carried that is edited to name the
  station in the same minute as a swap is shown and not announced (`R5j`, pinned as
  built); an alert announced by itself just before a refresh of the board lands is
  replaced by the board's announcement (`R5i`, the same); while the board a swap asked
  for keeps failing, a standing alert that comes to name the station is shown and not
  announced; and one that comes with a swap to a station whose board has never loaded
  is announced only when that board answers or the panel is opened again.
- A feed going stale announces **once** and then stays quiet.
  `announce.spec.js A2f`.
- Two refreshes of unchanged data announce **nothing**, and a countdown tick
  never speaks the board (an alert that comes or clears can be spoken on one, above). `announce.spec.js A2g`, `stations.spec.js A1r`, `A1p`.
- A new agency-wide alert announces once, as a summary. `announce.spec.js A2h`.
- A poll that has two things to say says them in **one** write. Everything said to the
  page region while a poll is rendering, by the poll itself or by anything else (the
  animation tick noticing a feed recover, say), is held and spoken once when that poll
  ends, in the order it was said. So when a train the rider was following is taken off
  the map on the same poll that a feed's status changes, the two sentences reach the
  region together ("The LIRR Babylon Branch you were following is no longer shown, last
  seen over 10m ago. Focus moved to the map. Live data current again for
  Metro-North."), rather than one after the other, where the second would replace the
  first before a screen reader read it. `announce.spec.js A2j` counts the records in
  every MutationObserver batch, and `A2l` lets the animation tick run in the middle of
  the poll. The cost: anything said while a poll is rendering waits for it to end, at
  most fifteen seconds; a rescue's focus move is not delayed. The number of trains the
  map is not drawing, which the status line states, is never announced, whether it
  appears or changes: `announce.spec.js A2k`. The alert banner's write can still follow
  the poll's in the same stretch (N6, open).
- A station board's age travels with the countdowns it qualifies: a row whose
  prediction is old says "as of 10m ago" in its spoken sentence as well as on
  screen, and that qualifier appearing announces **once**, whether a refresh
  brings it, time passing does, or time passing while every background refresh
  fails, while the tick that first draws it stays silent and its age counting
  up never speaks. `stations.spec.js A1o`, `A1v3`, `A1v4`, `A1v5`.

### Colour, size and layout

- At the chip, badge and heading call sites, the route colours this fixture
  renders meet AA as painted, computed in-page with the same sRGB and
  relative-luminance formulas the app uses. `layout.spec.js A4g` samples four
  selectors in one state at one viewport. The palette itself is covered by the
  node tests. The marker and legend glyph call sites are covered separately, by
  `a11y.spec.js A1z`, because axe cannot decide a one-character glyph; that spec
  measures each glyph against the topmost shape drawn under it. Two of the Key
  panel's glyphs are the commuter rail tag, which is the only glyph on the page
  that carries more than one character of type, so its SIZE is measured too:
  `a11y.spec.js A1x2` reads the glyph's own transform and fails unless that type
  is drawn at the size the map draws it.
- **Every marker family is findable in both themes, and no agency's colour was
  moved to make it so.** A fill stays the colour its agency publishes. What
  carries a mark against the theme's own paper is a paint named per family, and
  measured on the drawn page each one meets the 3:1 a mark owes, in the light
  theme and in the dark: the subway train's route square in light and its white
  letter in dark; the subway and PATH station dots' fill; the regional rail and
  AirTrain station squares' stroke; the rail tag's ink blocks; the bus mark's
  own fill, taken from the muted wheel rather than the raw one; the ferry dock's
  fill; the ferry boat's ink edge, which this stage added so that every family
  clears; and PATH's diamond, which is the feed's own published red. `theme.spec.js D5d` measures them against the
  theme's `--paper`, every mark of every family rather than one per family, and
  `pins.spec.js P4c` is the witness: it pins each number paint by paint, so a
  repaint that lowers one is a changed pin rather than a quiet pass.
- **There is no longer a paint that is reported rather than promised, and the
  one that was is worth keeping on the record.** Until this stage the ferry
  boat's hull was the single paint on this map under the floor: 1.31 in the
  light theme, because a boat is filled with the colour NYC Ferry publishes for
  its route, South Brooklyn's `#ffd100` is that colour, and the hull's only
  other paint was the paper casing every mark carries, which cannot raise a
  fill's ratio against paper. That was stated here as a measurement rather than
  as a promise, and `theme.spec.js D5d` held it by asserting the value was
  **below** 3, with the note that the day a stage gave the hull an ink edge the
  assertion would fail and this paragraph could be strengthened. That is what
  happened: the hull now carries an ink edge inside its casing, the paint that
  finds a boat is one this app chose, and it measures **14.86 in both themes**.
  The published fill is untouched, which is the other half of the ruling; `D5d`
  asserts that too, by reading the hull's fill and requiring the feed's yellow
  to still be there. The exemption is gone because the measurement moved, not
  because the sentence was edited.
- Vehicle markers and the named controls meet the WCAG 2.2 **24px target
  floor**, sampled at 1280, 375 and 320. `layout.spec.js A4b`. Two things do
  not, and `A4b` asserts the exception rather than hiding it: Leaflet's
  attribution link (below the floor, claimed under 2.5.8's
  inline-text exception, which `A4b` asserts explicitly rather than hiding) and the canvas-drawn station dots, which have no DOM node for any
  test to measure and rely on the panel's 24px rows as the equivalent control.
- The document **never scrolls sideways**, at 1280 docked and at 375.
  `layout.spec.js A4h`.
- The legend panel stays inside the viewport at both widths, so the status line
  inside it cannot fall off the bottom where nothing scrolls.
  `layout.spec.js A4f`.
- The alert banner never covers the zoom controls, at 1280 or 320.
  `layout.spec.js A4a`.
- A popup never exceeds the phone's viewport (`mobile.spec.js A6e`) and does not
  open underneath the legend: if it would, the map moves it clear, choosing
  whichever direction actually has room at that width (`a11y.spec.js A1w` at
  both widths). The alert banner is treated as an obstacle by the same geometry
  and the node tests in `frontend/helpers.test.js` cover it, but no scanned
  state has a popup and a banner open together, so the banner half is proved by
  the geometry rather than in the browser.
- Once the rider moves the map themselves, that correction stands down: the app
  does not tidy a position the rider chose. `layout.spec.js A4j`. Its control is
  `layout.spec.js A4k`: the same growth with no rider drag *does* move the popup
  clear, so the pair pins a decision rather than a correction that never runs.
  "The rider moved it" means a real drag or zoom, not a changed centre.
  Leaflet's own nudge of an overflowing popup is the app's adjustment rather than
  the rider's hand, and `layout.spec.js A4l` pins that it is not mistaken for one.

### Motion

The map follows one rule: **animate the journey, never the adjustment.**

- A **journey** is navigation the rider chose, and it keeps its preference gate.
  Selecting a station in the panel pans the map to it, animated unless
  `prefers-reduced-motion: reduce` is set, because the motion carries continuity:
  it shows that this new place is that old place, moved. `motion.spec.js A5g`
  (with the preference), `A5h` (without it).
- An **adjustment** is the app correcting its own fit, and it is instant for
  everyone, preference or none. Leaflet nudging an opening popup back inside the
  viewport is one; so is moving a popup out from under the legend. Nobody asked
  for it and it carries no continuity. `motion.spec.js A5e`, `A5f`.
- With the preference set, vehicles also step to each new position instead of
  sliding, and the marker and panel transitions are off.
  `motion.spec.js A5a` through `A5d`.
- The preference also turns off Leaflet's popup fade, which means a closing popup
  leaves the document immediately rather than lingering for 200ms. The focus
  contract holds anyway: closing a popup you are standing in still lands you on
  the map, not at the top of the document. `escape.spec.js A9n` is the
  reduced-motion half of the pair `A9j` covers for everyone else.
- Nothing is hidden and no data is withheld: the preference changes only how a
  position updates, never what is shown.

## What axe cannot decide, and how each is decided instead

axe reports a third category besides pass and fail: **incomplete**, meaning it
needs a human. A green "zero violations" says nothing about those, so the gate
asserts them too. The list is closed: an incomplete finding outside these eleven
shapes fails the build. Each entry names the test that answers the question axe
declined, and `a11y.spec.js A1z` **asserts that pairing**, so an exception cannot
quietly become a suppression with a sentence attached.

| What axe could not decide | Why | How it is decided |
| --- | --- | --- |
| Contrast of a single-character glyph inside an SVG icon (route letters on markers, the legend swatches) | axe cannot tell a route letter from a decorative mark when the visible text is one character | `a11y.spec.js A1z` measures every rendered SVG glyph against the fill of the topmost shape drawn under it, which is what a rider actually sees the character against; a glyph whose backing cannot be resolved to a colour is a failure, not a skip |
| Contrast of a single-character arrival badge | the same tool limit in HTML: a badge reading "2" is one character | `layout.spec.js A4g` computes the contrast of every rendered `.arr-badge` in-page with the same sRGB and relative-luminance formulas as the app |
| Contrast of a single-character glyph on a Leaflet control (the zoom minus, the popup close) | as above, and these are third-party markup | `a11y.spec.js A1z` measures both against their own control backgrounds |
| Contrast of a Key panel row clipped by the panel's own scroll boundary | the Key panel scrolls at phone widths, where its rows are one column and do not fit, and axe cannot determine the background of an element that is partially clipped | `a11y.spec.js A1x` measures every Key panel row's computed ink against the header's computed background at 1280, 375 and 320, in both themes, and fails if the header's surface is anything but opaque |
| Contrast of the Key panel's two rail tag glyphs, each overlapped by the block its own type is printed on | the Key panel draws the commuter rail tag in both body states, and a tag prints its agency letter and its branch code ON the coloured blocks that identify them, so a sibling shape inside the same SVG covers each glyph's box. axe reports that as overlapped and declines three of the four glyphs. This is a different tool limit from the clipped row above it, so it is a separate entry rather than a wider pattern on that one, and it is scoped to those two glyphs by class | `a11y.spec.js A1z` measures all four against the fill of the topmost shape drawn under each, the same rule it applies to every other SVG glyph on the page, and requires AA: measured, they read 14.86, 4.69, 14.86 and 14.86, where the 4.69 is a branch code on its railroad's published green and is the pair `A1z4` asserts on the drawn page. And because this glyph's whole design is a SIZE, `a11y.spec.js A1x2` measures the size that type is drawn at, which nothing else on the page does |
| Contrast of Leaflet's attribution, which sits directly on map tiles | the background is live imagery, so there is no single colour to compute against | `a11y.spec.js A1z` composites the attribution's translucent background over **both** extremes a tile can be, black and white, and requires AA against the worse of the two, which bounds every possible tile |
| Contrast of a station name label, which sits directly on map tiles | a station's name is a permanent Leaflet tooltip with no background of its own: it is ink over live imagery with a halo of stacked text-shadows, so there is no single colour to compute against | `a11y.spec.js A1z3` composites the halo over **both** extremes a tile can be, black and white, measures the label's own ink against the worse of the two and requires AA, in both themes; it also asserts that every tooltip on the page is a station label, which is what keeps the exception from widening. What it does not claim: a text-shadow is a spread rather than a fill, so this is the answer at a character's edge, where legibility is decided, and optimistic in the counters of an "o" |
| Contrast of a commuter rail tag's type, overlapped by a neighbouring tag | a rail train's mark is a two-part tag 35 to 45px wide where the square it replaced was 16, so at regional zoom the tags overlap each other and axe reaches a neighbouring marker before it reaches the block the 8px type is printed on. Measured on the stock fixture with MR3's tags on the map: 37 findings at 1280 and 17 at 375, every one of them "background color could not be determined because it is overlapped by another element". The tag's SVG is `aria-hidden` (its whole name is on the marker as `role="img"` plus `aria-label`, so the two glyphs are a picture of information a screen reader already has better), and that is not what excuses this: axe's contrast rule scans them anyway, correctly, because a sighted rider still sees them | `a11y.spec.js A1z4` reads each tag's printed ink and the fill of the block it is printed on straight off the drawn page, in both themes, and requires AA; it also asserts that every `svg.rail-tag` on the page belongs to a rail tag marker, which is what keeps the exception from widening. `frontend/railtag.test.js` measures the same pair in node over all 31 `(route_color, route_text_color)` pairs the three feeds publish, which is what found that eight of them do not clear 4.5 as published. What it does not claim: a tag a NEIGHBOURING tag covers is a density question rather than a contrast one, answered by the zoom presets and the feed toggles and recorded as a finding in `docs/reviews/map-redesign-rounds.md` |
| Whether the skip link's target becomes visible on activation | the panel is hidden at scan time and no static rule can activate a link | `mobile.spec.js A6g` presses it at 375 and asserts focus lands inside the panel that was hidden a moment earlier; `A6h` asserts the desktop behaviour it must not break |
| Whether a Key route bullet's visible text is part of its accessible name, when that text is one letter | axe-core 4.14 runs `label-content-name-mismatch` by default and declines any control whose visible text is one non-digit character, so a letter bullet ("A") is undecided where a digit bullet ("1") is decided and passes | `subway.spec.js D2a` asserts every bullet's accessible name is exactly "Focus route" followed by its visible text, so the visible label is the last word of the name and SC 2.5.3 is met |
| Whether the visible text of Leaflet's zoom in, zoom out and popup close is part of their accessible names | the same rule declines each control's visible content, a single glyph (`+`, `−`, `×`) inside `aria-hidden="true"` | `a11y.spec.js A1z5` pins each control's computed accessible name ("Zoom in", "Zoom out", "Close popup"), its button role, and that its only visible content is that one glyph inside `aria-hidden="true"`: a symbolic use, which SC 2.5.3 does not count as a visible label |

**Label in Name (SC 2.5.3).** axe-core 4.14 runs `label-content-name-mismatch` by
default, and the last two rows above are its undecidables on this page, each answered by a
spec rather than excluded from the scan. A Key route bullet's visible id names a train in
the rider's language, so 2.5.3 applies to it, and it is met: the id is always the last word
of the bullet's name, "Focus route A" for "A" (`subway.spec.js D2a`). Leaflet's zoom in,
zoom out and popup close each show one glyph inside `aria-hidden="true"` that stands for an
action rather than saying it, which W3C's Understanding document for 2.5.3 does not count as
a visible label: "text should not be considered a visible label if it is used in a symbolic
manner, rather than directly “expressing something in human language” as per the
definition of text in WCAG" (section "Symbolic text characters"). That document's exception
for mathematical expressions covers formulae such as "A>B", not a lone glyph used as an icon.
Each control is named for the function it serves, and `a11y.spec.js A1z5` pins the name, the
role and the single glyph, so a change to Leaflet's markup fails there rather than passing
under this exception.

This inventory may only shrink by **conversion**: an entry leaves it by becoming
decidable and passing, never by being deleted and never by loosening a pattern
until it stops matching.

## What is not covered

These are the honest gaps. They are not ranked by how easy they would be to fix.

**No assistive technology has been used on this page.** Every claim above comes
from automated checks driving headless Chromium. NVDA, JAWS, VoiceOver, Narrator,
Dragon, switch access and screen magnifiers have not been run against it, and no
disabled rider has tested it. Automated checks catch a minority of accessibility
defects; the ones they catch are the ones stated above, and nothing more should
be read into a green build.

**One browser engine.** The gate runs in Chromium only. Firefox and WebKit are
untested, including their differing `inert` and focus behaviours.

**Two widths for the scan, four for layout.** The axe gate runs at 1280 and 375.
Layout and target size are additionally sampled at 320, and the 700px and 1100px
breakpoints are exercised in both directions (`mobile.spec.js A6b`, `A6p`). Widths
between and beyond those are unverified.

**Six states.** The gate scans the six states listed above. Error states, stale
and partial-outage states, and the many combinations of open panel plus open
popup plus active banner are not axe-scanned, though several are covered by
behavioural specs.

**Vehicle markers are deliberately outside the tab order.** There can be several
hundred of them, and tabbing through every bus in Brooklyn to reach a control is
not a keyboard path anyone wants. This is a considered exception with a stated
equivalent: the station panel is the keyboard path to the same arrival data, one
Tab away via the skip link. Markers do carry accessible names, so a screen reader
on a touch device announces "1 train, next stop Times Sq-42 St, Northbound,
scheduled position, no GPS" rather than an unlabeled button (`markers.spec.js A2a`
through `A2d`, `frontend/markers.test.js`). A vehicle's name ends with the words its
popup uses for how its position was obtained and, once its own observation is more than
90 seconds old, how old that observation is ("live GPS, as of 5m ago", "estimated from
a prediction", "scheduled position, no GPS"); a fresh bus or ferry fix, whose popup says
nothing about it, adds nothing to its name either. The name is re-derived whenever the
marker's dimming is, on every poll (one whose fetch failed included) and on the
animation tick that finds an observation crossing 90 seconds, so a rider who cannot see
a marker fade because its own observation aged hears why (`frontend/positions.test.js`,
`smoke.spec.js C2j`, `C2l`, `C2m`). What a name does not carry is its system's age: a
marker dimmed because its whole feed is stale, and every Metro-North position, which is
undated, leave that age to the status line and the page region. A marker is not a live
region, so none of this is announced.
The map container itself stays focusable so Leaflet's arrow-key panning still works
(`markers.spec.js A2e`). Where a vehicle
sits on top of a station, its popup carries an "Also here" link to that station's
arrivals so the station stays reachable (`crosslink.spec.js A3a`, `A3b`).

**Buses are drawn from City zoom.** Below zoom 13, the City preset's zoom, the map draws
no bus marker, because at Rail and Region the bus layer was hundreds of arrows too small
to read. The map opens at the City preset, with its button pressed, so a rider lands on a
view that draws every bus (`buszoom.spec.js D7i`). A bus the map is not drawing is also hidden from assistive technology and takes
no pointer, so a screen reader is never offered a bus the screen is not showing, and the
same zoomend that draws the buses again brings them back into the tree
(`buszoom.spec.js D7b`, `D7c`). The Buses button still counts every bus at every zoom,
and its tooltip and the Key's bus row both say "shown from City zoom" so the count and
the map do not disagree in silence (`buszoom.spec.js D7e`). The page is scanned with the
buses on both sides of that line, at three widths and in both themes (`a11y.spec.js A1w`).

**The map is still a picture.** The tiles are third-party imagery with no text
alternative. Geographic relationships, route shapes and vehicle positions are not
available in text; what is available in text is arrivals, by station.

**Buses are not in the station panel**, because their stops are not stations in
the data this app has. A keyboard-only rider cannot reach bus arrivals.

**Auto-updating content cannot be paused, and WCAG 2.2's 2.2.2 Pause, Stop,
Hide is not met.** The map repolls every fifteen seconds and the panel's
countdowns retick every second, with no control to pause, stop or slow either.
Reduced motion does **not** satisfy this criterion and it is worth being exact
about why: 2.2.2 protects every rider from content that moves and updates on its
own, whether or not they have expressed a motion preference, and the preference
here changes only *how* a position updates, never *whether* it does. The layer
checkboxes hide vehicles but not the countdowns or the status line. A
pause-control follow-up is filed as issue #88.

**Panning the map is drag-only, and WCAG 2.2's 2.5.7 Dragging Movements is not
met.** Moving the map to an arbitrary area requires a drag. Arrow-key panning
does work (measured: one ArrowRight moves the centre from -74.00597 to
-73.97850, pinned by `markers.spec.js A2e`) and it satisfies keyboard access,
but 2.5.7 is specifically about **pointer** input: it exists for riders who can
operate a pointer but cannot drag, and a keyboard path is not an alternative for
them. There is a partial single-pointer path, since selecting a station in the
panel pans the map to it (`stations.spec.js A1c`), but that reaches stations
rather than arbitrary areas, so the criterion is not met.

**Text resize and zoom are unverified.** No test asserts behaviour at 200% text
size or 400% page zoom. Horizontal scrolling is pinned at 1280 and 375 at default
zoom only (`layout.spec.js A4h`).

**Leaflet reads its zoom and pan animation settings once at load.** If the
reduced-motion preference changes while the page is open, everything else responds
immediately but those two take effect on the next load.

**Criteria no automated check can reach** have had no formal audit: meaningful
sequence, headings and labels quality, error identification and suggestion,
language of parts, and consistent help among them.

## Reporting a problem

Open an issue at
<https://github.com/rosenfieldben/nyc-transit-live/issues>. Of the gaps above,
the pause control is filed as
[#88](https://github.com/rosenfieldben/nyc-transit-live/issues/88). A description of what
you were trying to do, what happened instead, and which assistive technology and
browser you were using is enough; a reproduction is welcome but not required.

Barriers found by riders take priority over anything on the automated list, since
by definition they are the ones the automation missed.

## Provenance

Written from the accessibility gate's own final exception list at the close of
the A4 phase. Re-verify the whole statement with:

```bash
npx playwright test --config tests/e2e/playwright.config.js
node --test "frontend/*.test.js" "tests/*.test.js"
```
