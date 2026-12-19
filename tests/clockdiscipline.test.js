// THE DE-FLAKE BRANCH: NO SPEC MOVES THE PAGE'S CLOCK EXCEPT THROUGH tests/e2e/clock.js.
//
// Run with: node --test "tests/*.test.js"  (from the repo root)
//
// WHY THIS IS A TEST AND NOT A CONVENTION. The browser tier failed at random because a long
// page.clock.runFor reached the deadline of a poll it had fired before the mocked response landed
// in real time (the flake list's 1.65 row, docs/reviews/map-redesign-rounds.md). clock.js's
// advance() and jump() cannot do that, and a spec written next month with a raw runFor can. So the
// raw calls are forbidden here, outside the helper and its allowlist, and the allowlist's size is
// written down so that growing it is a diff someone has to read.
//
// IT READS SOURCE TEXT, and says so, because the alternative (running every spec under a stub page)
// is a second test runner. It reads it through a small lexer rather than with patterns over raw
// text, because its first draft did: it matched call forms with their parenthesis, and the
// de-flake branch's adversarial round walked past it with fourteen spellings (an optional call, a
// parenthesised .call, a destructured clock, a comment between the dot and the name, a helper under
// fixtures/, a .spec.mjs file). So the rule is now about the one thing every one of those spellings
// needs: outside clock.js, no code in tests/e2e reaches a `clock` member, by a dot (page.clock,
// ?.clock, context().clock) or by destructuring or keying it ({ clock }, { clock: ... }). A local
// variable that happens to be called clock (announce A2g's reader of #clock-time) is neither.
// Comments and the contents of string literals are blanked first, so prose about the clock and a
// selector like "#clock-time" are not hits; a string that IS a clock member's name ("clock",
// "runFor", ...) is, because that is computed access. The only way left to the clock is
// rawClock(page, "<id>").runFor(...) or .fastForward(...), written exactly so, with <id> a key of
// RAW_CLOCK. A spelling built by string arithmetic is out of reach of any source scan, and is a
// review's to catch. Self-checks run every spelling the review rounds found, for this scan and for
// each of the other readers here, so none of them can go blind quietly.

const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync, readdirSync, existsSync, statSync } = require("node:fs");
const { join, resolve, relative, dirname } = require("node:path");

const ROOT = resolve(__dirname, "..");
const E2E = join(ROOT, "tests", "e2e");
const { STEP_MS, RAW_CLOCK, BODY_READS, rawClock, freeze, fixTime } = require("./e2e/clock.js");
const { FETCH_DEADLINE_MS } = require("../frontend/helpers.js");

/* `bare` is the text with every comment blanked; `code` is `bare` with every string, template and
   regex literal's contents blanked too (a template's ${...} stays code). Blanking keeps newlines, so
   an index means the same place in all three and a line number is a line number. `strings` holds
   each string and template literal's contents. An unbalanced template would end the file in the
   wrong state, which lex() refuses.

   REGEX LITERALS ARE LEXED, which a first draft said they need not be because "none in tests/e2e
   holds a quote". The second round found three that hold an odd number (pins.spec.js `/="/`,
   popups.spec.js `/^["']|["']$/g`, marktoken.js), and an odd quote opened a string that blanked the
   rest of its line, a clock call included; a regex holding `\/\/` opened a line comment and one
   holding `\/*` a block comment. A `/` starts a regex where a value may begin: the start, after an
   operator or an opening bracket, after a keyword like return, and after the `)` that closes an
   if, while, for or with header; anywhere else, a postfix ++ or -- included, it divides (the third
   round found the keyword test run on an array, so it never matched, and the header and postfix
   cases unhandled). A regex ends on its line, so a candidate that reaches a newline was a division
   after all. */
const REGEX_AFTER = new Set("([{,;:=!&|?+-*%<>~^}".split(""));
const REGEX_KEYWORDS = /\b(?:return|typeof|instanceof|in|of|new|delete|void|throw|case|do|else|yield|await)$/;
function regexStartsAt(code, i, headerCloses) {
  let k = i - 1;
  while (k >= 0 && /\s/.test(code[k])) k -= 1;
  if (k < 0) return true;
  const c = code[k];
  if ((c === "+" || c === "-") && code[k - 1] === c) return false; // a postfix ++ or -- ends a value
  if (c === ")") return headerCloses.has(k); // after if (...) a statement begins; after f(...) a value ends
  if (c === "." && code[k - 1] === "." && code[k - 2] === ".") return true; // a spread: a value begins
  if (REGEX_AFTER.has(c)) return true;
  return REGEX_KEYWORDS.test(code.slice(Math.max(0, k - 11), k + 1).join(""));
}
// Whether the ( at i opens an if, while, for, for await or with header: the word before it, past any
// whitespace (a comment there is already blanked to spaces), however far back (the fourth round).
function opensHeader(code, i) {
  const wordBefore = (end) => {
    let k = end;
    while (k >= 0 && /\s/.test(code[k])) k -= 1;
    let j = k;
    while (j >= 0 && /[\w$]/.test(code[j])) j -= 1;
    return { word: code.slice(j + 1, k + 1).join(""), at: j };
  };
  // A word right after a dot is a member's name (x.if(, a.with(, Symbol.for(), never a header (the
  // fifth round).
  const member = (end) => {
    let k = end;
    while (k >= 0 && /\s/.test(code[k])) k -= 1;
    return code[k] === ".";
  };
  const { word, at } = wordBefore(i - 1);
  if (member(at)) return false;
  if (word === "await") {
    const before = wordBefore(at);
    return before.word === "for" && !member(before.at);
  }
  return ["if", "while", "for", "with"].includes(word);
}
// A string literal's value with its escapes decoded, so "\x63lock" and 'cl\ock' read as "clock".
// A backslash before a line terminator is a line continuation, which contributes nothing.
const cook = (raw) =>
  raw.replace(/\\(?:x([0-9a-fA-F]{2})|u\{([0-9a-fA-F]+)\}|u([0-9a-fA-F]{4})|([0-7]{1,3})|(\r\n|[\s\S]))/g, (_, x, braced, u, octal, ch) =>
    x ? String.fromCharCode(parseInt(x, 16))
      : octal ? String.fromCharCode(parseInt(octal, 8)) // a legacy octal escape, legal in a sloppy CommonJS spec
      : braced ? String.fromCodePoint(parseInt(braced, 16))
        : u ? String.fromCharCode(parseInt(u, 16))
          : /^(?:\r\n|[\n\r\u2028\u2029])$/.test(ch) ? ""
            : ({ n: "\n", t: "\t", r: "\r", b: "\b", f: "\f", v: "\v", 0: "\0" })[ch] ?? ch,
  );
