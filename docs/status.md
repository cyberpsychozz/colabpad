# Status

What is not done, what is not verified, and open questions. How the system works is in
[`spec.md`](spec.md); keep both current. How to run and test: [`development.md`](development.md).
Test runs: [`reports/`](reports/).

## Not done

- Balance tuning beyond the spec's defaults: nothing was changed.
- Fuller landing copy (`/` exists in RU and EN, but is short).

## Not verified

- Content moderation accuracy with the real provider (§4b), including short and
  ambiguous drawings and RU/EN descriptions that mention prohibited subjects in
  a neutral context. Tests use scripted verdicts. If the VLM is unavailable, the
  ordinary manual chooser can animate an unverified drawing.

- Real-provider text-directed animation quality (§4a). The implementation uses scripted
  provider responses in server and two-client browser tests; these do not establish
  semantic accuracy, part identification quality or generation latency with real models.
  Generation now separates image-only part identification/preparation from text-only
  motion planning, with an author preview and saved stage results. Joint attachment
  and whole-stroke ownership remain geometric heuristics; continuous or overlapping
  lines can still be assigned incorrectly. Separate model calls may also increase
  real-provider latency. User logs confirmed timeouts in part identification and
  HTTP 400 from Gemini during motion planning, followed by exhaustion of the old
  shared time budget. Generated jobs now have a separate 90 s deadline and 30 s
  HTTP attempts; nontransient 4xx go directly to the fallback. The outgoing repeat
  schema uses an inclusive integer bound compatible with Gemini's documented subset.
  A user confirmed one successful real-provider "wave an arm" animation; this is
  not an accuracy/latency benchmark. New logs identify Gemini's remaining HTTP 400
  as "too many states for serving" caused by schema complexity. Gemini motion
  requests now omit nested array maxima from the wire schema while full server
  limits remain enforced; other providers retain the original schema. Actual Gemini
  acceptance after this compact-schema change still needs confirmation. A separate
  `parts/unsupported/cannot_satisfy` log is a refused job, not the successful job.
  Independent regressions also fixed silent expected-error
  logging and closed head outlines rejected when their stroke endpoints were far
  from the neck. Logs and saved `failure` identify the job, stage, part/field and reason.
  Generated-wheel preparation now uses explicit part kinds and whole-stroke
  elliptical ownership to avoid taking fragments of crossing body lines. Recognition
  of the new drawing-parts v2 kind field with real models still needs evaluation;
  wholly internal unrelated lines and shared wheel/body strokes remain ambiguous.
  Existing saved atlases retain the original extraction and are not regenerated.
  A later user log reported `prepare/ANIMATION_INVALID: invalid part geometry`,
  followed by success on a second submission. The old message cannot distinguish
  malformed model coordinates from strict floating-point boundary comparisons.
  Both have offline regressions: vision geometry now participates in the existing
  bounded provider retry/fallback loop, boundary checks tolerate only `1e-9`
  normalized roundoff, and errors name the part and offending field. Real-provider
  first-attempt reliability after this change remains unmeasured.
  The shipped OpenRouter config now includes the required generation limits; offline HTTP
  regression tests cover both ALIVE paths and description rejection before provider calls.
  Implementation verification: [`reports/generated-animation.md`](reports/generated-animation.md).
  2026-12-01: every stick figure failed. Production refused at the parts stage
  (`unsupported/cannot_satisfy` → ANIMATION_UNSUPPORTED) because `parts.md` v4 told
  the model to refuse when a limb box could not exclude body lines; v5 drops that rule
  and names stick figures as supported. Locally the parts were accepted, but arm boxes
  whose edge lay on the torso took fragments of it, and the right arm box took the
  bottom of the head, so preparation failed with "head: joint does not touch the body"
  (ANIMATION_INVALID). Parts that own a whole stroke now take no fragments. The recorded
  case is a regression test. Real-provider refusal rate with v5 is still unmeasured.
  Local logs also showed `classify ... invalid JSON at line 3, column 3`: replies cut
  off after the first property, the shape of a reply truncated at `max_tokens` (700 for
  classification), most likely by Gemini reasoning tokens. Truncated replies are now
  logged as such with token counts; whether to raise the classification limit or
  lower reasoning effort awaits those counts from a real run.

