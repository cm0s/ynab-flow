# Receipts, AI suggestions and split transactions

Three optional layers on top of the import pipeline. Each works without the
others, and the app stays fully usable with none of them configured.

## Split transactions

A split records one bank transaction under several categories, for example a
supermarket receipt with food and household items.

**Rules** (checked when saving, again at push time, and on AI output):

- At least two lines.
- Line amounts are integer milliunits and sum **exactly** to the bank amount.
- Every line has the same sign as the bank amount (no zero lines).
- Every category exists in the plan and is not deleted in YNAB.
- Transfers and card repayments cannot be split.

The bank amount, date, account and import identity never change.

**In the review table**, the split button (⑂) on a row opens the editor:

- Type amounts without a sign; the sign comes from the bank amount.
- The badge shows the amount still unassigned (or over-assigned), live.
- "Save split" stores the lines; "Clear split" returns the row to a single
  category. Suggested splits ("Use receipt split", "Use AI split") fill the
  editor and are saved only when you click Save.
- "Use receipt split" gives each line the category you or the AI chose for
  its receipt item (a row's own category or a deleted category is never
  used; those lines stay empty). Lines with the same category are merged into
  one, with the amounts added and the item names joined in the memo.
- When every item of the linked receipt has the same chosen category, a split
  would be pointless: "Use receipt category" is offered instead, in the split
  editor and in the receipt popover. It sets that category on the row (and
  clears any saved split lines); the row stays pending until you approve it.
- When the receipt leads to one category rather than a split (one item, or
  all items sharing one category), the receipt popover also offers "Add item
  to memo": it appends the item names (joined with ", ") to the row's memo
  after " · ", e.g. `WWW.OCHSNER-SPORT.CH, DIETIKON · Running shoes`, cut to
  YNAB's 200 characters. It is your memo edit; the category and status do
  not change, and the button is hidden once the memo contains the text.
- The receipt popover always stays on screen: it opens above its badge when
  there is more room there, is no taller than the visible space (its content
  scrolls), follows the badge when the table scrolls and closes when the badge
  scrolls out of view.

**Pushing**: a split row is sent as one YNAB transaction with
`category_id: null` and `subtransactions` (amount, category, optional memo and
payee), keeping its import ID and `approved: false`. If a line's category was
deleted in YNAB after saving, the row is blocked with a message naming the
category. A dry run validates splits and sends nothing. What was sent is kept
in `sent_splits_json`.

**API**

| Method | Path | Body / result |
|---|---|---|
| `PUT` | `/import-rows/{row_id}/splits` | `{"lines": [{"amount_milliunits": -62400, "category_id": "<local id>", "memo": "", "payee": "", "origin": "user"}]}` → the row; `422` with the reason when invalid |
| `DELETE` | `/import-rows/{row_id}/splits` | → the row without lines |

Rows in batch payloads carry their lines in `splits`.

## Receipts from Proton Mail Bridge

Receipts are read from the household's Proton mailboxes through
[Proton Mail Bridge](https://proton.me/mail/bridge) running on the same
computer as the backend. Access is strictly read-only:

- Folders are opened with `EXAMINE` and messages fetched with `BODY.PEEK[]`,
  so nothing is moved, deleted, flagged or marked as read.
- The IMAP connection refuses, before sending, any command outside
  `CAPABILITY, STARTTLS, LOGIN, EXAMINE, UID SEARCH, UID FETCH, LOGOUT, NOOP`.
- Passwords stay in `backend/.env`; they are never logged, returned by the
  API or sent to the AI.

### Setup (both accounts)

1. Install Proton Mail Bridge and sign in with **each** household account.
2. In Bridge, open each account's *IMAP/SMTP settings* and note the
   username and the **Bridge-generated password** (not the Proton password).
   The IMAP server is normally `127.0.0.1`, port `1143`, security STARTTLS.
3. Optional but recommended: export Bridge's TLS certificate (in Bridge's
   advanced settings; the exact menu name depends on the Bridge version) and
   set `BRIDGE_CERT_PATH` to the exported `cert.pem` file. Without it, the certificate is not verified, which is
   allowed only when Bridge runs on `127.0.0.1`/`localhost`.
