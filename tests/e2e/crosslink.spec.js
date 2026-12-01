// A2: reaching a station that a vehicle is parked on top of.
//
// A vehicle marker lives in markerPane (z 600) and station dots are drawn on a canvas
// in stationPane (z 450), so a vehicle sitting on its station swallows every click
// meant for the station. The inventory measured it: clicking a station with a train on
// it opens the TRAIN popup and the station popup never fires, which puts the arrivals
// a rider came for out of reach at that pixel.
//
// Two resolutions, chosen by where the position came from. DERIVED positions (subway
// placed by stop_id, PATH interpolated along a route) may be drawn a few pixels off
// their point, because moving a computation states nothing false. MEASURED positions
// may not be moved at all, so their popups carry a link to the station instead. The
// principle lives once, at crossLinkHtml in systems/shared.js.
//
// Same hermetic harness as the rest of the suite.

const { test, expect } = require("@playwright/test");
const { installMocks, json } = require("./mock");
const { expectPopupState } = require("./popup");
const fx = require("./fixtures/api");
const { advance } = require("./clock");
const { expectState, crossLinkedRailroadKey } = require("./state");

/* THE TRAIN WITH THE LINK, through state.js's one function for the cross-link's whole gate: at its
   station, AND its station in the registry. open() waits for the trains, not for the railroad stops,
   and nothing redraws an open railroad popup when its station registers (the second round), so a
   spec about the link waits for the gate first. */
async function linkedTrain(page, note) {
  await expectState(page, "a railroad whose popup links its station", note);
  return page.evaluate(crossLinkedRailroadKey);
}

async function open(page) {
  await page.clock.install({ time: new Date(fx.FROZEN_MS) });
  await page.clock.pauseAt(new Date(fx.FROZEN_MS));
  await page.goto("/");
  /* VEHICLES, NOT EVERY MARKER ICON (MR3 round 4). This counted `.leaflet-marker-icon` and
     every spec that calls it then reads a VEHICLE registry, so the count is standing in for
     "the vehicles have landed". MR3 broke that stand-in: it turned the LIRR, Metro-North and
     NJ Transit STATIONS into markers, so five station icons now exist before any vehicle poll
     has answered and `> 5` can be satisfied with a single vehicle of any kind on the page.
     crosslink.spec.js A3a went red in CI on exactly that, with "the fixture must contain a
     placed railroad train" over an empty `railroads`. `:not(.rail-stn-marker)` is the class
     every rail station icon carries and no vehicle does, so the sentinel means again what it
     was written to mean, and slightly more than it did: three NJ Transit station squares had
     been counted as vehicles since 15c. */
  await expect
    .poll(
      async () =>
        page.evaluate(() => document.querySelectorAll(".leaflet-marker-icon:not(.rail-stn-marker)").length),
      { timeout: 15_000 },
    )
    .toBeGreaterThan(5);
  /* AND THE TWO REGISTRIES THIS FILE READS, by name (MR3 round 4). Every spec below reaches
     into `railroads` or `trains` on the very next line, so "some vehicles have landed" is not
     the premise any of them needs: a page with six buses and no railroad satisfies the count
     above and then fails on an empty map of railroad trains, which is what CI saw. Waiting for
     the thing the spec is about turns a premise assertion into a wait, which is the honest
     shape: the assertion was never testing anything, it was reporting a race. */
  await expect
    .poll(async () => page.evaluate(() => (railroads.size > 0 && trains.size > 0 ? "both" : "waiting")), {
      timeout: 15_000,
    })
    .toBe("both");
}

// The OPEN popup's text, read through Leaflet rather than by querying the document.
// A closing popup lingers in the DOM while it fades, so a document query can return
// the popup that was just dismissed; that cost a debugging round here and is the same
// trap the product code hit.
// AND NOT THROUGH map._popup, since round 3. That field answers "which opened most
// recently" and is never cleared on close, so on a closed-then-not-reopened popup it
// reports the corpse. openPopupsOnMap is the app's own register of what is actually on
// the map; asking it means this helper cannot disagree with the code it is testing.
const popupText = (page) => page.evaluate(() => {
  const [popup] = openPopupsOnMap();
  const root = popup && popup.getElement ? popup.getElement() : null;
  const el = root ? root.querySelector(".leaflet-popup-content") : null;
  return el ? el.textContent.replace(/\s+/g, " ").trim() : null;
});