// The index just past a regex literal starting at i, or -1 if the text there is not one.
function regexEnd(text, i) {
  let j = i + 1;
  let inClass = false;
  while (j < text.length && text[j] !== "\n") {
    const c = text[j];
    if (c === "\\") {
      j += 2;
      continue;
    }
    if (inClass) {
      if (c === "]") inClass = false;
    } else if (c === "[") {
      inClass = true;
    } else if (c === "/") {
      j += 1;
      while (j < text.length && /[a-z]/i.test(text[j])) j += 1;
      return j;
    }
    j += 1;
  }
  return -1;
}
function lex(text) {
  const bare = text.split("");
  const code = text.split("");
  const strings = [];
  const regexes = []; // each regex literal's source, read like a string by the name checks below
  const blank = (chars, i) => {
    if (chars[i] !== "\n") chars[i] = " ";
  };
  const resume = []; // the brace depth at which each open ${ returns to its template
  const parens = []; // for each open (, whether it opens an if, while, for or with header
  const headerCloses = new Set(); // where a header's ) stands
  let depth = 0;
  let inTemplate = false;
  let literal = "";
  let i = 0;
  while (i < text.length) {
    const c = text[i];
    const d = text[i + 1];
    if (inTemplate) {
      if (c === "\\") {
        literal += c + (d ?? "");
        blank(code, i);
        blank(code, i + 1);
        i += 2;
      } else if (c === "`") {
        strings.push(literal);
        inTemplate = false;
        i += 1;
      } else if (c === "$" && d === "{") {
        strings.push(literal);
        literal = "";
        resume.push(depth);
        inTemplate = false;
        i += 2;
      } else {
        literal += c;
        blank(code, i);
        i += 1;
      }
      continue;
    }
    if (c === "/" && d !== "/" && d !== "*" && regexStartsAt(code, i, headerCloses)) {
      const end = regexEnd(text, i);
      if (end > 0) {
        regexes.push(text.slice(i + 1, text.lastIndexOf("/", end - 1)));
        for (let j = i + 1; j < end; j += 1) blank(code, j);
        i = end;
        continue;
      }
    }
    if (c === "/" && d === "/") {
      while (i < text.length && text[i] !== "\n") {
        blank(bare, i);
        blank(code, i);
        i += 1;
      }
    } else if (c === "/" && d === "*") {
      const close = text.indexOf("*/", i + 2);
      const stop = close < 0 ? text.length : close + 2;
      for (; i < stop; i += 1) {
        blank(bare, i);
        blank(code, i);
      }
    } else if (c === '"' || c === "'") {
      let j = i + 1;
      let value = "";
      while (j < text.length && text[j] !== c && text[j] !== "\n") {
        if (text[j] === "\\" && text[j + 1] === "\r" && text[j + 2] === "\n") {
          // A line continuation in a CRLF file: the backslash and both line-end characters, so the
          // string goes on past the line end as it does in JavaScript (the fifth round).
          value += "\\\r\n";
          blank(code, j);
          blank(code, j + 1);
          j += 3;
        } else if (text[j] === "\\") {
          value += text[j] + (text[j + 1] ?? "");
          blank(code, j);
          blank(code, j + 1);
          j += 2;
        } else {
          value += text[j];
          blank(code, j);
          j += 1;
        }
      }
      strings.push(value);
      i = j + 1;
    } else if (c === "`") {
      inTemplate = true;
      literal = "";
      i += 1;
    } else if (c === "}" && resume.length && resume[resume.length - 1] === depth) {
      resume.pop();
      inTemplate = true;
      i += 1;
    } else {
      if (c === "{") depth += 1;
      if (c === "}") depth -= 1;
      if (c === "(") parens.push(opensHeader(code, i));
      if (c === ")" && parens.pop()) headerCloses.add(i);
      i += 1;
    }
  }
  if (inTemplate || resume.length) throw new Error("lex: the text ends inside a template literal");
  return { bare: bare.join(""), code: code.join(""), strings, regexes };
}

// The one allowed form, matched on `bare` (strings kept, so the id is readable).
const RAW_CALL = /\brawClock\(\s*[\w$]+\s*,\s*"([^"]+)"\s*\)\s*\.\s*(runFor|fastForward)\s*\(/g;
// A string literal that is a clock member's name is computed access to the clock.
const CLOCK_NAMES = /^\s*(?:clock|runFor|fastForward|install|pauseAt|resume|setFixedTime|setSystemTime|runAll|runToLast)\s*$/;

function violations(text) {
  const { bare, code, strings, regexes } = lex(text);
  const at = (index) => code.slice(0, index).split("\n").length;
  const allowed = new Set(); // where each allowed call's rawClock and its method name begin
  for (const m of bare.matchAll(RAW_CALL)) {
    allowed.add(m.index);
    allowed.add(m.index + m[0].lastIndexOf(m[2]));
  }
  const found = [];
  // The clock object reached in code: by a dot (page.clock, ?.clock, context().clock), or
  // destructured or keyed ({ clock }, { clock: { runFor } }, { a, clock }).
  for (const m of code.matchAll(/\.\s*clock\b|[{,]\s*clock\s*[,}:]/g)) found.push(`${at(m.index)}: ${m[0].trim()}`);
  // The two moves anywhere but in the allowed form, and rawClock anywhere but there or in a list
  // of names (the require that brings it in): an alias, a .call, a second call through a saved
  // rawClock(...).
  for (const m of code.matchAll(/\b(?:rawClock|runFor|fastForward)\b/g)) {
    if (allowed.has(m.index)) continue;
    if (m[0] === "rawClock" && /^\s*[,}]/.test(code.slice(m.index + m[0].length))) continue;
    found.push(`${at(m.index)}: ${m[0]}`);
  }
  for (const value of strings) if (CLOCK_NAMES.test(cook(value))) found.push(`string "${value}"`);
  // A regex's source is a string too (page[/clock/.source], the fourth round).
  for (const value of regexes) if (CLOCK_NAMES.test(value)) found.push(`regex /${value}/`);
  // An identifier spelled with an escape (`page.\\u0063lock`) is valid JavaScript and reads as
  // neither name above, so any escape left in code, outside every literal, is a hit of its own.
  for (const m of code.matchAll(/\\u/g)) found.push(`${at(m.index)}: an escaped identifier`);
  return found;
}