4. Add to `backend/.env` (labels are free-form; they name the variables):

   ```dotenv
   BRIDGE_IMAP_HOST=127.0.0.1
   BRIDGE_IMAP_PORT=1143
   BRIDGE_CERT_PATH=/path/to/cert.pem
   BRIDGE_MAILBOXES=me,partner
   BRIDGE_ME_USER=me@proton.me
   BRIDGE_ME_PASSWORD=<bridge password>
   BRIDGE_PARTNER_USER=partner@proton.me
   BRIDGE_PARTNER_PASSWORD=<bridge password>
   BRIDGE_FOLDERS=INBOX
   ```

   `BRIDGE_FOLDERS` is a comma-separated list of folders or labels to read,
   for example `INBOX,Receipts` (Proton labels appear as `Labels/<name>`).
   `BRIDGE_FETCH_SINCE_DAYS` (default `60`) limits every fetch to messages
   that arrived in the last N days, so the first fetch of a large mailbox
   does not download years of mail (and, with AI on, send every old receipt
   to Claude). `0` removes the limit.
5. Restart the backend and use **Settings → Receipts from Proton Mail →
   Fetch receipts**. The section shows each mailbox's last fetch and any
   error in plain terms (Bridge not running, login rejected, unknown folder).

### What a fetch does

- Each mailbox folder keeps a cursor; only messages newer than the last one
  read, and that arrived within `BRIDGE_FETCH_SINCE_DAYS`, are fetched.
  Messages older than the window are skipped for good unless you raise the
  window and the folder's cursor is reset. If Bridge resets a folder (UIDVALIDITY change), it is
  read again without creating duplicates.
- A receipt is identified by its content, so the same receipt in both
  mailboxes is stored once with both sources. The mailbox does not imply who
  the purchase was for or which account paid.
- A local check reads plain text, HTML and PDF text layers. Messages without
  receipt markers and amounts (newsletters) are skipped and cost nothing.
- With AI on, receipt candidates are read by `AI_EXTRACTION_MODEL` (the PDF
  itself is sent only when it has no text layer). A receipt whose AI total
  disagrees with the locally read total is marked *needs a check*. Without
  AI, receipts keep the locally read total, date, currency and reference.
- Only extracted fields and a bounded text excerpt (8 KB) are stored, in the
  local database. Full messages are not stored.

### API

| Method | Path | Result |
|---|---|---|
| `GET` | `/features` | `{receipts: {enabled, reason}, ai: {enabled, reason, model}}`; never secret values |
| `GET` | `/receipts/status` | per mailbox and folder: last fetch and error; receipt counts by status |
| `POST` | `/receipts/fetch` | counts of messages read, new receipts, duplicates and non-receipts; `409` when not configured or already running |

## Receipt matching

After every receipt fetch and every upload, receipts are matched to the
unpushed rows of the active import (transfers and repayments excluded, within
±30 days). Each pair is scored:

| Signal | Weight | Rule |
|---|---|---|
| Amount | 0.45 | Exact bank amount, or the Swisscard foreign amount in the receipt currency; 0.25 within 2% for another currency without a foreign amount; 0.30 when a subset of the receipt's items sums exactly to the row (partial shipment) |
| Date | 0.25 | Full weight when the row posts 1 day before to 3 days after the purchase, decreasing to 0 at 10 days |
| Merchant | 0.25 | At least half of the receipt merchant's words appear in the bank text or Swisscard merchant |
| Card | 0.05 | The receipt mentions the row's last four card digits |

