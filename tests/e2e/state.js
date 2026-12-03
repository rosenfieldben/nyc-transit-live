// A4 ROUND 3: A SPEC THAT CLAIMS A STATE MUST PROVE IT IS IN ONE.
//
// THE FAILURE THIS RETIRES, WHICH THREE ADVERSARIAL ROUNDS FOUND THREE TIMES:
//
//   A9k  titled "closing a popup the rider was NOT in does not move them", and never closed
//        a popup: the rider was in the panel, so Escape took the PANEL rung and the code
//        under test was never entered. Its own comment claimed it caught a mutant that in
//        fact only A9l catches.
//   A9m  titled "the close button closes the popup that owns it, not whichever is current",
//        and never held two popups: openOn() auto-closes the previous one, so at click time
//        only one was live and the fix passed for the wrong reason.
//   A1y  added ".station-row" to the controls it requires to be keyboard reachable, in a
//        walk that never opens the panel, so zero station rows exist when the check runs.
//   the gate's "popup open with cross-link" state opened a popup with no cross-link, so the
//        page-wide scan had never examined one.
//
// Every one of them PASSED. None of them was measuring what its name said. The common shape
// is that reaching a state and asserting about a state are different acts, and only the
// second one was ever written down.
//
// So a state gets a WITNESS: the smallest observable fact that is true when the page is in
// that state and false otherwise. A spec asserts the witness BEFORE its own assertions, and
// the failure message names what is absent rather than reporting a confusing downstream
// mismatch twenty lines later.
//
// THE CONVENTION FOR NEW SPECS. If your test's title says "with X open", "from inside Y" or
// "while Z is showing", call expectState first with the witness for that state. If the
// witness you need is not here, add it here rather than inline: a witness written inline is
// a witness the next spec cannot reuse and the next reviewer cannot audit. Same reasoning as
// popup.js one directory over, which turned a trap that had cost three phases into a
// function nobody can get wrong.

const { expect } = require("@playwright/test");

/* THE CROSS-LINK'S WHOLE GATE, evaluated in the page: the key of the first railroad train whose
   popup, built now, would carry the cross-link, or null. It is railroadPopup's own test
   (frontend/systems/railroad.js), asked through the app's own two functions: the train is at its
   station for the clock it is glided by and the placement it was drawn as, AND crossLinkHtml finds
   that station in the registry, which the first witness below did not ask (the second round: with
   the railroad stops answered late, a train stood on its station, its popup opened with no link,
   and nothing redraws an open railroad popup when its station registers). One function, so the
   witness and every spec that opens "the train with the link" read the same train. */
function crossLinkedRailroadKey() {
  if (typeof railroads === "undefined") return null;
  for (const [key, record] of railroads) {
    const t = record.latest;
    if (railroadAtItsStation(t, railroadGlideAt(t), record.drawnFrom) && crossLinkHtml(`${t.system}|${t.stop_id}`) !== "") {
      return key;
    }
  }
  return null;
}

/* THE WITNESSES. Each is a name, a question asked of the live page, and the sentence a spec
   author needs to read when it is false. They are deliberately small: a witness that asserts
   a lot is a second test, and a state a spec cannot reach should fail on the state, not on
   an assertion that happens to notice. */
