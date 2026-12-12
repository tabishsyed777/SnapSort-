# Business model

**Status: not built.** Version 1 ships free-tier behaviour only. No payment
code, no accounts, no website, no licence server, and therefore no network
access of any kind.

## Plans

| | Free | Pro (one-time **$4.99–$9.99**) |
| --- | --- | --- |
| Organise (rename) screenshots | **50 most recent** | Unlimited |
| Search all indexed text | ✅ unlimited | ✅ |
| Undo | ✅ unlimited | ✅ |
| Auto-sort into folders by app/topic | — | ✅ (roadmap) |
| Cleanup rules: old / duplicate → Trash | — | ✅ (roadmap) |
| Export / backup index | — | ✅ (roadmap) |

What the free limit actually does today (implemented and tested):

* The **50 most recent** screenshots by capture time (filename timestamp →
  creation time → modification time) are renamed.
* Everything else is still OCR'd, indexed and searchable — it just keeps its
  original macOS name. The UI badges those results `kept original · Pro` and the
  header shows `Free plan 50/50 organised`.
* Nothing is ever deleted or hidden behind the limit, and the limit is a
  constant in `config.py` (`free_limit`), overridable with `--pro` for
  evaluation. There is no licence check.

## Why one-time pricing

SnapSort runs entirely on-device with no server, so there is no marginal cost
per user after download. A one-time payment matches the "buy it and own it"
promise and removes the need for accounts, licence tokens or a licence server —
which would otherwise be the only part of the product that phones home.

## Merchant of record (for a seller in India)

Both options below are merchant-of-record and can pay out to India; neither is
integrated yet.

* **Dodo Payments** — merchant of record, supports Indian sellers, handles GST
  on digital goods and international card acceptance.
* **Lemon Squeezy** — merchant of record (now part of Stripe), well-documented
  licence keys for desktop apps.

Design constraints for when payments are added (deliberately **not** in v1):

1. **Offline-first licence.** A signed licence file (Ed25519) stored in
   `Application Support` that the app validates locally, with a generous grace
   period. The app must remain fully functional with no network.
2. **No telemetry.** Validation failures are shown to the user, never reported.
3. **No dark patterns.** The free tier is genuinely useful; the Pro upsell is a
   single non-modal line in the UI, and "Not now" is remembered.
4. **Refunds** are handled by the merchant of record; the app never phones home to
   revoke anything.

## Roadmap after v1

1. **Folder sorting** (Pro): move to `Desktop/Shots/<App or Topic>/` using OCR
   text and frontmost-app metadata; renames stay as-is.
2. **Cleanup rules** (Pro): screenshots older than N days or exact duplicates are
   moved to the Trash with `NSFileManager.trashItem` (recoverable), never
   deleted; dry-run preview first.
3. **Grouping duplicates** in the search UI (already detected by content hash).
4. **Packaging**: a signed, notarised `.app` (py2app or Tauri shell) so users do
   not need a terminal; Sparkle/`appcast` for one-time-purchase updates.