- **Linked automatically** only at ≥ 0.75 and when the pair is the unique
  mutual best (no other row ≥ 0.6 for the receipt, no other receipt ≥ 0.6 for
  the row). Pairs ≥ 0.45 are shown as candidates.
- Refunds match only inflows, purchases only outflows. Shipping and payment
  notices with the same reference attach as supporting evidence to a linked
  purchase.
- The receipt badge (🧾) on a row opens the details: items, match signals and
  Link / Unlink / Not this purchase. One receipt can be linked to several rows
  (partial shipments); your decisions are kept when matching runs again.
- **Receipts never change bank values**: amount, date, account, transfer
  routing, import ID and reconciliation state stay as imported. When a
  receipt total differs from the bank amount (discount, fee), "Use receipt
  split" puts the difference into the largest item so the lines still add up.
  The same happens for a rounding gap of at most 0.05 (for example Swiss
  5-centime rounding: receipt 63.52, bank -63.50) when the items or the total
  are that close to the bank amount and the currencies match. The adjusted
  line's memo says "incl. difference to bank amount". Larger gaps get no
  suggestion unless the items fit exactly.

`POST /import-rows/{row_id}/receipts` with `{"receipt_id": "…", "action": "link" | "unlink" | "reject"}`
returns the row; rows carry their receipt evidence in `receipts`. Each primary receipt view carries
`split_suggestion` (lines with `amount_milliunits`, `category_id`, `memo`,
`origin: "receipt"`), `category_suggestion` (`{category_id, category_name}`
when all items share one chosen category, else `null`), `memo_suggestion`
(the item names for "Add item to memo" when the linked receipt leads to one
category rather than a split, else `null`) and `can_categorize_items` (AI is
on and an item has no category of yours: the popover then offers
"Categorize with AI"). The receipt detail carries its own
`can_categorize_items`: an item is uncategorized or was categorized by AI.

## Reviewing and correcting receipts

The **Receipts** page (receipt icon in the header) lists every stored receipt
and every message the fetch skipped as *not a receipt*, newest first.

**Filters:**
- status (*read*, *needs a check*, *waiting for AI*, *not a receipt*)
- kind (purchase, refund, shipping, payment)
- linked or unlinked
- mailbox
- date range
- a search over merchant, subject, sender and reference

Receipts with the same merchant, total and currency within 3 days are marked
as *possible duplicates* (for example an order confirmation and its invoice).
Nothing is excluded automatically.

**The detail of a receipt shows:**
- the fields and items in use, and the values originally extracted
- for *needs a check*, the AI total next to the total read from the email or PDF
- the subject, sender, the mailbox label and folder of each copy, the stored
  text excerpt, how it was read, and any error
- the rows it is linked to or proposed for, with their match signals

**Corrections:**
- **Fields:** merchant, date (`YYYY-MM-DD`), total and item amounts (positive,
  in the receipt currency), currency (three letters), kind, reference and items
  can be edited.
- **Your values win:** a corrected field is marked as yours. No later fetch,
  copy of the same message or AI re-read changes it; fields you did not
  correct are still updated. *Reset* returns a field to its extracted value.
- **Re-matching:** after a change to merchant, date, total, currency or kind,
  the receipt is matched again against the active import. Pairings you linked
  or rejected stay as you decided.
- **Exclude from spending** keeps the receipt and its links but leaves it out
  of spending (for a duplicate confirmation, for example).

**Receipt or not:**
- *Not a receipt* is kept across fetches.
- *This is a receipt* on a skipped message reads that message again from
  Bridge, read-only (`EXAMINE` and `UID FETCH … BODY.PEEK[]`), because only
  its subject and sender were stored. If Bridge renumbered the folder, the
  message is found again by its Message-ID (`UID SEARCH HEADER Message-ID`).
  The local receipt check is skipped, and the message is read like a fetched
  receipt (with AI when it is on).
- If Bridge is not running, the decision is kept, the receipt waits with the
  reason shown, and the button can be used again later.