test("A3a. a railroad train parked on its station links to that station's arrivals", async ({ page }) => {
  // The LIRR fixture train is served `placed` with no anchors to glide from, which is
  // what the placement decode emits on a train's first poll: it is drawn at the station
  // its stop_id names, on top of the station dot. That stop_id is also the only station
  // identity in the payload, and it is what the link resolves through: no distance
  // math, no nearest-station guess. Selected by the app's own gate (railroadAtItsStation,
  // 6.3, and the registry crossLinkHtml reads), so this spec cannot drift from what the app links.
  await installMocks(page);
  await open(page);

  // Open the placed train's popup by clicking its marker directly, which is what a
  // rider does when the train is covering the station.
  const placed = await page.evaluate((key) => {
    if (key === null) return null;
    const t = railroads.get(key).latest;
    return { key, stop: t.stop_id, system: t.system };
  }, await linkedTrain(page, "A3a opens that train"));
  expect(placed, "the fixture must contain a placed railroad train").not.toBeNull();
  await page.evaluate((key) => railroads.get(key).marker.openPopup(), placed.key);

  const link = page.locator(".xlink");
  await expect(link).toHaveCount(1);
  // The station NAME is in the accessible name, so "Also here" is never announced on
  // its own with no indication of where.
  await expect(link).toContainText("Also here:");
  const label = await link.textContent();
  expect(label.replace("Also here:", "").trim().length, "the link must name the station").toBeGreaterThan(0);
  // And it resolves through a SYSTEM-QUALIFIED registry key, because LIRR and MNR id
  // spaces are independent and both are bare integers.
  await expect(link).toHaveAttribute("data-station-key", `${placed.system}|${placed.stop}`);
});

test("A3b. the cross-link works from the keyboard, and lands focus in the station popup", async ({ page }) => {
  // THE KEYBOARD PATH. A link that only works with a mouse would be a cross-link for
  // the riders who least need one: a pointer user can already zoom in and click past
  // the train.
  await installMocks(page);
  await open(page);

  const placed = await linkedTrain(page, "the spec opens that train");
  await page.evaluate((key) => railroads.get(key).marker.openPopup(), placed);
  const before = await popupText(page);
  expect(before).toContain("Train");

  // Focus the link the way a keyboard rider reaches it, then activate with Enter. It
  // is a real <button>, so Enter activates it with no handler of ours involved.
  await page.locator(".xlink").focus();
  await expect(page.locator(".xlink")).toBeFocused();
  await page.keyboard.press("Enter");

  // The STATION popup is now open, and it is a different popup than the train's.
  await expect.poll(async () => popupText(page)).not.toBe(before);
  const after = await popupText(page);
  expect(after, "the station popup should carry arrivals, not the train's details").not.toContain("live GPS");

  // AND FOCUS FOLLOWED. Activating a link that asks to go somewhere must not leave the
  // rider on a button that no longer exists: opening a Leaflet popup replaces the
  // popup pane's contents, so the pressed button is gone by now.
  const focus = await page.evaluate(() => {
    const el = document.activeElement;
    if (!el || el === document.body) return "BODY";
    return el.className || el.tagName;
  });
  expect(focus, "focus must land inside the opened popup, never on the body").toContain("leaflet-popup-content");
});

