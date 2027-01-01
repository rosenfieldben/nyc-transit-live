/* A TRAIN BETWEEN TWO STOPS IS DRAWN ON ITS LINE, where two polylines of the line share track.

   The fault (2026-12-27, train 1720 drawn 1.32 km off its track between Secaucus and Hoboken): the
   page put each stop on whichever of the line's polylines was nearest to it alone, and where those
   were two different ones it gave the train no track and drew it on the straight line between the
   stops. Since 2027-01-01 one polyline that holds both stops closely is enough (computeRouteSlice).

   WHAT IS DELIBERATELY NOT HERE: the rule itself, its gates, its ties and its two exceptions, which
   are frontend/helpers.test.js's, at the node tier, over every pair of both committed fixtures. This
   asks the one thing that tier cannot: whether the marker a rider sees is on the line drawn under it,
   and both are read off the map, the marker's place and the drawn line's own points. */
const { test, expect } = require("@playwright/test");
const { installMocks, json } = require("./mock");
const fx = require("./fixtures/api");
const { advance, freeze } = require("./clock");
const { njt } = require("./fixtures/glide_lines.json");

// Metres from a point to the nearest of `lines`, and which one it is. Written here rather than
// taken from the page's helpers, which are what is under test.
function offLine([lat, lon], lines) {
  const M = 111195;
  const COS = Math.cos((40.7 * Math.PI) / 180);
  let best = { metres: Infinity, line: null };
  lines.forEach((points, line) => {
    for (let i = 1; i < points.length; i++) {
      const [ay, ax] = [points[i - 1][0], points[i - 1][1] * COS];
      const [by, bx] = [points[i][0], points[i][1] * COS];
      const [dx, dy, px, py] = [bx - ax, by - ay, lon * COS - ax, lat - ay];
      const along = Math.max(0, Math.min(1, (px * dx + py * dy) / (dx * dx + dy * dy || 1)));
      const metres = Math.hypot(px - along * dx, py - along * dy) * M;
      if (metres < best.metres) best = { metres, line };
    }
  });
  return best;
}

test("G1a. an NJ Transit train between two stops on shared track is drawn on its line, not straight across", async ({
  page,
}) => {
  // Newark Broad St. to Bloomfield on the Montclair-Boonton Line, in the lines the app builds from the
  // committed publication: two polylines, one track between these stops, and a bend the straight
  // line cuts across by more than a kilometre.
  const lines = njt.lines["2"];
  const [from, to] = ["111", "19"].map((id) => ({ id, name: njt.stops[id][0], at: njt.stops[id].slice(1) }));
  expect([from.name, to.name]).toEqual(["Newark Broad St.", "Bloomfield"]);
  expect(njt.pairs, "a pair a trip calls at one after the other").toContainEqual(["2", "1", from.id, to.id]);
  // THE FAULT'S OWN CONDITION, so that a change of fixture cannot leave this passing over nothing.
  expect(offLine(from.at, lines).line, "the two stops' nearest polylines differ").not.toBe(offLine(to.at, lines).line);

  const part = (f) => from.at.map((v, i) => v + (to.at[i] - v) * f);
  const train = {
    id: "NJ_6201", trip_id: "NJ_6201", route_id: "2", headsign: "Montclair State University",
    // Where the server puts a train 120 s into 300: on the straight line (feeds/njt.py, _interpolate).
    train_num: "6201", latitude: part(0.4)[0], longitude: part(0.4)[1],
    status: "in-transit", stop_id: to.id, stop_name: to.name, delay: 0,
    prev_lat: from.at[0], prev_lon: from.at[1], prev_time: fx.FROZEN_S - 120, next_time: fx.FROZEN_S + 180,
    observed_at: fx.FROZEN_S - 5, provenance: "estimated",
  };
  const ctx = await installMocks(page);
  ctx.overrides.njt = (route) => json(route, fx.njtWithSystems({ trains: [train] }));
  ctx.overrides.njtRoutes = (route) =>
    json(route, [
      { route: "2", name: "Montclair-Boonton Line", short_name: "MNBTN", color: "E66859", text_color: null, polylines: lines },
    ]);
  ctx.overrides.njtStops = (route) =>
    json(route, [from, to].map(({ id, name, at }) => ({ id, name, lat: at[0], lon: at[1], routes: ["2"] })));
  await freeze(page, fx.FROZEN_MS);
  await page.goto("/");
  await page.waitForFunction(
    () => njtTrainRecords.size === 1 && njtRouteIndex.size === 1 && njtStopCoords.size === 2,
    null,
    { timeout: 15_000 },
  );

  const drawn = () =>
    page.evaluate(() => {
      const point = ({ lat, lng }) => [lat, lng];
      return {
        at: point(njtTrainRecords.get("NJ_6201").marker.getLatLng()),
        lines: njtRouteLines.getLayers().map((layer) => layer.getLatLngs().map(point)),
      };
    });
  // At the next poll, whichever of the three answers landed first, and again 30 s on: on the line
  // both times, far from the straight line both times, and farther along it.
  const fromStart = [];
  for (const wait of [15_000, 30_000]) {
    await advance(page, wait);
    const { at, lines: onMap } = await drawn();
    expect(onMap.length, "the line is on the map").toBeGreaterThanOrEqual(lines.length);
    const off = offLine(at, onMap).metres;
    const straight = offLine(at, [[from.at, to.at]]).metres;
    expect(off, `drawn ${Math.round(off)} m off the line on the map`).toBeLessThan(5);
    expect(straight, `and ${Math.round(straight)} m from the straight line between the stops`).toBeGreaterThan(500);
    fromStart.push(offLine(at, [[from.at, from.at]]).metres);
  }
  expect(fromStart[1]).toBeGreaterThan(fromStart[0] + 200);
});