**Read again with AI** re-reads one receipt from the mailbox (PDFs
included), or from its stored excerpt when Bridge cannot provide it.
- The estimated cost is shown first, and the request counts against
  `AI_MONTHLY_BUDGET_USD`.
- A refused or failed request, or a reached budget, leaves the receipt as it
  was and shows the reason.
- Your corrected fields are kept, as above.

**Read many receipts with AI** (for example everything *waiting for AI*
after a fetch with AI off or over budget):
- **Select:** tick receipts in the list, tick the header box for the page, or
  choose *Select all N matching* to take every receipt matching the current
  filters, across pages. Changing a filter clears an all-matching selection.
- **Estimate:** *Read N with AI* shows the number of receipts, the
  receipt-reading model, the estimated cost at that model's price and the
  budget left; nothing is sent until you confirm. Messages marked *not a
  receipt* in the selection are left out and counted.
- **Run:** one background run at a time, and never alongside *Fetch
  receipts*. Each mailbox is read over one Bridge connection (stored excerpt
  when Bridge cannot provide a message), up to `AI_MAX_CONCURRENCY` requests
  run in parallel, and each receipt is saved and matched again as soon as its
  answer arrives. Your corrected fields are kept.
- **Progress:** read, failed and remaining counts, also after a reload. The
  summary names each failed receipt with the reason; failed receipts are left
  as they were.
- **Stop and budget:** *Stop* sends no new request; answers already requested
  are still stored. When the monthly budget is reached the run stops sending
  and reports how many were not read. A run that reports no progress for 10
  minutes (for example after a server restart) is marked interrupted; what it
  read is kept.

**Links to rows already in YNAB:** from a receipt, *Find rows* lists rows of
any import within ±30 days, including rows already pushed, scored like
automatic matching. Linking a pushed row only records evidence for review and
spending: the row, its YNAB transaction and its reconciliation state do not
change. Automatic links are still made only to rows not yet pushed.

### API

| Method | Path | Body / result |
|---|---|---|
| `GET` | `/receipts` | `status`, `kind`, `linked`, `mailbox`, `q`, `from`, `to`, `page`, `page_size` → `{total, page, page_size, receipts}` |
| `GET` | `/receipts/{id}` | Detail: fields, `user_fields`, `extracted`, `items` (with category and source), `sources`, `text_excerpt`, `matches` |
| `PATCH` | `/receipts/{id}` | `{"fields": {...}, "reset": ["merchant"], "excluded": true}` → detail; `422` with the reason when a value is invalid (nothing is changed) |
| `POST` | `/receipts/{id}/classify` | `{"as": "receipt" \| "not_receipt"}` → detail plus `note` (why a rescue is waiting) |
| `POST` | `/receipts/{id}/reread` | `{"estimate_only": true}` → `{requests, estimate_usd, spent_usd, budget_usd, remaining_usd}`; otherwise the detail, `409` (budget or AI off), `502` (AI failed), `503` (message unavailable) |
| `POST` | `/receipts/reread-jobs` | `{"receipt_ids": [...]}` or `{"filter": {status, kind, linked, mailbox, q, from, to}}`, optional `"estimate_only": true` → `{requests, left_out, model, price_known, estimate_usd, spent_usd, budget_usd, remaining_usd}`; otherwise `202` with the run; `409` (AI off, a run or a fetch is active), `422` (no selection) |
| `GET` | `/receipts/reread-jobs/current` | `{"job": …}`: the latest run (`status` running \| stopping \| success \| stopped \| error, `total`, `done`, `failed`, `remaining`, `left_out`, `budget_reached`, `model`, `message`, `errors: [{receipt_id, label, reason}]`) or `null` |
| `GET` | `/receipts/reread-jobs/{job_id}` | One run |
| `POST` | `/receipts/reread-jobs/{job_id}/stop` | Stops a running run (status `stopping`, then `stopped`) |
| `GET` | `/receipts/{id}/candidates` | Rows from any import, scored, with `in_ynab` |
| `POST` | `/receipts/{id}/links` | `{"row_id": "…", "action": "link" \| "unlink" \| "reject"}` → detail |