- A real Robokassa test shop ([`billing.md`](billing.md)): the link, ResultURL and recurring requests are checked against
  Robokassa's docs only (pytest with a mocked transport, and a browser scenario that stops
  before Robokassa's page), so §12.10's payment itself has not been walked. Three points the
  docs leave open and a test payment should settle:
  - the Receipt inside the signature: the docs say both "minified JSON" and "URL-encoded";
    we URL-encode it (their PHP example does). Error 29 on the payment page means this is wrong.
  - the signature of a recurring child charge is not spelled out; we sign it like the link.
  - recurring charges need Robokassa's approval for the shop, and the docs don't say whether
    they work in test mode. `billing.recurring` stays off until both are known.
- Robokassa **live mode** (`ROBOKASSA_MODE=live`, [`billing.md`](billing.md)): pytest checks the
  link, ResultURL and recurring request without `IsTest` and with the production passwords; a
  real payment in live mode, and its «Мой налог» receipt, have not been seen yet.
- Umami revenue (`plus-paid` on `/billing/return`): checked against a stub tracker in the
  browser scenario. Not yet seen in the real Umami Revenue report. A sale is missed when the
  buyer never comes back to the return page (closes Robokassa's tab), and counted twice when
  the same buyer returns in two browsers.
- Real SMTP delivery.
- Real РСЯ banners in the four slots (§12.15): the layout and the render calls are checked in
  the browser against a stub loader; whether block `R-A-20462150-1` fills a 216–300 px wide,
  ~300–400 px tall slot well (and whether РСЯ accepts one block shown four times with
  `pageNumber`) is seen only once `ads.enabled` is on with the real id.
- The adblock gate with a real ad blocker (§12.12): unit-tested; in the browser only "no
  blocker, empty fill, world opens" was seen.
- Driving with the on-screen stick (touch). §12.6 (a remote drives the car, the other player
  is told it is taken) has no browser scenario: it was dropped from `web/e2e/` because it
  failed often (B's click on the remote didn't take control within 10 s). The server side is
  covered by pytest.
- Ordinary type animation with real part boxes (legs, wheels) in the browser: the rig is unit-tested
  and its sheets were reviewed by eye, but in the browser only drawings typed through the
  manual grid (no parts, so they hop) were seen.
- §12.2/3/4/7 in a browser (behaviour over minutes): unit-tested per ● cell instead.
- Live cursors in private worlds (§12.18): seen in two desktop browsers. Not measured with many
  players at once (each move is a few SQLite reads and one emit per viewer), and on touch
  screens a cursor is only sent while a finger moves over the canvas.

- The legal pages (§9b) are written by an engineer from Robokassa's and Yandex's checklists,
  not by a lawyer. Worth a read before moderation, especially the refund terms (unused whole
  days, within 10 days) in `/offer` §4, which are a business decision.

- Drawing tools, eraser, undo and redo (spec §2, §12 scenarios 19 and 20): covered by server,
  unit and two-browser tests, and looked at by hand once in a single browser. Known gaps:
  - Strokes saved before schema 6 have no gesture: the eraser takes them one saved record
    at a time, so the far side of an old line across a chunk border stays.
  - The paint bucket can leave a one-pixel light seam between an outline and the fill,
    where the outline's anti-aliased edge falls outside the colour tolerance.
  - Undo history lives in the tab: a reload or another tab starts with an empty history.
    Ownership is the browser session, so ink can only be erased from the session that drew it.

## Open questions for the human

- **Deleted private worlds can't be restored.** Deleting only sets `canvas.deleted_at` (strokes
  stay, as they always do), but there is no undelete in the API or the UI; bringing one back is
  a manual database edit. Worth deciding whether owners should get a restore or a grace period.

- **Seller details are blank.** Create `config/legal.yaml` on the server from
  `config/legal.example.yaml` (full name, ИНН, support e-mail, phone; `docs/deploy.md` §9) before sending the site to Robokassa or РСЯ moderation; until then the
  footer shows no seller and the documents say «не указано».
- **Receipts for a self-employed seller.** The seller is self-employed (НПД), so receipts go to
  «Мой налог» through Robokassa's «Робочеки СМЗ», which has to be switched on in the shop.
  Robokassa builds that receipt from the `Receipt` item list, so `receipt.enabled` stays on;
  `sno` must stay empty (the tax systems it lists are for ИП/ООО). Not checked against a real
  shop yet.
- **Roskomnadzor notification.** The server is in Russia, and the privacy policy says so
  (152-FZ art. 18 p. 5). The operator still has to notify Roskomnadzor before processing
  personal data (pd.rkn.gov.ru), unless an exemption applies.
- **Auto-renewal.** The offer promises none. Turning `billing.recurring` on needs a new edition
  of `/offer` (consent to recurring charges, how to stop them) at the same time.