// The ids of the allowed calls, each counted only where its rawClock stands in code: a string or
// template that spells the call is not a use (the third round).
const rawIds = (text) => {
  const { bare, code } = lex(text);
  return [...bare.matchAll(RAW_CALL)].filter((m) => code[m.index] === "r").map((m) => m[1]);
};

/* EVERY FILE PLAYWRIGHT COULD RUN OR A SPEC COULD REQUIRE. The whole tree under tests/e2e, at any
   depth (fixtures/ is a directory of modules), skipping only node_modules as Playwright's own
   collection does, in every extension its default testMatch takes (the pattern's `?(c|m)[jt]s?(x)`,
   so .cjsx and .mts as well as .js); and then every file those files require or import by a relative
   path, wherever it is, and every file THOSE require, because a spec can reach a helper outside
   tests/e2e (a11y.spec.js requires ../specids) and the second round's point was that a clock call
   there was never read. A require whose path is not a literal is out of reach of a source scan. */
const SOURCE = /\.(?:[cm]?[jt]sx?)$/;
function walk(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return entry.name === "node_modules" ? [] : walk(path);
    return SOURCE.test(entry.name) ? [path] : [];
  });
}
// require("./x"), require.resolve("./x"), import ... from "./x", import "./x", import("./x") and
// import(`./x`), each with a relative literal; and a directory's index in any extension.
// Space between the name and the parenthesis is allowed (a comment there is blanked to spaces). A
// require reached through an alias (`const load = require`) or createRequire is out of a source
// scan's reach, as a computed path is.
const RELATIVE = /\brequire\s*(?:\.\s*resolve\s*)?\(\s*["'`](\.\.?\/[^"'`]+)["'`]\s*\)|\bfrom\s*["'](\.\.?\/[^"']+)["']|\bimport\s*\(?\s*["'`](\.\.?\/[^"'`]+)["'`]/g;
const EXTENSIONS = [".js", ".cjs", ".mjs", ".ts", ".cts", ".mts", ".jsx", ".tsx", ".cjsx", ".mjsx", ".ctsx", ".mtsx"];
function resolveRelative(from, spec) {
  const base = resolve(dirname(from), spec);
  const tries = [base, ...EXTENSIONS.map((x) => base + x), ...EXTENSIONS.map((x) => join(base, "index" + x))];
  return tries.find((p) => existsSync(p) && statSync(p).isFile()) || null;
}
// The relative paths a file requires or imports, read the way the walk reads them.
const relativeSpecs = (text) => [...lex(text).bare.matchAll(RELATIVE)].map((m) => m[1] || m[2] || m[3]);
function withRequired(paths) {
  const seen = new Set(paths);
  const queue = [...paths];
  while (queue.length) {
    const path = queue.shift();
    for (const spec of relativeSpecs(readFileSync(path, "utf8"))) {
      const target = resolveRelative(path, spec);
      if (target && SOURCE.test(target) && !seen.has(target)) {
        seen.add(target);
        queue.push(target);
      }
    }
  }
  return [...seen];
}
const files = withRequired(walk(E2E))
  .filter((path) => path !== join(E2E, "clock.js"))
  .map((path) => ({ name: relative(ROOT, path), text: readFileSync(path, "utf8") }));

test("de-flake: clock.js's step is below the app's fetch deadline (the coupling)", () => {
  // Literals, not one constant read against the other: either number moving is a decision.
  assert.equal(FETCH_DEADLINE_MS, 15_000, "the app's fetch deadline moved; re-read clock.js's header before moving the step");
  assert.equal(STEP_MS, 1_000);
  assert.ok(
    STEP_MS < FETCH_DEADLINE_MS,
    "a step of advance() must be shorter than the fetch deadline, or one step can fire a poll and reach its deadline",
  );
});

test("de-flake: no spec moves the clock except through clock.js or its allowlist", () => {
  const bad = files.flatMap(({ name, text }) => violations(text).map((v) => `${name}:${v}`));
  assert.deepEqual(bad, [], "use advance()/jump() from tests/e2e/clock.js, or rawClock(page, id) with an allowlisted id");
});

test("de-flake: every boot goes through clock.js, and clock.js boots an hour early", async () => {
  // The scan above already fails any clock call outside clock.js; this pins what the two boots in it
  // DO, on a page whose clock records every call, so a call added, dropped or reordered fails here.
  // (Its first draft matched two lines of freeze()'s source, and a call slipped between them, the
  // backward pause this exists to prevent, passed.)
  // Each call takes a turn of the event loop to finish, as a protocol call does, and the recorder
  // notes a call that starts while another is still running, so a dropped await or a Promise.all
  // records ["overlapping", ...] or leaves a call unfinished when freeze() returns (the second
  // round found a first draft's recorder recording both of those as the right two calls).
  const recorder = () => {
    const calls = [];
    let running = 0;
    const plain = (arg) => (arg instanceof Date ? arg.getTime() : arg && arg.time instanceof Date ? { time: arg.time.getTime() } : arg);
    const clock = new Proxy({}, {
      get: (_, name) => (arg) => {
        if (running) calls.push(["overlapping", name]);
        calls.push([name, plain(arg)]);
        running += 1;
        return new Promise((done) => setImmediate(() => { running -= 1; done(); }));
      },
    });
    return { page: { clock }, calls, finished: () => running === 0 };
  };
  const at = 1_782_993_600_000;
  const frozen = recorder();
  await freeze(frozen.page, at);
  assert.ok(frozen.finished(), "freeze() returned with a clock call still running: an await was dropped");
  assert.deepEqual(frozen.calls, [["install", { time: at - 3_600_000 }], ["pauseAt", at]], "freeze(): install an hour early, then pause at the frozen time, and nothing else");
  const fixed = recorder();
  await fixTime(fixed.page, at);
  assert.ok(fixed.finished(), "fixTime() returned with its clock call still running: an await was dropped");
  assert.deepEqual(fixed.calls, [["setFixedTime", at]], "fixTime(): the fixed, unpaused clock, and nothing else");
  const boots = files.reduce((n, { text }) => n + (text.match(/\bawait (?:freeze|fixTime)\(page, /g) || []).length, 0);
  assert.ok(boots > 0, "the suite's boots are no longer found by name, so this test can no longer see them");
});

test("de-flake: the raw-clock allowlist is the size written here, and every entry is used", () => {
  const ids = Object.keys(RAW_CLOCK);
  // 12 since Release 2, Step 3's correction round 2: reload R2w's three moves and R2x's one, with answers held.
  assert.equal(ids.length, 12, "the allowlist changed size; say why in the entry and change this literal");
  for (const [id, reason] of Object.entries(RAW_CLOCK)) {
    assert.ok(typeof reason === "string" && reason.length > 40, `RAW_CLOCK["${id}"] needs a reason a reviewer can read`);
  }
  // One entry per call, so each entry's reason is the reason for exactly one line.
  const used = files.flatMap(({ text }) => rawIds(text));
  for (const id of used) assert.ok(ids.includes(id), `rawClock(page, "${id}") names no RAW_CLOCK entry`);
  for (const id of ids) {
    assert.equal(used.filter((u) => u === id).length, 1, `RAW_CLOCK["${id}"] must be used by exactly one call`);
  }
  // And one call is one move, and nothing but a move: the handle has runFor and fastForward only,
  // each good once, and a second use of the id on the same page throws, so a loop or a shared helper
  // around the one call site cannot turn an entry into many, or into a boot.
  const calls = [];
  // A page's clock is its browser context's, so the fake pages carry a context, and two pages of
  // one context share one record of what has run.
  const fake = (context = {}) => ({
    context: () => context,
    clock: {
      runFor: (ms) => calls.push(["runFor", ms]),
      fastForward: (ms) => calls.push(["fastForward", ms]),
      pauseAt: (at) => calls.push(["pauseAt", at]),
    },
  });
  const sharedContext = {};
  const page = fake(sharedContext);
  const handle = rawClock(page, "K1d");
  assert.deepEqual(Object.keys(handle).sort(), ["fastForward", "runFor"], "a raw handle moves the clock and does nothing else");
  handle.runFor(16_000);
  assert.throws(() => handle.runFor(1), /has already moved the clock/);
  assert.throws(() => handle.fastForward(1), /has already moved the clock/);
  assert.throws(() => rawClock(page, "K1d"), /already ran on this page's clock/);
  assert.throws(() => rawClock(fake(sharedContext), "K1d"), /already ran on this page's clock/, "a second page of the same context moves the same clock");
  rawClock(fake(), "K1d").fastForward(2_000); // a second context is a second test
  assert.deepEqual(calls, [["runFor", 16_000], ["fastForward", 2_000]]);
  assert.throws(() => rawClock(page, "not-an-entry"), /is not in RAW_CLOCK/);
});

// In code, or as a string or a regex's source that names it (window["__fetchTracker"], the third round).
function readsTracker(text) {
  const { code, strings, regexes } = lex(text);
  return /__fetchTracker/.test(code) || [...strings.map(cook), ...regexes].some((s) => s.includes("__fetchTracker"));
}

/* A BODY READ, as the app's source can be read for one. settle() trusts tracker.pending === 0 to mean
   every response has been read by the code that fetched it, and the tracker counts BODY_READS (and a
   clone's) only. A read is recognised by its reader's NAME being called: `.json(`, an optional
   `.json?.(`, or through `.call(`, `.apply(` or `.bind(` (optional or not); or by a stream's own
   readers (getReader, tee, pipeTo, pipeThrough); or by computed access, a string or a regex's source
   that names a reader; or by `for await`, which iterates a stream; or by `new Response(...)`, a body
   the tracker never wrapped. A reader called through .call, .apply or .bind can be the prototype's
   rather than the response's own (Response.prototype.json.call(res)), which the tracker's wrapper on
   the response never sees, so that form is flagged whatever its name. And a reader's name reached as
   a member without being called by one of those forms (Reflect.apply(Response.prototype.json, ...))
   or destructured is flagged as reached: the clock scan's lesson, that a member reached is the
   hazard and not only a member called (the fifth round). A destructure is read in every binding
   pattern (a declaration's, an assignment's, a for-of's, a function's or an arrow's parameters) at
   any depth (const { prototype: { json } } = Response, the sixth round); one with a default
   ({ text = "" } = {}) is read as a parameter's, as the app's popupTitleHtml has, and left out. And,
   as in the clock scan, an escape left in code (an identifier spelled with \\u) is a hit of its own
   (the sixth round). Not `.body` itself, which is
   also the name of the app's own state (openStation.body, a rail tag's state.body), and not
   `.values()`, which every Map in the app answers: those two are out of a source scan's reach, and
   this says so rather than claiming them (the third and fourth rounds). */
const READER_NAMES = ["json", "text", "arrayBuffer", "blob", "formData", "bytes", "getReader", "tee", "pipeTo", "pipeThrough", "clone"];
const READER_MEMBER = new RegExp(`\\.\\s*(${READER_NAMES.join("|")})\\b`, "g");
// A destructured key (shorthand, or renamed with a colon) at any depth of a pattern, not one with a
// default and not a new name.
const READER_KEY = new RegExp(`[{,]\\s*(${READER_NAMES.join("|")})\\s*(?=[,}:])`, "g");
// Every binding pattern in `code`, as text: after const, let or var; before an assignment's `=`;
// a function's and an arrow's parameter list, each once. Brackets are matched in `code`, where
// strings are blank.
function bindingPatterns(code) {
  const close = { "{": "}", "[": "]", "(": ")" };
  const open = { "}": "{", "]": "[", ")": "(" };
  const forward = (i) => {
    let depth = 0;
    for (let j = i; j < code.length; j += 1) {
      if (close[code[j]]) depth += 1;
      if (open[code[j]] && --depth === 0) return [i, code.slice(i, j + 1)];
    }
    return [i, code.slice(i)];
  };
  const backward = (j) => {
    let depth = 0;
    for (let i = j; i >= 0; i -= 1) {
      if (open[code[i]]) depth += 1;
      if (close[code[i]] && --depth === 0) return [i, code.slice(i, j + 1)];
    }
    return [0, code.slice(0, j + 1)];
  };
  const out = new Map(); // by where the pattern starts, so one found two ways is read once
  const add = ([at, text]) => out.set(at, text);
  for (const m of code.matchAll(/\b(?:const|let|var)\s*([{[])/g)) add(forward(m.index + m[0].length - 1));
  for (const m of code.matchAll(/([}\]])\s*=(?![=>])/g)) add(backward(m.index));
  for (const m of code.matchAll(/(\))\s*=>/g)) add(backward(m.index));
  for (const m of code.matchAll(/\bfunction\b[^(]*\(/g)) add(forward(m.index + m[0].length - 1));
  return [...out.values()];
}
const READER_CALL = new RegExp(`\\.\\s*(${READER_NAMES.join("|")})\\s*(?:\\?\\.\\s*)?(\\(|(?:\\?\\.|\\.)\\s*(?:call|apply|bind)\\s*(?:\\?\\.\\s*)?\\()`, "g");
function bodyReads(text) {
  const { code, strings, regexes } = lex(text);
  const seen = [];
  for (const m of code.matchAll(READER_CALL)) seen.push(m[2] === "(" ? m[1] : `${m[1]} through call`);
  const called = new RegExp(READER_CALL.source, "y");
  for (const m of code.matchAll(READER_MEMBER)) {
    called.lastIndex = m.index;
    if (!called.test(code)) seen.push(`${m[1]} reached`);
  }
  for (const pattern of bindingPatterns(code)) {
    for (const key of pattern.matchAll(READER_KEY)) seen.push(`${key[1]} destructured`);
  }
  for (const m of code.matchAll(/\\u/g)) seen.push("an escaped identifier");
  for (const s of [...strings.map(cook), ...regexes]) if (READER_NAMES.includes(s)) seen.push(`computed ${s}`);
  if (/\bfor\s+await\b/.test(code)) seen.push("for await");
  if (/\bnew\s+Response\s*\(/.test(code)) seen.push("new Response");
  return seen;
}

// THE APP'S OWN SOURCE, as the pins below read it: the scripts frontend/index.html loads, but the
// vendored Leaflet. One list for every pin that reads the app, so none reads less of it than
// another; and a test below holds it to every script file under frontend/, so a source added in a
// new directory or extension is read or fails, not read by no pin (the fifth round).
const INDEX_HTML = readFileSync(join(ROOT, "frontend", "index.html"), "utf8");
const APP_FILES = [...INDEX_HTML.matchAll(/<script\b[^>]*\bsrc="([^"]+)"/g)]
  .map((m) => m[1])
  .filter((src) => !src.startsWith("vendor/"))
  .map((src) => join(ROOT, "frontend", src));

test("de-flake: no spec re-derives what settle() knows; the fetch tracker is clock.js's", () => {
  // quiet() is the one reader of "what is in flight": settle(), settleHolding() and the boot order's
  // settleSources() wait on it. Four specs once wrote its condition out by hand (the second round),
  // each a copy nothing tied to it, so the tracker's record is read only by clock.js and by clock.js's
  // own spec, which pins it; the boot order's first draft read it from mock.js, and failed here.
  const readers = files
    .filter(({ name }) => name !== join("tests", "e2e", "clock.spec.js"))
    .filter(({ text }) => readsTracker(text))
    .map(({ name }) => name);
  assert.deepEqual(
    readers,
    [],
    "wait through settle() or settleHolding() (tests/e2e/clock.js) instead of reading window.__fetchTracker; the boot order's wait is settleSources(), and mock.js's",
  );
});

/* THE BOOT ORDER IS mock.js's (its header): one place holds a source's first answer, through clock.js's
   settleSources(), and a spec that calls it is a second order nothing ties to the first. And its one
   switch, ctx.bootOrder = false, is for a spec whose subject is a non-source fetch held out at boot on
   purpose, so every use says why on the line above it, where a reviewer reads it. Read through the
   lexer: a use written any other way (true, a computed key, a string naming it) is listed, not passed. */
const MOCK = join("tests", "e2e", "mock.js");
function orderUses(text) {
  const { code, strings, regexes } = lex(text);
  const lines = text.split("\n");
  const at = (index) => code.slice(0, index).split("\n").length;
  // EVERY reach of settleSources counts, in a call, a list of names, an alias or a reference passed on
  // (the review round passed it to a helper, through an array and through an object, and the first draft,
  // which counted calls alone, saw none of them): no spec has a reason to name it at all.
  const calls = [...code.matchAll(/\bsettleSources\b/g)];
  const switches = [...code.matchAll(/\bbootOrder\b/g)].map((m) => {
    const line = at(m.index);
    const above = (lines[line - 2] || "").trim();
    return {
      line,
      off: /^\s*=\s*false\s*;/.test(code.slice(m.index + m[0].length)),
      commented: above.startsWith("//") || above.startsWith("*") || above.endsWith("*/"),
    };
  });
  const named = [...strings.map(cook), ...regexes].filter((s) => /^\s*(?:bootOrder|settleSources)\s*$/.test(s));
  return { calls: calls.map((m) => at(m.index)), switches, named };
}

test("de-flake: the boot order is mock.js's, and every use of its switch says why", () => {
  const bad = [];
  let switched = 0;
  for (const { name, text } of files) {
    const { calls, switches, named } = orderUses(text);
    if (name !== MOCK) for (const line of calls) bad.push(`${name}:${line}: settleSources is mock.js's boot order's wait, and no spec names it`);
    for (const value of named) bad.push(`${name}: a string naming "${value}"`);
    if (name === MOCK) continue;
    for (const use of switches) {
      if (!use.off) bad.push(`${name}:${use.line}: bootOrder is switched only as ctx.bootOrder = false;`);
      else if (!use.commented) bad.push(`${name}:${use.line}: ctx.bootOrder = false with no comment above it saying why`);
      else switched += 1;
    }
  }
  assert.deepEqual(bad, []);
  assert.ok(switched > 0, "no spec switches the order off, so this test can no longer see a use (clock.spec.js K2c does)");
  assert.ok(orderUses(readFileSync(join(ROOT, MOCK), "utf8")).calls.length > 0, "mock.js no longer calls settleSources: the boot order is gone");
  // The spellings this reads, each as it must be classed.
  const read = (text) => orderUses(text);
  assert.deepEqual(read("// why\nctx.bootOrder = false;").switches, [{ line: 2, off: true, commented: true }]);
  assert.deepEqual(read("ctx.bootOrder = false;").switches, [{ line: 1, off: true, commented: false }]);
  assert.deepEqual(read("/* why */\nc.bootOrder = false;").switches, [{ line: 2, off: true, commented: true }]);
  assert.deepEqual(read("// why\nctx.bootOrder = true;").switches, [{ line: 2, off: false, commented: true }]);
  assert.deepEqual(read('ctx["bootOrder"] = false;').named, ["bootOrder"]);
  assert.deepEqual(read("await settleSources(page, \"buses\");").calls, [1]);
  assert.deepEqual(read("const { settle, settleSources } = require(\"./clock\");").calls, [1]);
  assert.deepEqual(read("retry(settleSources, page, \"buses\");").calls, [1]);
  assert.deepEqual(read("[settleSources, settle][0](page, \"buses\");").calls, [1]);
  assert.deepEqual(read("const w = { a: settleSources }; w.a(page, \"buses\");").calls, [1]);
  assert.deepEqual(read("ctx[/bootOrder/.source] = false;").named, ["bootOrder"]);
  // quiet() itself is not exported, so a spec cannot wait on it with an order of its own.
  assert.equal(require("./e2e/clock.js").quiet, undefined, "clock.js exports quiet() again: a spec could run a second boot order through it");
});

test("de-flake: the app's source the pins read is every script it loads, and every script under frontend/", () => {
  const onDisk = [];
  const visit = (dir) => {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const path = join(dir, entry.name);
      if (entry.isDirectory()) {
        if (entry.name !== "vendor") visit(path);
      } else if (/\.[cm]?js$/.test(entry.name) && !/\.test\.[cm]?js$/.test(entry.name)) {
        onDisk.push(path);
      }
    }
  };
  visit(join(ROOT, "frontend"));
  assert.ok(APP_FILES.includes(join(ROOT, "frontend", "map.js")), "index.html no longer reads as this test reads it");
  assert.deepEqual([...APP_FILES].sort(), onDisk.sort(), "frontend/index.html's scripts and the script files under frontend/ differ");
  assert.deepEqual(
    [...INDEX_HTML.matchAll(/<script\b(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/g)].map((m) => m[1].trim()).filter(Boolean),
    [],
    "index.html has an inline script, which no pin reads",
  );
});

test("de-flake: every body the app reads, it reads through a reader the fetch tracker counts", () => {
  // A body read the tracker never counts would let advance() move the clock on mid-read, so the app's
  // own source is held to BODY_READS (the second round); bodyReads() above says how a read is found.
  const seen = APP_FILES.flatMap((path) => bodyReads(readFileSync(path, "utf8")).map((r) => `${relative(ROOT, path)}: ${r}`));
  assert.ok(seen.some((s) => s.endsWith(": json")), "the scan no longer finds the app's res.json() calls, so it can no longer see a reader");
  const counted = new Set([...BODY_READS, "clone"]);
  assert.deepEqual(seen.filter((s) => !counted.has(s.split(": ")[1])), [], "the app reads a body in a way the fetch tracker (tests/e2e/clock.js BODY_READS) does not count");
});

/* EVERY REGISTRATION OF A STATION, as the app's source can be read for one. Each code occurrence of
   registerStation but its own declaration must be a direct call, registerStation( or
   registerStation?.(, whose argument is an object literal with exactly one top-level kind: "<literal>".
   Anything else (through .call, .apply or .bind, parenthesised, passed as a callback, a member of
   something else, named by a string or a regex, spelled with an escape, a kind that is not a literal
   or is not there, a spread that could override it) is returned as unreadable, so the pin fails on
   it rather than leaving its kind out: the clock scan's way, every reach and not only the calls it
   can parse (the fifth round, which found the call-form pattern blind to registerStation?.call(;
   the sixth, the escape, the spread, and a kind read from inside a string). */
function stationCalls(text) {
  const { bare, code, strings, regexes } = lex(text);
  const kinds = [];
  const unreadable = [];
  for (const s of [...strings.map(cook), ...regexes]) if (s === "registerStation") unreadable.push("named by a string");
  for (const m of code.matchAll(/\\u/g)) unreadable.push("an escaped identifier");
  for (const m of code.matchAll(/\bregisterStation\b/g)) {
    const before = code.slice(0, m.index);
    if (/\bfunction\s*$/.test(before)) continue; // its own declaration
    if (/\.\s*$/.test(before)) {
      unreadable.push("a member of something else");
      continue;
    }
    const call = code.slice(m.index + m[0].length).match(/^\s*(?:\?\.\s*)?\(\s*\{/);
    if (!call) {
      unreadable.push("not a direct call with an object literal");
      continue;
    }
    const open = m.index + m[0].length + call[0].length - 1;
    // The object's own level only, from `bare` (strings kept) where `code` (strings blanked) says the
    // depth is one: a nested object's kind is not this call's.
    let depth = 0;
    let top = "";
    let topCode = "";
    for (let i = open; i < code.length; i += 1) {
      if ("{[(".includes(code[i])) depth += 1;
      if ("}])".includes(code[i])) depth -= 1;
      if (depth === 0) break;
      top += depth === 1 ? bare[i] : " ";
      topCode += depth === 1 ? code[i] : " ";
    }
    // One kind, standing in code (not inside a string), whose value is a literal, and no spread.
    const inCode = [...topCode.matchAll(/\bkind\b/g)];
    const literal = inCode.length === 1 ? top.slice(inCode[0].index).match(/^kind\s*:\s*"([^"\\]*)"\s*(?=,|$)/) : null;
    if (literal && !topCode.includes("...")) kinds.push(literal[1]);
    else unreadable.push("its kind is not one literal in its object");
  }
  return { kinds, unreadable };
}

test("de-flake: the station witness names every kind of station the app registers, and no other", () => {
  // tests/e2e/state.js's "every station system registered" is a list of kinds written by hand, and
  // the read after it (layout A4b's sample of every station square) trusts it to mean "every loader
  // has run". A seventh kind would leave it true
  // while that loader was still out (the second round), so the list is held to the app's own
  // registerStation calls, each of which names its kind as a literal.
  const witness = readFileSync(join(E2E, "state.js"), "utf8").match(/"every station system registered":[\s\S]*?\[([^\]]*)\]\.every/);
  assert.ok(witness, "state.js no longer has the station witness in the shape this test reads");
  const listed = [...witness[1].matchAll(/"([a-z]+)"/g)].map((m) => m[1]).sort();
  // Every registration, and the kind each names, read by stationCalls() above; anything it cannot
  // read fails here rather than leaving its kind out of the comparison below.
  const stations = {
    'registerStation({\n  key: k,\n  kind: "path",\n});': { kinds: ["path"], unreadable: 0 },
    'registerStation?.({ key: k, kind: "ferry" });': { kinds: ["ferry"], unreadable: 0 },
    'registerStation({ key: k, extra: { kind: "x" }, kind: "njt" });': { kinds: ["njt"], unreadable: 0 },
    "function registerStation(entry) {}": { kinds: [], unreadable: 0 },
    'registerStation?.call(null, { kind: "pathx" });': { kinds: [], unreadable: 1 },
    'registerStation.call(null, { kind: "pathx" });': { kinds: [], unreadable: 1 },
    '(registerStation)({ kind: "pathx" });': { kinds: [], unreadable: 1 },
    '[{ kind: "pathx" }].forEach(registerStation);': { kinds: [], unreadable: 1 },
    'registerStation.bind(null)({ kind: "pathx" });': { kinds: [], unreadable: 1 },
    'loader.registerStation({ kind: "pathx" });': { kinds: [], unreadable: 1 },
    'window["registerStation"]({ kind: "pathx" });': { kinds: [], unreadable: 1 },
    "registerStation({ key: k, kind: KIND });": { kinds: [], unreadable: 1 },
    "registerStation({ key: k, kind });": { kinds: [], unreadable: 1 },
    'registerStation({ kind: "a", kind: "b" });': { kinds: [], unreadable: 1 },
    // The sixth round's: an escaped name, a regex naming it, a literal beside a second kind, a kind
    // read from inside a string, and a spread after the literal.
    'registerStatio\\u006E({ kind: "pathx" });': { kinds: [], unreadable: 1 },
    "const f = window[/registerStation/.source];": { kinds: [], unreadable: 1 },
    'registerStation({ kind: "path", kind });': { kinds: [], unreadable: 1 },
    "registerStation({ note: ', kind: \"x\",', kind: K });": { kinds: [], unreadable: 1 },
    'registerStation({ kind: "path", ...entry });': { kinds: [], unreadable: 1 },
    "registerStation(entry);": { kinds: [], unreadable: 1 },
  };
  for (const [text, want] of Object.entries(stations)) {
    const got = stationCalls(text);
    assert.deepEqual({ kinds: got.kinds, unreadable: got.unreadable.length }, want, `the station pin reads "${text}" wrong`);
  }
  const registered = [];
  const unreadable = [];
  for (const path of APP_FILES) {
    const got = stationCalls(readFileSync(path, "utf8"));
    registered.push(...got.kinds);
    unreadable.push(...got.unreadable.map((why) => `${relative(ROOT, path)}: ${why}`));
  }
  assert.deepEqual(unreadable, [], "a registerStation this test cannot read as a direct call with one literal kind");
  assert.deepEqual(registered.sort(), ["airtrain", "ferry", "njt", "path", "railroad", "subway"], "the app registers a different set of station kinds; update state.js's witness with it");
  assert.deepEqual(listed, registered, "state.js's station witness and the app's registerStation calls name different kinds");
});

test("de-flake: the scan reads the whole tree, and every file lexes", () => {
  const names = files.map(({ name }) => name);
  assert.ok(names.includes(join("tests", "e2e", "fixtures", "api.js")), "the walk no longer reaches tests/e2e/fixtures/, so a helper there is unscanned");
  assert.ok(names.includes(join("tests", "specids.js")), "the walk no longer follows a spec's require out of tests/e2e (a11y.spec.js requires ../specids)");
  assert.ok(names.includes(join("tests", "e2e", "clock.spec.js")) && !names.includes(join("tests", "e2e", "clock.js")), "the walk skips clock.js, and only clock.js");
  for (const ext of ["js", "cjs", "mjs", "ts", "cts", "mts", "jsx", "cjsx", "mjsx", "tsx", "ctsx", "mtsx"]) {
    assert.ok(SOURCE.test(`x.spec.${ext}`), `the walk does not read .${ext}, which Playwright's default testMatch runs`);
  }
  for (const { name, text } of files) assert.doesNotThrow(() => lex(text), `${name} does not lex`);
});

test("de-flake: the other rules see every spelling they are there to catch", () => {
  // The clock scan has its table below; these are the walk's, the tracker rule's and the body pin's,
  // so none of them can go blind quietly either (the fourth round found them untested).
  const specs = {
    'const x = require("../specids");': ["../specids"],
    'const x = require ("../specids");': ["../specids"],
    'const p = require.resolve("./helper");': ["./helper"],
    'import { a } from "./mod.mjs";': ["./mod.mjs"],
    'import "./side.js";': ["./side.js"],
    "const m = await import(`./late.js`);": ["./late.js"],
    'const x = require("@playwright/test");': [],
  };
  for (const [text, want] of Object.entries(specs)) assert.deepEqual(relativeSpecs(text), want, `the walk reads "${text}" wrong`);
  const tracker = {
    "window.__fetchTracker.pending": true,
    'window["__fetchTracker"].pending': true,
    "window['\\x5f_fetchTracker'].pending": true,
    "window[/__fetchTracker/.source].pending": true,
    "Reflect.get(window, `__fetchTracker`)": true,
    "const tracker = (page) => page.evaluate(() => 1);": false,
  };
  for (const [text, want] of Object.entries(tracker)) assert.equal(readsTracker(text), want, `the tracker rule reads "${text}" wrong`);
  const reads = {
    "const routes = await res.json();": ["json"],
    "const r = res.body?.getReader?.();": ["getReader"],
    "const v = await Response.prototype.json.call(res);": ["json through call"],
    "const v = await Response.prototype.json?.call(res);": ["json through call"],
    "const v = await new Response(res.body).json();": ["json", "new Response"],
    "for await (const c of res.body) {}": ["for await"],
    'const v = await res["json"]();': ["computed json"],
    "res.body.pipeTo(sink);": ["pipeTo"],
    "const n = trains.values();": [],
    // The fifth round's: a regex's source and an escaped string as computed names, apply and bind, a
    // reader reached without a call, and a destructured one; a parameter's default is not a read.
    "const v = await res[/json/.source]();": ["computed json"],
    'const v = await res["\\x6ason"]();': ["computed json"],
    "const v = await Response.prototype.text.apply(res, []);": ["text through call"],
    "const f = res.json.bind(res);": ["json through call"],
    "const v = await Reflect.apply(Response.prototype.json, res, []);": ["json reached"],
    "const { json } = Response.prototype;": ["json destructured"],
    "const { blob: read } = Response.prototype;": ["blob destructured"],
    // The sixth round's: a nested, an array, a for-of and a parameter pattern, a renamed binding that
    // is not a reader's key, and an escaped identifier.
    "const { prototype: { json } } = Response; const v = await json.call(res);": ["json destructured"],
    "const [{ text }] = [Response.prototype];": ["text destructured"],
    "for (const { blob } of [Response.prototype]) blob.call(res);": ["blob destructured"],
    "const read = ({ json }) => json.call(res);": ["json destructured"],
    "function read({ arrayBuffer }) { return arrayBuffer.call(res); }": ["arrayBuffer destructured"],
    "const { a: json } = x;": [],
    "const v = await Response.prototype.j\\u0073on.call(res);": ["an escaped identifier"],
    "const r = res.body.\\u0067etReader();": ["an escaped identifier"],
    'function title({ text = "" } = {}) {}': [],
  };
  for (const [text, want] of Object.entries(reads)) assert.deepEqual(bodyReads(text), want, `the body pin reads "${text}" wrong`);
  // The allowlist's count of uses: a call site in code is one, and the same words in a string, a
  // template or a comment are not (the third round's rule, which the sixth found untested).
  const raw = {
    'await rawClock(page, "5").runFor(250);': ["5"],
    'await rawClock(page, "30a").fastForward(1_000);': ["30a"],
    "const s = 'rawClock(page, \"5\").runFor(250)';": [],
    'const t = `rawClock(page, "5").runFor(250)`;': [],
    '// rawClock(page, "5").runFor(250)': [],
  };
  for (const [text, want] of Object.entries(raw)) assert.deepEqual(rawIds(text), want, `the allowlist's count reads "${text}" wrong`);
});

test("de-flake: the scan sees every spelling it is there to catch", () => {
  const caught = {
    // The calls themselves.
    "await page.clock.runFor(15_000);": 2,
    "await page.clock.fastForward(310_000);": 2,
    "await p.clock.fastForward (2_000);": 2,
    "await page.clock.install({ time: new Date(fx.FROZEN_MS) });": 1,
    "await page.clock.pauseAt(new Date(fx.FROZEN_MS));": 1,
    "await page.clock.setFixedTime(new Date(fx.FROZEN_MS));": 1,
    "await page.clock.resume();": 1,
    "const c = page.clock; await c.install({ time: new Date(0) });": 1,
    // Aliases, destructuring, binding.
    "const c = page.clock; await c.runFor(1);": 2,
    "const { runFor } = page.clock;": 2,
    "const { clock: { runFor } } = page; await runFor.call(page.clock, 1);": 4,
    "const { clock } = page; const { fastForward } = clock; await fastForward.call(clock, 1);": 3,
    "const { context, clock } = page;": 1,
    "const run = page.clock.runFor; await run(5);": 2,
    "await page.clock.runFor.bind(page.clock)(5);": 3,
    "const cc = page.context().clock; await cc.setSystemTime(0);": 1,
    // The spellings the adversarial round walked past the first scan with.
    "await page.clock.runFor?.(15_000);": 2,
    "await page?.clock?.runFor(15_000);": 2,
    "await (page.clock.fastForward).call(page.clock, 310_000);": 3,
    "await (0, page.clock.fastForward).call(page.clock, 310_000);": 3,
    "await page.clock./**/runFor(1);": 2,
    'await page["clock"]["runFor"](5);': 2,
    "await Reflect.apply(Reflect.get(page.clock, `run${'For'}`), page.clock, [1]);": 2,
    "const s = `${await page.clock.runFor(1)}`;": 2,
    // The second round's: a regex holding an odd quote, `//` or `/*` hid the rest of its line (or
    // more), and an escaped identifier read as no name at all.
    'expect(x).toMatch(/fill="/); await page.clock.runFor(1);': 2,
    "if (/^[\"']|[\"']$/g.test(s)) await page.clock.runFor(1);": 2,
    "const r = /https?:\\/\\//; await page.clock.runFor(1);": 2,
    "const r = /^\\/*/;\nawait page.clock.runFor(1);\n/* c */": 2,
    "const r = /[/]/; await page.clock.runFor(1);": 2,
    "await page.\\u0063lock.run\\u0046or(1);": 2,
    // The third round's: a regex after a keyword or an if header was read as a division (a quote in
    // it hid the line, a `\/*` the lines after), a postfix ++ before a division was read as a regex,
    // and a string spelling a clock name with escapes read as no name at all.
    'function f(x) { return /"/.test(x); } await page.clock.runFor(1);': 2,
    "if (ok) /\\/*/.test(s);\nawait page.clock.runFor(1);": 2,
    // The call between two slashes, so reading either `/` as a regex would hide it.
    "const n = i++ / 2 + page.clock.runFor(1) / 3;": 2,
    "const r = f(x) / 2 + page.clock.runFor(1) / 3;": 2,
    "if /* why */ (ok) /\\/*/.test(s);\nawait page.clock.runFor(1);": 2,
    "await page['\\x63lock']['run\\u0046or'](1);": 2,
    "await page['cl\\ock'].pauseAt(0);": 1,
    // The fourth round's: a regex after a spread or a for await header, a regex whose source is a
    // clock name, and a string that spells one across a line continuation.
    'const s = [.../"/.exec(t)]; await page.clock.runFor(1);': 2,
    "for await (const x of y) /\\/*/.test(x);\nawait page.clock.runFor(1);": 2,
    "await page[/clock/.source].pauseAt(0);": 1,
    "await page['cl\\\nock'].pauseAt(0);": 1,
    // The fifth round's: a legacy octal escape, a CRLF line continuation, and a keyword-named member
    // before a division, which is a value and not a header.
    "await page['\\143lock'].pauseAt(0);": 1,
    "await page['cl\\\r\nock'].pauseAt(0);": 1,
    "const n = a.with(1) / 2 + page.clock.runFor(1) / 3;": 2,
    "const s = Symbol.for(k) / 2 + page.clock.runFor(1) / 3;": 2,
    // A division is not a regex: the call after it is read.
    "const n = a / b / c; await page.clock.runFor(1);": 2,
    "const n = (a) / 2; const m = x[0] / y; await page.clock.runFor(1);": 2,
    // rawClock anywhere but in its one form or a list of names.
    'const r = rawClock; await r(page, "K1d").runFor(1);': 2,
    'const c = rawClock(page, "K1d"); await c.runFor(1); await c.runFor(1);': 3,
    'await rawClock(page, "K1d").pauseAt(new Date(0));': 1,
    'const { rawClock: r } = require("./clock");': 1,
    // Not hits: the allowed form, the helpers, prose, a selector, a title, a local named clock.
    'await rawClock(page, "x").runFor(1);': 0,
    'await rawClock(page, "x").fastForward(1);': 0,
    "await advance(page, 15_000); await jump(page, 310_000);": 0,
    "await freeze(page, fx.FROZEN_MS); await fixTime(page, fx.FROZEN_MS);": 0,
    'const { advance, rawClock, freeze } = require("./clock");': 0,
    "// Tests move time forward explicitly with page.clock.runFor.": 0,
    "/* boot pauses the clock (page.clock.pauseAt), so a setTimeout inside the page never fires */": 0,
    'await expect(page.locator("#clock-time")).not.toHaveText("");': 0,
    'test("A5d. the map still glides, and the clock blinks", async () => {});': 0,
    'const clock = () => page.locator("#clock-time").textContent(); expect(await clock()).not.toBe("");': 0,
    "expect(clock.dot).toBe(\"none\");": 0,
    "const re = /page\\.clock\\.runFor/; expect(src).not.toMatch(re);": 0,
  };
  for (const [text, n] of Object.entries(caught)) {
    assert.equal(violations(text).length, n, `the scan reads "${text}" wrong: ${JSON.stringify(violations(text))}`);
  }
});