Detail and list responses name mailboxes by their label (`me`, `partner`),
never by username, and never contain passwords or the API key.

## Spending analysis

The **Spending** tab of the Receipts page shows what purchases contained,
from receipt items, for a date range.
- **Grouping:** by category, merchant or item, with a total per month.
- **Search:** finds items and merchants by name, across all merchants.
- **Drill-down:** every figure opens the items and receipts behind it.
- Nothing is sent anywhere to build a report: it is computed from the local
  database.

### Item categories

Each item takes the first category available:

1. **your choice** (pick it on the item; nothing later changes it)
2. **split line**: the linked row's split line for that item (same
   description, or one line per item in the same order and amounts)
3. **row**: the linked row's single category, only when you stand behind
   it: the row is already in YNAB (the category it was pushed with), you set
   or changed its category, or the row is accepted (by you, or auto-approved
   at confidence ≥ 0.95). An unreviewed prediction on a pending or ignored row
   is not used, so those items stay uncategorized, in reports too, until you
   approve the row or categorize the items
4. **AI**: only after *Categorize items*
5. otherwise *Uncategorized*

The source is shown next to every item. If a category was deleted in YNAB,
the item is shown as uncategorized with a note naming it.

**Categorize items** asks Claude for the uncategorized items of the receipts
in view:
- **Before:** the number of requests and their estimated cost are shown first.
- **Requests:** one per receipt, containing the merchant, date, the
  uncategorized items and the linked bank text. The subject, sender and email
  text are not sent.
- **Checks:** answers are checked against the budget's live categories; an
  unknown category leaves the item uncategorized with the reason. Items with
  your, a split or a trusted row category are never sent or changed.
- **Cost:** requests are recorded as `categorize_items`, run on the "Item
  categories" model, and count against `AI_MONTHLY_BUDGET_USD`.

**Categorize with AI** does the same for one receipt, where the items are in
view:
- **Where:** in the receipt details (Items header), and in the 🧾 popover of
  a transaction for its linked receipt. It is offered only when AI is on and,
  in the details, an item is uncategorized or was categorized by AI; in the
  popover, an item has no category of yours, even when you already set,
  accepted or split the transaction.
- **What:** one request with the uncategorized items and, unlike the bulk
  action, the AI-categorized ones too, so asking again can improve them. From
  a transaction, the items its category or split lines cover are sent too:
  the AI's answers are stored on the items and only feed "Use receipt
  category" / "Use receipt split"; the items keep counting under the row's
  category or split lines until you apply one. Your item choices are never
  sent or changed.
- **Before:** the estimated cost and the budget left are shown first.
- **After:** the details refresh; from a transaction, the popover refreshes
  too, so "Use receipt category" or "Use receipt split" can take the new
  item categories at once. The transaction's own category and status do not
  change until you apply one.

### What is counted

- **Counted:** purchase receipts. Refunds are subtracted.
- **Not counted:** shipping and payment notices, messages marked *not a
  receipt*, and receipts excluded from spending.
- **Currency:** amounts are in the budget currency.
  - A receipt linked to bank rows is counted at the bank amount: its items
    are scaled so they add up exactly to it, which also converts foreign
    receipts.
  - An unlinked receipt in the budget currency is counted at its own total.
  - An unlinked receipt in another currency is listed under *not counted*
    with the reason; there is no exchange-rate conversion.
- **Fees and discounts:** when the items do not add up to the receipt total,
  the difference appears as *Other (fees, discounts)*. Items read without
  prices share the amount equally and keep their categories. A receipt
  without items counts as one line named after the merchant.
- **Rounding:** all amounts are integer milliunits; scaled lines always sum
  to the counted amount.
