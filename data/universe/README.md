# ASX 300 composite universe

File: `asx300_composite.csv`. Built on 2026-12-27. All web sources were retrieved on 2026-12-27.

## What it contains

The file covers two groups:

- the current S&P/ASX 300 constituents
- every stock that was in the S&P/ASX 300 at any point from 2025-12-27 to 2026-12-27

| | Rows |
|---|---|
| Total rows (unique ASX codes) | **330** |
| `in_current_index = true` | **296** |
| ...of which `change_type = current` (in the index for the whole window) | 263 |
| ...of which `change_type = added` (joined during the window, or got a new code) | 33 |
| `in_current_index = false` (`change_type = removed`) | **34** |
| ...genuine index exits | 32 |
| ...code-change rows (same company, old ticker): `ASK` (now `SKG`) and `MFG` (now `BJY`) | 2 |

Columns are `asx_code, yahoo_symbol, company_name, in_current_index, change_type, change_effective_date, source_url, notes, industry`. `yahoo_symbol` is always `<CODE>.AX`.

## Industry

`industry` is the GICS industry group from ASX's official list
(https://www.asx.com.au/asx/research/ASXListedCompanies.csv, retrieved 2026-12-30), matched by code.
ASX had no group for 13 codes, because they were delisted, renamed or still marked "Class Pend".
Those were filled in by hand from each company's business, so they are not an official classification:

| Industry | Codes |
|---|---|
| Equity Real Estate Investment Trusts (REITs) | ASK, DGT, NSR |
| Software & Services | AXQ, QOR, RUL |
| Financial Services | IFL, MFG |
| Capital Goods | RWC |
| Food, Beverage & Tobacco | SGLLV |
| Materials | VAU |
| Media & Entertainment | OML |
| Transportation | QUB |

A stock added to the file needs an `industry` too, or the app cannot list it under one.

## Method

1. **Current list.** I took the current list from FNArena's "ASX300 companies list" (https://fnarena.com/index/ASX300/). The page has no "as at" date. Its HTML metadata `dateModified` is 2025-09-23, which only dates the page template. The rows themselves include the September 2026 rebalance and the Nov/Dec 2026 takeovers of VAU, RWC and OML, so the list is current to about mid-December 2026. The page lists **297** codes. I removed one of them:
   - **SDF (Steadfast)** comes off. S&P removed it effective 2026-12-23 after its takeover, but FNArena still lists it.

   That leaves 296 current names. The list is below the nominal 300 because S&P does not backfill the ASX 300 between semi-annual rebalances when a member is taken over.
2. **Membership history.** The Wayback Machine has 11 archived copies of the same FNArena page inside the window: 2025-12-29, 2026-01-01, 01-18, 02-01, 03-01, 04-01, 05-01, 05-13, 08-09, 10-07 and 10-20. I parsed each copy. Any code that appears in a copy or in today's list is in the universe. A copy from 2025-11-12 was used only to confirm names that left before the window.
3. **Reconciliation against S&P Dow Jones Indices announcements.** Every change between snapshots was matched to an S&P announcement or a corporate event:
   - **The March 2026 semi-annual rebalance** (effective 2026-03-23) made 16 S&P/ASX 300 additions and 9 removals. The snapshot change from 03-01 to 04-01 matches it exactly.
   - **The September 2026 semi-annual rebalance** (effective 2026-09-21) made 16 additions and 13 removals. The snapshot change from 08-09 to 10-07 matches it, apart from the off-cycle QUB removal.
   - **The quarterly reviews of December 2025** (effective 2025-12-22, just before the window), **June 2026** and **December 2026** had no S&P/ASX 300 section. The S&P/ASX 300 constituents are reviewed semi-annually. ASX 200 changes in those reviews moved names between the 200 and the 300 but not out of the 300.
   - **Off-cycle removals** were all takeovers or suspensions: IFL, NSR, QUB, VAU, RWC and SDF are confirmed by S&P notices. RUL, QOR, OML and CTD are inferred from the snapshots plus company or ASX news; see the gaps section.
4. **Change types.**
   - `added` means the name joined in the March or September 2026 rebalance, or is a new code (SKG, BJY, AXQ).
   - `current` means the name was a member for the whole window.
   - `removed` means the name is no longer a member. DTR and MEK were added in March 2026 and removed in September 2026, so they are `removed`.

No tickers were invented. Every code comes from FNArena's tables or an S&P announcement.

## Sources (retrieved 2026-12-27)

| Purpose | URL |
|---|---|
| Current list | https://fnarena.com/index/ASX300/ |
| History (Wayback copies of the same page) | `https://web.archive.org/web/<timestamp>/https://fnarena.com/index/ASX300/` (timestamps 20251229220356, 20260101010842, 20260118012630, 20260201005850, 20260301003323, 20260401040607, 20260501015026, 20260513185829, 20260809193416, 20261007023209, 20261020153904; plus 20251112012839 as the pre-window baseline) |
| Dec 2025 quarterly review (no ASX 300 changes) | https://announcements.asx.com.au/asxpdf/20251205/pdf/06t09xqk6b3y0h.pdf |
| Mar 2026 rebalance (ASX 300 changes) | https://files.marketindex.com.au/files/announcements/rebalance/2026-rebalance-march.pdf. This is a copy of S&P's 2026-03-06 release. The S&P-hosted PDF https://www.spglobal.com/spdji/en/documents/indexnews/announcements/20260306-1482258/1482258_20260306-quarta-200.pdf returned HTTP 403. |
| Mar 2026 All Ordinaries update (context only) | https://announcements.asx.com.au/asxpdf/20260310/pdf/06x8crc81mtrkl.pdf |
| Jun 2026 quarterly review (no ASX 300 section) | https://announcements.asx.com.au/asxpdf/20260605/pdf/070ck790lxncyr.pdf |
| Sep 2026 rebalance (ASX 300 changes) | https://announcements.asx.com.au/asxpdf/20260904/pdf/073rbz4q8nrckg.pdf |
| Dec 2026 quarterly review (no ASX 300 section) | https://announcements.asx.com.au/asxpdf/20261204/pdf/077h7yjldggg1d.pdf |
| IFL removal (effective 2026-04-20) | https://announcements.asx.com.au/asxpdf/20260413/pdf/06yfjh63294x5c.pdf |
| NSR removal (effective 2026-04-22) | https://announcements.asx.com.au/asxpdf/20260415/pdf/06yj7j7kfpn8xr.pdf |
| QUB removal (effective 2026-07-09) | https://announcements.asx.com.au/asxpdf/20260703/pdf/071ccfqn2cb6rk.pdf |
| VAU removal (effective 2026-11-18) | https://announcements.asx.com.au/asxpdf/20261111/pdf/076hctyr3shnj3.pdf |
| RWC removal (effective 2026-12-08) | https://announcements.asx.com.au/asxpdf/20261202/pdf/077d40j9ymzy00.pdf |
| SDF removal (effective 2026-12-23) | S&P PDF https://www.spglobal.com/spdji/en/documents/indexnews/announcements/20261218-1485966/1485966_20261218-sdf-200.pdf returned HTTP 403. Details come from https://kalkine.com.au/news/announcements/steadfast-group-to-be-removed-from-spasx-200-index-on-23-december-2026 |
| RUL, QOR, CTD, OML, ASK→SKG, MFG→BJY, AXQ context | Per-row `source_url` in the CSV: Baker McKenzie, ShareCafe, ASX Online notice, Kalkine, Motley Fool and ASX blog pages |
| S&P rebalance commentary (index review schedule) | https://www.spglobal.com/spdji/en/commentary/article/sp-asx-indices-rebalance-june-2026/ (seen via search results only) |

Sources I tried and could not use:

- **https://www.marketindex.com.au/asx-300**: returned HTTP 403 behind a Cloudflare challenge, both to WebFetch and to curl. Marketindex's ASX 300 page also ranks the top 300 by market cap, which is not the S&P index.
- **https://www.asx300list.com/**: stale. Its list is headed "28 April 2021" and includes ETFs. Rejected.
- **https://kalkine.com.au/indices/asx300**: returned HTTP 403.
- **S&P's own full constituent list**: needs registration.

## Known gaps and uncertainties

- **No authoritative S&P constituent file.** The current list relies on FNArena, a third party, cross-checked against S&P's change notices. FNArena lags S&P's off-cycle changes by weeks to months. For example, NSR was removed by S&P on 2026-04-22 but was still listed on 2026-05-13, and QUB was removed on 2026-07-09 but was still listed on 2026-08-09. A takeover removal in the last few weeks other than SDF could therefore still be marked current. The price download flags current members whose Yahoo data stops early (`stale_last_bar_for_current_member` in the download report).
- **Snapshot gaps.** No archived copies exist for 2026-05-13 → 08-09 or 2026-10-20 → 12-27. A stock added and removed entirely inside one of those gaps would be missed. That is unlikely for the ASX 300, because between rebalances S&P only adds IPO fast entries or spin-offs.
- **Effective dates not confirmed by an S&P notice:**
  - **RUL (RPMGlobal).** Taken over by Caterpillar and delisted on 2026-02-19.
  - **QOR (Qoria).** Taken over by Aura and delisted around 2026-07-20.
  - **OML (oOh!media).** Taken over by I Squared and delisted on 2026-12-11.
  - **CTD (Corporate Travel Management).** On a long-term suspension and dropped between 2026-05-13 and 2026-08-09. CTD is still ASX-listed.
  - **AXQ (Aura Consolidated Group).** It is on FNArena's current list, but I found no S&P notice confirming that it joined the S&P/ASX 300.
- **Code changes.** Both are the same company under a new ticker, so each appears twice:
  - `ASK` → `SKG`: Abacus Storage King became Storage King Group around 2026-07-06.
  - `MFG` → `BJY`: Magellan became Barrenjoey Group Limited after the 2026-10-22 AGM; the exact date is unverified.

  Treat each pair as one company. Yahoo may keep the full history under only one of the two codes.
- **Code reuse.** `CCL` is now Cuscal Limited, which joined in September 2026. The code used to belong to Coca-Cola Amatil, delisted in 2021. Any older Yahoo `CCL.AX` history would be a different company.
- **Earlier renames.** Several current members changed ASX code before the window: `ELV` was Sayona Mining `SYA`; `SGH` was Seven Group `SVW`; `DNL` was Incitec Pivot `IPL`; `AOV` was GUD `GUD`. The download confirmed Yahoo has the full 5-year history under the new code for all four.
- **What the download showed for the 2026 code changes.**
  - `SKG.AX` carries the full former `ASK` history from 2023-08-01. `ASK.AX` returns nothing.
  - For `MFG`/`BJY`, Yahoo returns only 1 bar under `MFG.AX` and history from 2026-11-03 under `BJY.AX`. Magellan's earlier history is not available from Yahoo under either code.

  See `../prices/download_report.json`.
- **Wrong secondary summaries.** Auto-generated InvestSMART summaries said EGH, IKE and QGL were removed from the S&P/ASX 300 in March 2026. The S&P release shows those were All Ordinaries removals only, so they are not in this universe.
- **Excluded because they left before the window.** IFM (Infomedia, delisted 2025-12-03) and MAC (MAC Copper) were on the November 2025 snapshot but had gone by 2025-12-29.
- **Total below 300.** FNArena's live list has 297 names, the 2026-04-01 copy had 301 and the 2026-10-07 copy had 299. S&P's own count may differ slightly from FNArena's at any date.