test("A3c. a vehicle that names no station gets no link at all", async ({ page }) => {
  // A GPS railroad train carries no stop_id, so there is no station identity to
  // resolve and nothing to link to. Guessing the nearest dot would be worse than
  // silence: a rider who follows a wrong "Also here" gets confidently incorrect
  // arrivals with nothing on screen to contradict them.
  await installMocks(page);
  await open(page);
  // The railroad stops registered first: until they are, crossLinkHtml draws no link for ANY train,
  // so "no link" would hold for a reason that is not this spec's (the third round).
  await expectState(page, "the railroad stations registered", "A3c's no-link has to be about the train");

  const gps = await page.evaluate(() => {
    for (const [key, record] of railroads) {
      if (record.latest.provenance === "reported") return { key, train: record.latest.train_num ?? null };
    }
    return null;
  });
  expect(gps, "the fixture must contain a GPS railroad train").not.toBeNull();
  expect(gps.train, "and it must carry a train number, which is this spec's witness").not.toBeNull();
  await page.evaluate((key) => railroads.get(key).marker.openPopup(), gps.key);

  /* THE WITNESS, AND IT IS THE TRAIN'S OWN NUMBER RATHER THAN ITS POSITION WORDS. This asserted
     `toContainText("live GPS")` to prove the open popup was the GPS train's. MR5's ruling Q1 took
     that fact away: the railroad popup was the app's only surface that named a CURRENT fix, and a
     fresh one now says nothing about its position at all, because silence means current (memo D9).
     The train number is a better witness anyway, because it identifies THIS train rather than a
     class of them, and it is read out of the record rather than typed.
     AND THE ABSENCE OF "Next stop" IS THE CLAIM'S OWN PREMISE, which nothing asserted before: this
     spec exists because a GPS train carries no stop_id, so there is nothing to link to. A popup
     naming a next stop would mean the fixture had changed under it and the missing link proved
     nothing. */
  await expect(page.locator(".leaflet-popup-content")).toContainText(`Train ${gps.train}`);
  await expect(page.locator(".leaflet-popup-content"), "a GPS fix names no stop, which is why there is no link").not.toContainText("Next stop");
  await expect(page.locator(".xlink"), "no station named, so no link").toHaveCount(0);
});

test("A3d. a subway train is drawn clear of its station dot, so both are clickable", async ({ page }) => {
  // The DERIVED half of the principle. A subway train is placed at its stop, so it sat
  // exactly on the station dot and swallowed its clicks; the marker is now anchored
  // above the point the way PATH's diamond already was. Asserted as geometry rather
  // than as an option value, so it fails if the offset stops having the effect it is
  // there for.
  await installMocks(page);
  await open(page);

  const boxes = await page.evaluate(() => {
    const marker = document.querySelector(".train-marker");
    const rect = marker.getBoundingClientRect();
    // The train's own anchor point on screen: where the station dot underneath it
    // would be drawn.
    const record = [...trains.values()][0];
    const point = map.latLngToContainerPoint(record.marker.getLatLng());
    const container = document.getElementById("map").getBoundingClientRect();
    return {
      markerBottom: rect.bottom - container.top,
      anchorY: point.y,
      iconAnchor: record.marker.getIcon().options.iconAnchor,
    };
  });
  // The marker's box ends above its own anchor point, which is the whole effect: the
  // pixel the station occupies is no longer covered by the train.
  expect(boxes.markerBottom, "the train must not cover its own anchor point").toBeLessThan(boxes.anchorY);
  expect(boxes.iconAnchor[1], "anchored above centre, like the PATH precedent").toBeGreaterThan(18 / 2);
});

test("A3e. focus parked on the cross-link survives a background refresh", async ({ page }) => {
  // FOUND BY REVIEW, BY REPRODUCTION. A popup's content is bound as a function, so the
  // 15s background refresh re-renders it wholesale and discards the old nodes. A rider
  // who tabbed to the cross-link and paused for one poll had focus dropped to
  // document.body while the button was still visibly on screen, and their Enter did
  // nothing. That is exactly the stranding the A1 focus contract exists to prevent,
  // reintroduced through a control built for keyboard riders.
  //
  // This is the same family as the two Leaflet behaviours already documented in
  // shared.js: the thing you are holding is quietly replaced underneath you.
  await installMocks(page);
  await open(page);

  const placed = await linkedTrain(page, "the spec opens that train");
  await page.evaluate((key) => railroads.get(key).marker.openPopup(), placed);
  await page.locator(".xlink").focus();
  await expect(page.locator(".xlink")).toBeFocused();

  // One full poll, which re-renders the popup.
  await advance(page, 15_000 + 1000);

  const after = await page.evaluate(() => {
    const el = document.activeElement;
    if (!el || el === document.body) return "BODY";
    return `${el.tagName}.${el.className}`;
  });
  expect(after, "focus must not be dropped to the body by a refresh").toContain("xlink");

  // AND IT STILL WORKS. Focus being on something that looks right is not enough: the
  // control must still be the live one, not a detached node left over from the render
  // that was thrown away.
  await page.keyboard.press("Enter");
  await expect.poll(async () => page.evaluate(() => (openStation ? openStation.station.name : null))).not.toBeNull();
});