- **The report also shows** the share of spending that is uncategorized and
  the receipts that could not be counted.

### API

| Method | Path | Body / result |
|---|---|---|
| `GET` | `/spending` | `plan_id`, `from`, `to`, `group` (`category` \| `merchant` \| `item`), `q` → `{currency, months, total_milliunits, uncategorized_milliunits, uncategorized_share, receipts_counted, uncounted, uncategorized_receipt_ids, groups}`; each group has `label`, `total_milliunits`, `months` and its `lines` |
| `PUT` | `/receipts/{id}/items/{index}/category` | `{"category_id": "c2"}`, or `null` to clear your choice → receipt detail |
| `POST` | `/receipts/categorize-items` | `{"receipt_ids": [...], "plan_id": "…", "estimate_only": true}` → estimate; without `estimate_only` → `{receipts, items_filled, failed, budget_reached, errors}` |
| `POST` | `/receipts/{id}/categorize-items` | `{"plan_id": "…", "estimate_only": true}` → estimate (`requests` 0 or 1, `model`); without `estimate_only` → receipt detail plus `items_filled`; with `"row_id"` also `row`, that transaction refreshed (its plan is used when `plan_id` is absent); `409` AI off or budget reached, `502` AI failed, `422` nothing to categorize |

## AI suggestions (Claude)

AI is **off** until an API key is entered in Settings → AI suggestions or
`ANTHROPIC_API_KEY` is set in `backend/.env`:

| Variable | Default | Meaning |
|---|---|---|
| `ANTHROPIC_API_KEY` | – | Turns AI on (a key saved in the app wins) |
| `AI_MODEL` | `claude-sonnet-5-5` | Model for categorization (a model chosen in the app wins) |
| `AI_EXTRACTION_MODEL` | `AI_MODEL` | Model for reading receipts (a model chosen in the app wins) |
| `AI_ITEMS_MODEL` | `claude-sonnet-5-5` | Model for categorizing receipt items; `same` uses `AI_MODEL` (a model chosen in the app wins) |
| `AI_MONTHLY_BUDGET_USD` | `10` | Hard monthly cap |
| `AI_MAX_CONCURRENCY` | `4` | Parallel requests during "Ask AI" and bulk receipt reading |
| `SETTINGS_ENCRYPTION_KEY` | – | Encrypts a key saved in the app; needed to save one |

### Key and models in the app

Settings → AI suggestions can save, replace or remove the API key and choose
the models without a restart; they apply to the next request.

- **Key:** checked with Anthropic's Models API (no tokens used) before it is
  stored, then stored encrypted with `SETTINGS_ENCRYPTION_KEY` (a Fernet key:
  `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`).
  The API only reports whether a key is set, its last four characters and
  where it comes from (app or `backend/.env`). Removing the saved key falls
  back to `ANTHROPIC_API_KEY`. If the encryption secret changes, the saved key
  is ignored and Settings asks for it again.
- **Models:** pick a known model (with its price and the estimated cost per
  receipt reading, per suggestion and per receipt's item categories) or enter
  a model ID; an unknown ID is checked with Anthropic when a key is set.
  Receipt reading follows the suggestions model unless it has its own. Item
  categories ("Item categories" picker) use Claude Sonnet 5.5 by default,
  since choosing a household category from a product name is a judgment call
  and costs only about half a cent per receipt; "Same as suggestions" is also
  available. A value removed in the app falls back to `backend/.env`, then to
  the default.

### What it does

"Ask AI (n rows, ≈ $x)" in the review header asks for a payee, a category and
optionally split lines for each row that is **not** already settled by your
edits, a rule or confident history (≥ 0.95). Each request contains only:

- the row's bank evidence (date, amount, currency, bank text, account and
  Swisscard merchant fields; no card number),
- the linked receipt's merchant, kind, date, total and items (not the email),
- the plan's live categories by ID, and the household rules as sentences,
- up to 8 similar past transactions (trusted history only).