const WITNESSES = {
  // WHAT ".leaflet-marker-icon > 5" WAS REACHING FOR, and it took 15c to expose the
  // difference. Two spec files opened the page by polling that the marker COUNT had
  // passed five, then immediately read a specific registry (escape.spec.js takes the
  // first railroad key, markers.spec.js takes a subway trip). Five is not a state: it
  // is satisfied by whichever feeds happen to land first, so adding a sixth vehicle
  // system (NJ Transit, four markers) let the threshold pass before the RAILROADS had
  // landed, and A9j read `railroads.get(undefined)`. It failed loudly, which was luck;
  // a count threshold that stops being a proxy usually just changes what a spec is
  // measuring. Every vehicle registry non-empty is the state those specs actually
  // need, and it is a state rather than a count.
  "every vehicle system loaded": {
    ask: () =>
      [buses, trains, railroads, pathTrainRecords, ferryBoatRecords, njtTrainRecords].every(
        (registry) => registry.size > 0,
      ),
    absent:
      "at least one vehicle system has no markers yet, so a spec that reaches into a " +
      "specific registry is reading an empty map. Name the registry that is empty rather " +
      "than waiting on a marker count: a count is satisfied by whichever feed wins the race",
  },
  // THE ONE KIND A SUBWAY LOOKUP NEEDS. A1w's two Times Sq states looked "subway|127" up in
  // stationRegistry once, straight after a boot that waited for six stations of ANY kind, and the
  // stock fixture's other systems register twelve on their own, so the subway stops could still be
  // loading (the de-flake branch's adversarial round, with the subway stops answered 3 s late); the
  // second round found motion's and layout's subway lookups doing the same, and that waiting for all
  // six kinds instead made a slow AirTrain loader fail a Times Sq state for a reason that had nothing
  // to do with Times Sq. The subway loader registers every subway station in one pass, so one subway
  // row is all of them.
  "the subway stations registered": {
    ask: () => typeof stationRegistry !== "undefined" && stationRegistry.some((row) => row.kind === "subway"),
    absent:
      "the subway's stations are not in the registry yet (or the fixture no longer has any), so a " +
      "spec that looks a subway station up is reading a list without them",
  },
  // THE RAILROAD'S OWN STATIONS, for a spec about a railroad train's cross-link that needs nothing
  // else: crossLinkHtml links a train only to a registered station of its own system, so crosslink
  // A3c and A3h, which assert NO link, wait on this before reading (the fourth round asked for the
  // railroad kind alone rather than all six, which the subway's lesson above already said).
  "the railroad stations registered": {
    ask: () => typeof stationRegistry !== "undefined" && stationRegistry.some((row) => row.kind === "railroad"),
    absent:
      "the railroad's stations are not in the registry yet (or the fixture no longer has any), so a " +
      "spec reading a railroad train's cross-link would read one the registry has not reached",
  },
  // NEW JERSEY TRANSIT'S OWN STATIONS: layout A4g opens an NJ Transit station's popup from its layer.
  // The NJ Transit loader adds each station to that layer and registers it in one pass, so one row is
  // all of them (the fifth round narrowed A4g's wait to the kinds it reads).
  "the NJ Transit stations registered": {
    ask: () => typeof stationRegistry !== "undefined" && stationRegistry.some((row) => row.kind === "njt"),
    absent:
      "NJ Transit's stations are not in the registry yet (or the fixture no longer has any), so a " +
      "spec opening an NJ Transit station's popup would find its layer empty",
  },
  // A READ OF EVERY SYSTEM'S STATIONS: layout A4b samples the rail and AirTrain station squares beside
  // the vehicles (the second round found it skipping whichever had not landed). Every loader registers
  // its whole system in one pass, so every kind present is the state that read needs. The kinds are
  // the app's own: tests/clockdiscipline.test.js holds this list to frontend/systems' registerStation
  // calls, so a seventh kind cannot leave it true while its loader is still out.
  "every station system registered": {
    ask: () =>
      typeof stationRegistry !== "undefined" &&
      ["subway", "railroad", "path", "ferry", "njt", "airtrain"].every((kind) =>
        stationRegistry.some((row) => row.kind === kind),
      ),
    absent:
      "at least one system's stations are not in the registry yet (or the fixture no longer has " +
      "any), so a spec that looks a station up by key is reading a partial list",
  },
  "panel open": {
    ask: () => !document.getElementById("stations-panel").hidden,
    absent: "the station panel is closed, so nothing inside it exists to assert about",
  },
  "panel closed": {
    ask: () => document.getElementById("stations-panel").hidden,
    absent:
      "the station panel is open, so a state named for the page WITHOUT it is scanning a " +
      "different page. Measured: the closed-panel scan reports 516 nodes and the skip link " +
      "as an incomplete; the open-panel scan reports 548 and no skip-link incomplete",
  },
  "panel results listed": {
    ask: () => document.querySelectorAll("#stations-results button.station-row").length > 0,
    absent: "the panel is showing no station rows, so any claim about a row is vacuous",
  },
  "panel detail open": {
    ask: () => !!document.querySelector("#stations-detail h3"),
    absent: "no station is selected, so the arrivals detail does not exist",
  },
  "one popup open": {
    ask: () => openPopupsOnMap().length === 1,
    absent: "exactly one popup must be open; found a different number, so which popup a " +
      "click or a keypress acts on is not the question this spec thinks it is",
  },
  "two popups open": {
    ask: () => openPopupsOnMap().length === 2,
    absent:
      "two popups must be live at once for this spec to mean anything. Leaflet auto-closes " +
      "the previous popup unless the NEW one is opened with autoClose:false AND the old one " +
      "was not opened through openOn(), which is how A9m spent a round asserting nothing",
  },
  "popup finished opening": {
    ask: () => {
      const popup = openPopupsOnMap()[0];
      const el = popup && popup.getElement ? popup.getElement() : null;
      return !!el && getComputedStyle(el).opacity === "1";
    },
    absent:
      "the popup is still fading in, so it is SEMI-TRANSPARENT and whatever is behind it " +
      "shows through. A contrast scan taken now measures the popup's text against a map tile " +
      "rather than against the popup, and only the muted colours fail, which reads like a " +
      "real contrast defect and is not one",
  },
  // THE A1z5 FAMILY'S PREMISE (the flake list, docs/reviews/map-redesign-rounds.md). Five sites
  // read `[...railroads.values()].find((r) => railroadAtItsStation(r.latest))` once (three in
  // a11y.spec.js, two in layout.spec.js, one of those inside a helper four specs call), and the three
  // in a11y.spec.js read it straight after a boot that waited only for the
  // station registry, so the app's first railroad poll could still be in flight: crosslink.spec.js
  // open()'s race in a read rather than a premise. Asked through the app's own predicate, as those
  // reads are, so this witness and the reads after it cannot disagree about which train qualifies.
  "a railroad drawn on its station": {
    ask: () =>
      typeof railroads !== "undefined" && [...railroads.values()].some((r) => railroadAtItsStation(r.latest)),
    absent:
      "no railroad train is drawn on its station yet (or the fixture no longer has one), so a spec " +
      "that opens that train's popup would open nothing",
  },
  // A string expression, so the witness evaluates the same function the specs pass to page.evaluate.
  "a railroad whose popup links its station": {
    ask: `(${crossLinkedRailroadKey})() !== null`,
    absent:
      "no railroad train both stands at its station and has that station in the registry yet, so " +
      "the popup a spec opens would carry no cross-link (the railroad stops may still be loading)",
  },
  "popup has a cross-link": {
    ask: () => !!document.querySelector(".leaflet-popup-content .xlink"),
    absent:
      "the open popup carries no cross-link button, so this is not the popup the spec names. " +
      "Only a railroad train drawn ON its station gets one (see railroadAtItsStation)",
  },
  "popup under the legend": {
    ask: () => {
      const popup = openPopupsOnMap()[0];
      const el = popup && popup.getElement ? popup.getElement() : null;
      const legend = document.getElementById("panel");
      if (!el || !legend) return false;
      const a = el.getBoundingClientRect();
      const b = legend.getBoundingClientRect();
      return a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
    },
    absent:
      "the open popup does not overlap the legend, so the app has no reason to move it and " +
      "a spec about whether it moves it is asserting nothing",
  },
  "banner showing": {
    ask: () => document.querySelectorAll(".alert-banner-row").length > 0,
    absent: "the alert banner has no rows, so it is not showing and cannot be covering anything",
  },
  "background inert": {
    ask: () => !!document.getElementById("map").closest("[inert]") || document.getElementById("map").inert,
    absent: "the map is not inert, so the mobile overlay is not in the state that makes it an overlay",
  },
  "focus inside the popup": {
    ask: () => {
      const popup = openPopupsOnMap()[0];
      const el = popup && popup.getElement ? popup.getElement() : null;
      return !!el && !!document.activeElement && el.contains(document.activeElement);
    },
    absent:
      "focus is not inside the popup, so any rung, restore or rescue that keys on the rider " +
      "being inside it will not run and the spec will pass without entering the code it names",
  },
  "focus inside the panel": {
    ask: () => {
      const panel = document.getElementById("stations-panel");
      return !!panel && !panel.hidden && !!document.activeElement && panel.contains(document.activeElement);
    },
    absent: "focus is not inside the station panel, so the panel rung will not be the one that runs",
  },
};