test("A3g. the restored cross-link is the live one, even when the train has moved on", async ({ page }) => {
  // FOUND BY ROUND 3, WHICH EXISTED TO REVIEW ROUND 2's FIX. A3e restores focus to the
  // cross-link after a refresh destroys it, and the first version found the button again
  // by its data-station-key. That key is the STATION's, not the control's: railroad.js
  // builds it from the train's current stop_id, so a train advancing one stop changes it
  // by design. The rider tabbed to "Also here: Jamaica", the poll rendered "Also here:
  // Hicksville", the key did not match, and focus went to the inert content div while a
  // live button sat on screen. It stuck too, because the content div survives the next
  // update and the "leave alone what still has focus" guard then returns early forever.
  //
  // A3e pins the case where the stop is unchanged, which is why the suite stayed green
  // over this. This is the moving-train case, and the two together are what make the
  // restore mean "the control", not "that one station".
  const ctx = await installMocks(page);
  // A second LIRR station, so the train has somewhere to advance TO. Registered before
  // the page loads, because the station registry is built once from this payload.
  ctx.overrides.railroadStops = (route, fixtures) =>
    json(route, [...fixtures.railroadStops(), { system: "LIRR", id: "13", name: "Hicksville", lat: 40.7684, lon: -73.5251 }]);
  let advanced = false;
  ctx.overrides.railroads = (route, fixtures) => {
    const body = fixtures.railroads();
    if (advanced) {
      for (const train of body.data) if (train.stop_id === "12") {
        train.stop_id = "13";
        train.stop_name = "Hicksville";
      }
    }
    return json(route, body);
  };
  await open(page);

  const placed = await linkedTrain(page, "the spec opens that train");
  await page.evaluate((key) => railroads.get(key).marker.openPopup(), placed);
  await expect(page.locator(".xlink")).toHaveAttribute("data-station-key", "LIRR|12");
  await page.locator(".xlink").focus();
  await expect(page.locator(".xlink")).toBeFocused();

  // The train reaches its next stop, and one poll re-renders the popup around it.
  advanced = true;
  await advance(page, 15_000 + 1000);
  await expect(page.locator(".xlink")).toHaveAttribute("data-station-key", "LIRR|13");

  const after = await page.evaluate(() => {
    const el = document.activeElement;
    if (!el || el === document.body) return "BODY";
    return `${el.className}|${el.getAttribute("data-station-key")}|${el.textContent}`;
  });
  expect(after, "focus must be on the live cross-link, not on the content div").toContain("xlink");
  expect(after, "and it must be the button as it now reads, naming where it now goes").toContain("Hicksville");

  // The assertion that matters: the rider can still act. Focus sitting on a button that
  // looks right is not the same as the button working.
  await page.keyboard.press("Enter");
  await expect
    .poll(async () => page.evaluate(() => (openStation ? openStation.station.name : null)))
    .toBe("Hicksville");
});