Bank and receipt text is marked as untrusted data, never instructions. The
answer is structured output and is validated by the server: unknown category
IDs, splits that do not add up exactly or lack a payee are rejected and
recorded as *AI invalid*; the row is left as it was. The AI cannot write to
YNAB, change bank values, route transfers or link receipts.

### Precedence

Each target (payee, category) takes the highest-ranked suggestion:

1. your edit
2. rule
3. history ≥ 0.95
4. AI backed by a linked receipt
5. other history
6. AI without receipt evidence
7. ML
8. unclassified

Replaced suggestions stay visible as alternatives in the source and
confidence tooltips. AI-filled targets show the ✨ AI source with confidence
0.80 / 0.65 / 0.50 for low / medium / high uncertainty. This is not measured
accuracy, it is always below auto-acceptance, and AI-suggested rows stay
**pending** until you accept them. A suggested split is offered as "Use AI
split" in the split editor and saved only when you click Save. Reclassify and
Ask AI apply the same merge, so their order does not matter.

### Cost controls

- Every request (categorization and receipt reading) records its tokens and
  estimated cost; Settings → AI suggestions shows this month's spend.
- Before each request the month-to-date cost plus an estimate is checked
  against `AI_MONTHLY_BUDGET_USD`; once reached, requests stop with a message
  (rows show *AI budget reached*; receipts wait for a later fetch or a bulk
  read from the Receipts page).
- AI runs only when you click "Ask AI", "Fetch receipts" or a "Read with AI"
  action on the Receipts page; newsletters and
  other non-receipts are filtered locally first.
- The stable part of each request (instructions, categories, rules) is
  marked for prompt caching.
- Estimates are priced for the model that will run: the average tokens of
  the last 50 successful requests of the same kind (any model) at the chosen
  model's prices, so switching models changes the estimate at once. Before
  any request is recorded, 3,000 input and 600 output tokens are assumed. A
  model without a known price is estimated at Opus 5.5 prices.
- Prices used (USD per million tokens, input / output / cache read): Sonnet
  5.5 $2 / $10 / $0.20, Opus 5.5 $4 / $20 / $0.20, Haiku 5.5 $0.10 / $0.50 /
  $0.01.

### Refusals

Requests use Anthropic's server-side refusal fallback (`fallbacks: "default"`,
beta `server-side-fallback-2026-07-01`) where the model supports it: if Claude
declines on safety grounds, Anthropic retries on another model. A request that
is still declined is recorded as *AI declined* and changes nothing.

### Privacy

Receipts and mailbox data stay in the local database. Only the fields listed
above are sent to Anthropic, and only when you ask. Mailbox passwords and the
API key are never sent, logged or returned by the API.

### API

| Method | Path | Result |
|---|---|---|
| `POST` | `/import-batches/{batch_id}/ai-suggest` | Optional `{"row_ids": [...]}`; counts per outcome, month usage, and the batch rows |
| `POST` | `/import-rows/{row_id}/ai-suggest` | One row; `409` when it is already settled |
| `GET` | `/ai/usage` | Month-to-date spend, budget, requests per purpose, estimate per request priced for the chosen models |
| `GET` | `/settings/ai` | Key status (`set`, `last4`, `source`, `state`), models and their source, known models with prices and estimates, encryption availability |
| `PUT` | `/settings/ai/key` | `{"api_key": "…"}`; `422` rejected key, `503` Anthropic unreachable, `409` no `SETTINGS_ENCRYPTION_KEY` |
| `DELETE` | `/settings/ai/key` | Removes the saved key (`backend/.env` applies again) |
| `PUT` | `/settings/ai/models` | `{"ai_model": "…" \| null, "ai_extraction_model": "…" \| null}`; null falls back; `422` unknown model |

Rows carry the stored AI result in `ai` and replaced suggestions in
`alternatives`.