/* ASSERT THE STATE, THEN ASSERT ABOUT IT.
   Takes one witness name or several. Polls rather than reads once, because most of these
   states are reached by a click whose effect lands on a later task, and a witness that
   flaked would be worse than no witness at all. Five seconds, unless a caller keeps a longer
   budget it already had: the de-flake branch turned four boots that polled a marker count for
   fifteen seconds into this witness, and kept their fifteen (the third round). */
async function expectState(page, names, note = "", { timeout = 5_000 } = {}) {
  for (const name of [].concat(names)) {
    const witness = WITNESSES[name];
    if (!witness) {
      throw new Error(
        `expectState: no witness named "${name}". Add it to tests/e2e/state.js rather than ` +
          `asserting inline, so the next spec can reuse it and the next reviewer can audit it.`,
      );
    }
    await expect
      .poll(async () => page.evaluate(witness.ask), { timeout })
      .toBe(true)
      .catch(() => {
        throw new Error(`state "${name}" was never reached${note ? ` (${note})` : ""}: ${witness.absent}`);
      });
  }
}

// The witness names, for the spec that asserts this file is wired into the suites rather
// than sitting unused next to them.
const witnessNames = () => Object.keys(WITNESSES);

module.exports = { expectState, witnessNames, WITNESSES, crossLinkedRailroadKey };