test("A3f. a refresh leaves alone the controls it did not destroy", async ({ page }) => {
  // THE REGRESSION A3e's FIX INTRODUCED, found by five independent review lenses.
  // popup.update() reassigns the CONTENT node's innerHTML and nothing else, so the
  // popup's own close button is a sibling that survives every refresh. Restoring focus
  // unconditionally therefore moved it off a live control onto an inert container, on
  // every vehicle popup on every poll, and the rider's Enter stopped closing the popup.
  //
  // A restore is only ever correct for something that was actually destroyed.
  await installMocks(page);
  await open(page);

  const gps = await page.evaluate(() => {
    for (const [key, record] of railroads) if (record.latest.provenance === "reported") return key;
    return null;
  });
  await page.evaluate((key) => railroads.get(key).marker.openPopup(), gps);

  // The close button is the first tab stop inside any vehicle popup, and for a popup
  // with no cross-link it is the only one.
  await page.locator(".leaflet-popup-close-button").focus();
  await expect(page.locator(".leaflet-popup-close-button")).toBeFocused();

  await advance(page, 15_000 + 1000);

  const after = await page.evaluate(() => {
    const el = document.activeElement;
    if (!el || el === document.body) return "BODY";
    return `${el.tagName}.${el.className}`;
  });
  expect(after, "a surviving control must keep focus across a refresh").toContain("leaflet-popup-close-button");

  // And it still does its job, which is the assertion that matters: focus sitting on
  // the right-looking element is not the same as the rider being able to act.
  await page.keyboard.press("Enter");
  // Through the harness helper. The measurement that made it necessary is recorded in
  // tests/e2e/popup.js: on a popup closed by its own button, isPopupOpen() is false and
  // the popup's _map is cleared, but map._popup still holds a stale reference AND one
  // ".leaflet-popup" node is still in the document, because the clock is paused and the
  // corpse never finishes fading. Two of the three obvious ways to ask report it open.
  await expectPopupState(page, { registry: "railroads", key: gps }, false);
});

test("A3h. a train drawn between stations gets no link, and gets one once it has glided onto its stop (6.3)", async ({
  page,
}) => {
  // NJ TRANSIT'S LESSON, ON THE RAILROAD. Since the age gate a railroad train whose own
  // fix is old and whose prediction is fresh is served `estimated`: placed from that
  // prediction and glided between its previous stop and the stop it names. Its stop_id
  // is where it is HEADING, so a link keyed on stop_id alone (isPlacedRailroad's rule,
  // deleted) would put "Also here: Jamaica" on a train drawn between two stations, the
  // link naming a station the vehicle is not at, which the principle at crossLinkHtml
  // forbids. railroadAtItsStation asks whether it is DRAWN there instead.
  const ctx = await installMocks(page);
  ctx.overrides.railroads = (route, fixtures) => {
    const body = fixtures.railroads();
    body.data = body.data.map((t) =>
      t.system === "LIRR"
        ? {
            ...t,
            provenance: "estimated",
            prev_lat: 40.69,
            prev_lon: -73.79,
            prev_time: fx.FROZEN_S - 60,
            next_time: fx.FROZEN_S + 20,
          }
        : t,
    );
    return json(route, body);
  };
  await open(page);
  // As A3c: the stops registered, so the missing link is the train's position and not the registry.
  await expectState(page, "the railroad stations registered", "A3h's no-link has to be about the train");
  const key = "LIRR|lirr-placed-1";
  await page.evaluate((k) => railroads.get(k).marker.openPopup(), key);
  await expect.poll(() => popupText(page)).toContain("estimated from a prediction");
  // Three quarters of the way from its previous stop: not on the station its stop_id
  // names, and so no link to it.
  const between = await page.evaluate((k) => railroads.get(k).marker.getLatLng(), key);
  expect(between.lat).toBeLessThan(40.7005);
  await expect(page.locator(".xlink"), "between stations, so no link").toHaveCount(0);

  // Thirty seconds on it has glided onto its stop, and the poll that re-renders the
  // popup gives it the link, naming the station it is now drawn on.
  await advance(page, 30_000 + 1000);
  await expect(page.locator(".xlink")).toHaveCount(1);
  await expect(page.locator(".xlink")).toHaveAttribute("data-station-key", "LIRR|12");
  const there = await page.evaluate((k) => railroads.get(k).marker.getLatLng(), key);
  expect(there.lat).toBeCloseTo(40.7005, 6);
  expect(there.lng).toBeCloseTo(-73.8095, 6);
});
