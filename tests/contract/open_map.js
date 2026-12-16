// THE CONTRACT TIER'S ONE WAY TO OPEN THE MAP, shared by every spec of the tier (Release 2, Step 3's
// correction round). reload.contract.spec.js's C7a first opened with a bare page.goto: no
// default-deny rule, so it fetched real tiles from tile.openstreetmap.org, and the `load` event it
// waited on was theirs. Its first run on the review fixes commit spent 120 s of its 150 s there
// while the tiles hung. Every spec now opens through openMap and asserts the hosts it blocked.
const { expect } = require("@playwright/test");

const { APP_PORT } = require("./playwright.contract.config.js").metadata;
const APP_ORIGIN = `http://127.0.0.1:${APP_PORT}`;

/** Open the map page under a DEFAULT-DENY network rule, and record what it blocked.
 *
 * The catch-all matters more than the tile CDN it was written for. An earlier
 * version routed exactly `https://tile.openstreetmap.org/**` and aborted it, which
 * is allow-by-default wearing a hermeticity label: the moment the basemap provider
 * changed, or a font or analytics tag appeared in index.html, the specs would start
 * fetching a public host mid-run with nothing failing. Here EVERY request is seen,
 * anything not same-origin is aborted, and the blocked hosts are handed back so a
 * spec can assert the set it expected. The hermetic tier does the same thing
 * (tests/e2e/mock.js installs `page.route("**\/*")`), for the same reason.
 *
 * Two consequences beyond hermeticity: nothing here asserts on basemap imagery, and
 * a runner that cannot reach the CDN no longer waits out every tile -- which cost a
 * full minute per spec, because Leaflet appends its tiles during initial script
 * execution and they belong to the load event.
 *
 * domcontentloaded rather than load, likewise: the specs wait on their own
 * observables (markers exist, status painted), so waiting on subresources adds
 * nothing but latency.
 */
let blockedHosts = new Set();

async function openMap(page, url) {
  blockedHosts = new Set();
  await page.route("**/*", (route) => {
    const target = new URL(route.request().url());
    if (target.origin === APP_ORIGIN) return route.continue();
    blockedHosts.add(target.host);
    return route.abort();
  });
  await page.goto(url, { waitUntil: "domcontentloaded" });
}

/** The only external host the page is allowed to try for. Asserted in afterEach
 * rather than right after goto, and that timing is the point: with
 * domcontentloaded the tiles have not been requested yet when goto returns, so an
 * assertion there would inspect an empty set and pass no matter what. By afterEach
 * the spec has done all its waiting and the page has had every chance to ask.
 *
 * Kept as an assertion rather than a comment so a NEW external dependency -- a font,
 * a CDN script, a switched basemap provider -- fails and names its host, instead of
 * silently becoming an uncontrolled input to a tier whose claim is that it has none. */
const EXPECTED_EXTERNAL_HOSTS = ["tile.openstreetmap.org"];

/** The hosts the page reached for since the last openMap that this tier does not expect, and
 * the record cleared. Taken at the start of a spec's afterEach, before its restore, so the
 * assertion below can run in a finally after the restore. */
function takeUnexpectedHosts() {
  const unexpected = [...blockedHosts].filter((host) => !EXPECTED_EXTERNAL_HOSTS.includes(host));
  blockedHosts = new Set();
  return unexpected;
}

function expectNoUnexpectedHosts(unexpected) {
  expect(unexpected, "the page reached for an external host this tier does not control").toEqual([]);
}

module.exports = { EXPECTED_EXTERNAL_HOSTS, openMap, takeUnexpectedHosts, expectNoUnexpectedHosts };
