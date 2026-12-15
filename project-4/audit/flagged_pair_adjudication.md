# Phase 2 — Adjudication of All 52 Flagged Audit Pairs

- **Generated:** `2026-12-14T22:21:55Z`
- **Baseline Flagged Pairs Adjudicated:** `52 / 52` (including restored truncated `AUDIT ID 562` and `AUDIT ID 563`)
- **Map Repairs Applied:** removed `49` spurious/redundant edges, added `43` verified replacements, moved `7` sunset/obsolete provisions to `old_only`.

## Outcome Summary
| Adjudication Outcome | Count |
|---|---:|
| `Confirmed unchanged` | 31 |
| `Confirmed with corrected reference` | 10 |
| `Replaced with better-supported correspondence` | 5 |
| `Reclassified as old-only with evidence` | 2 |
| `Incorrect mapping removed` | 2 |
| `Confirmed after numerical normalization` | 2 |

## Traceable Adjudication Ledger (`ANOM_0001`–`ANOM_0052`)

### ANOM_0001 — Audit #61: `Replaced with better-supported correspondence`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.39)`
- **Prior Pair (`merged`):** `2` <-> `115A(1)(a)(iii)(A)`
- **Final Disposition:** `207(1) [Table: Sl. No. 1]` <-> `115A(1)(a)(iii)(A)` (`moved`)
- **Verified Statutory Reasoning:** Prior Pass C cluster subsumption misassigned 1961 s. 115A(1)(a)(iii)(A) (20% tax rate on non-resident dividend income) to 2025 s. 2 ('Definitions'). Verified statutory counterpart is 2025 s. 207(1) Table Sl. No. 1 ('1. Dividend [other than dividends specified against serial number 2] — 20%').

### ANOM_0002 — Audit #63: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.30)`
- **Prior Pair (`partly`):** `2` <-> `115ACA`
- **Final Disposition:** `2` <-> `115ACA` (`partly`)
- **Verified Statutory Reasoning:** Verified against CBDT API id=17690990 and child pairs 2(61) <-> 115ACA Explanation (ca) ('International Financial Services Centre') & 2(68) <-> 115ACA(1)(b)(ii). Top-level container flags only occurred because prior audit clipped s. 2 children after index 8.

### ANOM_0003 — Audit #67: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.33)`
- **Prior Pair (`partly`):** `2` <-> `115AB`
- **Final Disposition:** `2` <-> `115AB` (`partly`)
- **Verified Statutory Reasoning:** Verified against CBDT API id=17690984 and 6 child pairs mapping 115AB Explanation definitions into 2025 s. 2(47) ('foreign currency') & 2(101)(b)(ii). Substantive Offshore Fund tax rates map separately to 2025 s. 208.

### ANOM_0004 — Audit #68: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.40)`
- **Prior Pair (`partly`):** `2` <-> `269ST`
- **Final Disposition:** `2` <-> `269ST` (`partly`)
- **Verified Statutory Reasoning:** Verified against CBDT API id=17692038 and child pairs 269ST Explanation (a)/(b) ('person', 'specified date' / 2(71), 2(98)). Substantive cash-transaction prohibition maps to 2025 s. 188 / s. 452.

### ANOM_0005 — Audit #69: `Replaced with better-supported correspondence`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.30)`
- **Prior Pair (`merged`):** `2(68)` <-> `115AB(1)(b)(ii)`
- **Final Disposition:** `208(1) [Table: Sl. No. 2]` <-> `115AB(1)(b)(ii)` (`moved`)
- **Verified Statutory Reasoning:** 1961 s. 115AB(1)(b)(ii) computes income-tax on long-term capital gains from Offshore Fund units; pairing it with 2025 s. 2(68) (definition of 'long-term capital gain', already mapped to 2(29B)) was wrong. Re-anchored to 2025 s. 208(1) Table Sl. No. 2 ('Long-term capital gains arising from transfer of units — 12.5%').

### ANOM_0006 — Audit #71: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.30)`
- **Prior Pair (`partly`):** `2` <-> `281B`
- **Final Disposition:** `2` <-> `281B` (`partly`)
- **Verified Statutory Reasoning:** Verified against CBDT API id=17692250 and child pair 2(98) <-> 281B Explanation ('fair market value' / scheduled bank reference centralization). Substantive provisional attachment maps to 2025 s. 418.

### ANOM_0007 — Audit #79: `Replaced with better-supported correspondence`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `low_ngram_overlap(c4=0.16,j4=0.02)`
- **Prior Pair (`partly`):** `2(77)` <-> `80C(4)(a)`
- **Final Disposition:** `Schedule XV(1)(e)(ii)` <-> `80C(4)(a)` (`split`)
- **Verified Statutory Reasoning:** False match caused by 'Hindu undivided family' lexical overlap in child 2(77)(b) <-> 80C(4)(a)(i). 2025 s. 2(77) defines 'person' (= 1961 s. 2(31)), whereas 1961 s. 80C(4)(a) specifies eligible life-insurance/annuity beneficiaries governed in 2025 Schedule XV para. 1(e)(ii), 1(j)(ii) & 1(k)(ii). Removed spurious s. 2(77) link.

### ANOM_0008 — Audit #88: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.30)`
- **Prior Pair (`partly`):** `2` <-> `80C`
- **Final Disposition:** `2` <-> `80C` (`partly`)
- **Verified Statutory Reasoning:** Verified against CBDT API id=17690748 and child link 2(23)(b) <-> 80C(2)(xvii)(b) ('child' / definition centralization into s. 2; substantive 80C provisions map to s. 123 & Schedule XV).

### ANOM_0009 — Audit #105: `Confirmed with corrected reference`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `low_ngram_overlap(c4=0.03,j4=0.01)`
- **Prior Pair (`partly`):** `Schedule VI` <-> `10(15)(h)(i) [Explanation (Unnumbered 4)]`
- **Final Disposition:** `Schedule VI [Note 7]` <-> `10(15)(h)(i) [Explanation (Unnumbered 4)]` (`split`)
- **Verified Statutory Reasoning:** The unnumbered Explanation attached in 1961 after s. 10(15)(ix) defines 'International Financial Services Centre' (SEZ Act s. 2(q)) and 'unit' (SEZ Act s. 2(zc)). Re-anchored from broad Schedule VI container to exact Schedule VI Note 7 ('Unit' = SEZ Act s. 2(zc)) and 2025 s. 2(61) ('International Financial Services Centre').

### ANOM_0010 — Audit #130: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `low_ngram_overlap(c4=0.02,j4=0.01)`
- **Prior Pair (`partly`):** `31(1)` <-> `36(1)(viia)`
- **Final Disposition:** `31(1)` <-> `36(1)(viia)` (`partly`)
- **Verified Statutory Reasoning:** Prior audit lookup shadowed ITA2025/S31/SS1 with its empty TABLE1 header node. Full container text plus 24 child pairs verify 2025 s. 31(1) Table (Sl. Nos. 1–2) directly re-enacts 1961 s. 36(1)(viia) bad-debt provision.

### ANOM_0011 — Audit #143: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `low_ngram_overlap(c4=0.17,j4=0.06)`
- **Prior Pair (`partly`):** `Schedule X(3)(2)(b)` <-> `33ABA(4)`
- **Final Disposition:** `Schedule X(3)(2)(b)` <-> `33ABA(4)` (`partly`)
- **Verified Statutory Reasoning:** 2025 Schedule X para. 3(2)(b) defines 'specified article or thing' using items (i)–(iv) (office premises plant, office appliances excluding computers, 100%-deductible plant, Eleventh/Thirteenth Schedule items), directly matching 1961 s. 33ABA(4)(a)–(d); child items already map verbatim.

### ANOM_0012 — Audit #162: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.42)`
- **Prior Pair (`split`):** `470` <-> `271DA(1) [Proviso]`
- **Final Disposition:** `470` <-> `271DA(1) [Proviso]` (`split`)
- **Verified Statutory Reasoning:** 2025 s. 470 consolidates the general reasonable-cause penalty immunity clause from multiple 1961 sections (including s. 271DA(1) Proviso and s. 273B); substantive s. 271DA maps to s. 452.

### ANOM_0013 — Audit #176: `Reclassified as old-only with evidence`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.33)`
- **Prior Pair (`merged`):** `262(7)(a)` <-> `139A(5A) [Proviso]`
- **Final Disposition:** `old_only`: `139A(5A) [Proviso]`
- **Verified Statutory Reasoning:** 1961 s. 139A(5A) Second Proviso mandated quoting the General Index Register (GIR) Number pending PAN allotment; GIR number fallback is obsolete and omitted in 2025 s. 262. 2025 s. 262(7)(a) instead replaces it with Aadhaar-in-lieu from 1961 s. 139A(5E)(a) (already mapped).

### ANOM_0014 — Audit #189: `Replaced with better-supported correspondence`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.33)`
- **Prior Pair (`merged`):** `207(4)(b)` <-> `115A(1)(b)(B)`
- **Final Disposition:** `207(2)(b) [Table: Sl. No. 2]` <-> `115A(1)(b)(B)` (`moved`)
- **Verified Statutory Reasoning:** 2025 s. 207(4)(b) defines 'fees for technical services' (= 1961 s. 115A Explanation (a)), NOT the 20% tax rate in s. 115A(1)(b)(B). Verified statutory counterpart of 115A(1)(b)(B) is 2025 s. 207(2)(b) Table Sl. No. 2 ('2. Fees for technical services other than income referred to in section 59(1) — 20%').

### ANOM_0015 — Audit #197: `Incorrect mapping removed`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.44)`
- **Prior Pair (`merged`):** `70(2) [Table: Sl. No. 11]` <-> `47(xix)(b) [Explanation (Unnumbered 2); Explanation]`
- **Final Disposition:** `70(2)(b) [Table: Sl. No. 11]` <-> `47(xix)(b) [Explanation (Unnumbered 2); Explanation]` (`moved`)
- **Verified Statutory Reasoning:** Redundant cross-limb edge removed: 70(2) Table Sl. No. 11 holds clause (zk)(a) ('consolidating plan' -> 47(xix)(a)), whereas 'consolidated plan' (47(xix)(b) Explanation) ALREADY maps accurately to child node 70(2)(b) Table Sl. No. 11.

### ANOM_0016 — Audit #209: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.36)`
- **Prior Pair (`merged`):** `Schedule II` <-> `10(15)`
- **Final Disposition:** `Schedule II` <-> `10(15)` (`merged`)
- **Verified Statutory Reasoning:** Verified Schedule II Table Sl. Nos. 11–13 & 17 re-enact/incorporate 1961 s. 10(15)(i), (ii), (iib), (iii), (iv)(c)–(h), (vi)–(vii); child provisions map cleanly (prior audit lookup shadowed root with header node).

### ANOM_0017 — Audit #229: `Confirmed with corrected reference`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.40)`
- **Prior Pair (`moved`):** `Schedule XV(3)(a)` <-> `80C(2)(xviii) [Limb: Exclusion]`
- **Final Disposition:** `Schedule XV(3)(b)` <-> `80C(2)(xviii) [Limb: Exclusion]` (`moved`)
- **Verified Statutory Reasoning:** Inverted inclusion/exclusion limb repaired: Schedule XV para. 3(a) is 'include payments...' (= 80C(2)(xviii)(a)–(d)), whereas para. 3(b) is 'not include any payment...' (= 80C(2)(xviii) [Limb: Exclusion]). Corrected both para. 3(a) and 3(b).

### ANOM_0018 — Audit #245: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.39)`
- **Prior Pair (`partly`):** `342` <-> `13`
- **Final Disposition:** `342` <-> `13` (`partly`)
- **Verified Statutory Reasoning:** Verified against CBDT API id=17690342 & Navigator p. 6: 2025 s. 342(1) absorbs 1961 s. 13(9) accumulation statement filing condition before return due date (child pairs s. 342(1) <-> 13(9) & 13(9)(i) already mapped).

### ANOM_0019 — Audit #257: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.34)`
- **Prior Pair (`partly`):** `66` <-> `41`
- **Final Disposition:** `66` <-> `41` (`partly`)
- **Verified Statutory Reasoning:** Verified against CBDT API id=17690494 and 6 child pairs: 2025 s. 66(13) & s. 66(37) centralize 'moneys payable' and 'sold' definitions from 1961 s. 41(4) Explanation & s. 41(1) Explanation 2; substantive s. 41 maps to s. 38.

### ANOM_0020 — Audit #268: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `low_ngram_overlap(c4=0.05,j4=0.02)`
- **Prior Pair (`partly`):** `332(3)` <-> `12AB(3)`
- **Final Disposition:** `332(3)` <-> `12AB(3)` (`partly`)
- **Verified Statutory Reasoning:** Verified against CBDT Navigator p. 5 and full Table children: 2025 s. 332(3) tabularizes NPO registration application/order timelines directly from 1961 s. 12AB(3) (prior lookup shadowed container with empty TABLE1 header).

### ANOM_0021 — Audit #320: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `low_ngram_overlap(c4=0.17,j4=0.09)`
- **Prior Pair (`split`):** `336` <-> `11(1)(b)`
- **Final Disposition:** `336` <-> `11(1)(b)` (`split`)
- **Verified Statutory Reasoning:** Verified against CBDT Navigator p. 1 and statutory text: 2025 s. 336 extracts the taxable regular income computation ('nil where >=85% applied, else 85% minus applied/accumulated') formerly embedded in 1961 s. 11(1)(a)-(b).

### ANOM_0022 — Audit #331: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `low_ngram_overlap(c4=0.06,j4=0.01)`
- **Prior Pair (`merged`):** `Schedule III` <-> `10(25)`
- **Final Disposition:** `Schedule III` <-> `10(25)` (`merged`)
- **Verified Statutory Reasoning:** Schedule III Table Row 32 directly corresponds to 1961 s. 10(25)(i) (Provident Funds Act, 1925) and sibling Schedule III rows cover RPF/superannuation/gratuity/coal-mines/EPF trustees under s. 10(25)(ii)-(v).

### ANOM_0023 — Audit #333: `Confirmed with corrected reference`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.42)`
- **Prior Pair (`split`):** `Schedule V(f)(ii) [Note 5]` <-> `10`
- **Final Disposition:** `Schedule V(f)(ii) [Note 5]` <-> `10(23FE)(iii)(d)` (`moved`)
- **Verified Statutory Reasoning:** Schedule V Note 5(f)(ii) ('having minimum 75% investments in one or more of the eligible infrastructure entities') re-enacts the exact limb inside 1961 s. 10(23FE)(iii)(d); replaced coarse s. 10 link from Pass C cluster subsumption.

### ANOM_0024 — Audit #337: `Confirmed with corrected reference`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `low_ngram_overlap(c4=0.11,j4=0.05)`
- **Prior Pair (`merged`):** `Schedule IV` <-> `10(15)(iiic)`
- **Final Disposition:** `Schedule IV [Table: Sl. No. 14]` <-> `10(15)(iiic)` (`moved`)
- **Verified Statutory Reasoning:** 2025 Schedule IV Table Sl. No. 14 expressly incorporates 'section ... (15)(iiic) ... of the Income-tax Act, 1961'. Re-anchored from un-targeted Schedule IV container (which also picked empty Ordinance TABLE2 in audit lookup) to Sl. No. 14.

### ANOM_0025 — Audit #338: `Confirmed with corrected reference`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `low_ngram_overlap(c4=0.09,j4=0.03)`
- **Prior Pair (`merged`):** `Schedule IV` <-> `10(15)(iv)(a)`
- **Final Disposition:** `Schedule IV(a) [Table: Sl. No. 14]` <-> `10(15)(iv)(a)` (`moved`)
- **Verified Statutory Reasoning:** 2025 Schedule IV Table Sl. No. 14 clause (a) expressly incorporates '(15)(iv)(a) ... of the Income-tax Act, 1961'. Re-anchored from un-targeted Schedule IV container to Schedule IV(a) Table Sl. No. 14.

### ANOM_0026 — Audit #348: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.44)`
- **Prior Pair (`moved`):** `Schedule VIII` <-> `13A`
- **Final Disposition:** `Schedule VIII` <-> `13A` (`moved`)
- **Verified Statutory Reasoning:** Verified against CBDT API id=17690354 and 9 child pairs: Schedule VIII Table & Notes re-enact 1961 s. 13A special exemption relating to incomes of political parties.

### ANOM_0027 — Audit #358: `Confirmed with corrected reference`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.41)`
- **Prior Pair (`split`):** `Schedule VI(g)(i)(C)(I) [Note 1]` <-> `10`
- **Final Disposition:** `Schedule VI(g)(i)(C)(I) [Note 1]` <-> `10(4D)(c)(i) [Explanation; Proviso]` (`moved`)
- **Verified Statutory Reasoning:** Schedule VI Note 1(g)(i)(C)(I) ('where such non-resident becomes resident under section 6(2)-(7)...') verbatim re-enacts the First Proviso to clause (c)(i) of the Explanation to 1961 s. 10(4D); replaced coarse s. 10 target.

### ANOM_0028 — Audit #388: `Replaced with better-supported correspondence`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.35)`
- **Prior Pair (`split`):** `423(2) [Table: Sl. No. 3]` <-> `234A(3)(b)`
- **Final Disposition:** `423(2) [Table: Sl. No. 3]` <-> `234A(3)(a)` (`split`)
- **Verified Statutory Reasoning:** Swapped statutory branch repaired: s. 423(2) Table Sl. No. 3 governs return FURNISHED after notice expiry (= 1961 s. 234A(3)(a)), whereas 234A(3)(b) ('where no return has been furnished') corresponds to s. 423(2) Table Sl. No. 4 (and Sl. No. 4(b)). Both Sl. No. 3 and Sl. No. 4 fixed cleanly.

### ANOM_0029 — Audit #394: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `low_ngram_overlap(c4=0.05,j4=0.01)`
- **Prior Pair (`moved`):** `Schedule IV [Table: Sl. No. 14]` <-> `10(6A)`
- **Final Disposition:** `Schedule IV [Table: Sl. No. 14]` <-> `10(6A)` (`moved`)
- **Verified Statutory Reasoning:** Schedule IV Table Sl. No. 14 expressly cites 'section 10(6A), (6B), (6BB)... of the Income-tax Act, 1961'; audit flag occurred only because the trailing phrase 'of the Income-tax Act, 1961' fell into child clause (a).

### ANOM_0030 — Audit #403: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `low_ngram_overlap(c4=0.12,j4=0.02)`
- **Prior Pair (`moved`):** `Schedule IV [Table: Sl. No. 14]` <-> `10(15A)`
- **Final Disposition:** `Schedule IV [Table: Sl. No. 14]` <-> `10(15A)` (`moved`)
- **Verified Statutory Reasoning:** Schedule IV Table Sl. No. 14 expressly cites 'section 10(6A), (6B), (6BB), (15A)... of the Income-tax Act, 1961'; audit flag occurred only because child clause (a) held the closing Act citation.

### ANOM_0031 — Audit #405: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `low_ngram_overlap(c4=0.15,j4=0.04)`
- **Prior Pair (`partly`):** `Schedule V(a) [Table: Sl. No. 7; Col. 2]` <-> `10(23FE)`
- **Final Disposition:** `Schedule V(a) [Table: Sl. No. 7; Col. 2]` <-> `10(23FE)` (`partly`)
- **Verified Statutory Reasoning:** Container node ITA2025/SCHEDULE5/TABLE1/ROW_7/COL_C1/CLAUSE_A holds investment window (1 Apr 2020 - 31 Mar 2030), 3-year holding period & eligible investee rules matching 1961 s. 10(23FE)(i)-(iii).

### ANOM_0032 — Audit #409: `Confirmed after numerical normalization`
- **Prior Automated Warning:** `FLAG_RELATION_OVERCLAIM_SAME` | `pct_mismatch([]->['20'])`
- **Prior Pair (`same`):** `210(1)(a) [Table: Sl. No. 1]` <-> `115AD(1)(b)(i)(A)`
- **Final Disposition:** `210(1)(a) [Table: Sl. No. 1]` <-> `115AD(1)(b)(i)(A)` (`same`)
- **Verified Statutory Reasoning:** Verified full statutory text and context: 2025 s. 210(1) Table Sl. No. 1(a) ('20% in case of Foreign Institutional Investor') vs 1961 s. 115AD(1)(b)(i)(A) ('at the rate of twenty per cent in case of Foreign Institutional Investor') — '20%' == 'twenty per cent', identical taxpayer (FII), income base (securities other than s. 208/115AB units), and consequence.

### ANOM_0033 — Audit #420: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.33)`
- **Prior Pair (`partly`):** `532` <-> `144C`
- **Final Disposition:** `532` <-> `144C` (`partly`)
- **Verified Statutory Reasoning:** Verified against CBDT API id=17691350 and 5 child pairs: 2025 s. 532(1),(2),(4) centralize faceless Dispute Resolution Panel scheme powers formerly in 1961 s. 144C(14B)-(14D).

### ANOM_0034 — Audit #421: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.30)`
- **Prior Pair (`partly`):** `2` <-> `80D`
- **Final Disposition:** `2` <-> `80D` (`partly`)
- **Verified Statutory Reasoning:** Verified against CBDT API id=17690772 and child pair 2(100) ('senior citizen') <-> 80D Explanation (i); substantive health insurance deduction maps separately to s. 126.

### ANOM_0035 — Audit #424: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.34)`
- **Prior Pair (`partly`):** `2` <-> `36`
- **Final Disposition:** `2` <-> `36` (`partly`)
- **Verified Statutory Reasoning:** Verified against CBDT API id=17690476 and 13 child pairs relocating definitions from 1961 s. 36 Explanations (e.g. 'infrastructure facility', 'public sector bank', 'scheduled bank') into 2025 s. 2.

### ANOM_0036 — Audit #426: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.37)`
- **Prior Pair (`partly`):** `532` <-> `92CA`
- **Final Disposition:** `532` <-> `92CA` (`partly`)
- **Verified Statutory Reasoning:** Verified against CBDT API id=17690914 and 5 child pairs: 2025 s. 532(1),(2),(4) centralize faceless Transfer Pricing Officer arm's-length determination scheme powers from 1961 s. 92CA(8)-(10).

### ANOM_0037 — Audit #428: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.28)`
- **Prior Pair (`split`):** `343` <-> `11(1)(a)`
- **Final Disposition:** `343` <-> `11(1)(a)` (`split`)
- **Verified Statutory Reasoning:** Verified against CBDT Compare utility and statutory text: 2025 s. 343 codifies the 15% unconditional deemed accumulation rule extracted from 1961 s. 11(1)(a).

### ANOM_0038 — Audit #453: `Reclassified as old-only with evidence`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `low_ngram_overlap(c4=0.03,j4=0.01)`
- **Prior Pair (`merged`):** `Schedule V` <-> `10(50)(i) [Proviso; Explanation 2]`
- **Final Disposition:** `old_only`: `10(50)(i) [Proviso; Explanation 2]`
- **Verified Statutory Reasoning:** 1961 s. 10(50) (Equalisation Levy income exemption) expressly sunset via its First Proviso ('shall not apply to any income of the previous year relevant to the assessment year beginning on or after the 1st day of April, 2026') and has ZERO occurrences in Income-tax Act, 2025. Moved all 5 spurious s. 10(50) pairs to old_only.

### ANOM_0039 — Audit #454: `Confirmed after numerical normalization`
- **Prior Automated Warning:** `FLAG_RELATION_OVERCLAIM_SAME` | `pct_mismatch([]->['15'])`
- **Prior Pair (`same`):** `9(10)(d)(ii)` <-> `9(1)(i)(iv)(d)(ii) [Explanation (Unnumbered 3); Explanation 6]`
- **Final Disposition:** `9(10)(d)(ii)` <-> `9(1)(i)(iv)(d)(ii) [Explanation (Unnumbered 3); Explanation 6]` (`same`)
- **Verified Statutory Reasoning:** Verified full statutory text and context: '15%' in 2025 s. 9(10)(d)(ii) vs 'fifteen per cent' in 1961 s. 9(1)(i) Explanation 6(d)(ii) are numerically identical, with identical company/entity subject, book-value asset appreciation base vs sub-clause (i) accounting-period end date, and resulting 'specified date' definition.

### ANOM_0040 — Audit #474: `Confirmed with corrected reference`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `low_ngram_overlap(c4=0.00,j4=0.00)`
- **Prior Pair (`partly`):** `9(7)(b)` <-> `9(1)`
- **Final Disposition:** `9(7)(b)` <-> `9(1)(vii)(c) [Proviso; Explanation 2]` (`split`)
- **Verified Statutory Reasoning:** Re-anchored 2025 s. 9(7)(b) ('fees for technical services' definition) from top-level s. 9(1) to exact counterpart 1961 s. 9(1)(vii)(c) [Proviso; Explanation 2]; simultaneously fixed sibling 9(7)(b)(ii) ('Salaries' exclusion) out of s. 9(1)(iii) and restored s. 9(1)(iii) to its true 2025 counterpart s. 9(3)(b).

### ANOM_0041 — Audit #484: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.41)`
- **Prior Pair (`partly`):** `397` <-> `194M`
- **Final Disposition:** `397` <-> `194M` (`partly`)
- **Verified Statutory Reasoning:** Verified against CBDT API id=17691614 and child pairs: 2025 s. 397(1)(c) integrates the TAN-exemption rule formerly in 1961 s. 194M(2) (while substantive TDS rates under 194M map to s. 393).

### ANOM_0042 — Audit #493: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `low_ngram_overlap(c4=0.19,j4=0.06)`
- **Prior Pair (`moved`):** `394(1) [Table: Sl. No. 9]` <-> `206C(1C)`
- **Final Disposition:** `394(1) [Table: Sl. No. 9]` <-> `206C(1C)` (`moved`)
- **Verified Statutory Reasoning:** 2025 s. 394(1) Table Sl. No. 9 ('Use of parking lot or toll plaza or mine or quarry ... 2%') directly re-enacts 1961 s. 206C(1C) TCS Table; low character 4-gram overlap resulted from tabular column reformatting across Acts.

### ANOM_0043 — Audit #501: `Confirmed with corrected reference`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `low_ngram_overlap(c4=0.14,j4=0.02)`
- **Prior Pair (`merged`):** `Schedule V` <-> `10(23F)(c) [Explanation]`
- **Final Disposition:** `Schedule V [Table: Sl. No. 8]` <-> `10(23F)(c) [Explanation]` (`merged`)
- **Verified Statutory Reasoning:** 2025 Schedule V Table Sl. No. 8 expressly incorporates 'section 10(23F) and (23FA) of the Income-tax Act, 1961'. Re-anchored from un-targeted Schedule V root to Schedule V Table Sl. No. 8 to match its sibling s. 10(23F) pairs.

### ANOM_0044 — Audit #502: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `low_ngram_overlap(c4=0.17,j4=0.09)`
- **Prior Pair (`partly`):** `166(7)` <-> `92CA(3AA)`
- **Final Disposition:** `166(7)` <-> `92CA(3AA)` (`partly`)
- **Verified Statutory Reasoning:** Substantively valid 'partly' mapping: 2025 s. 166(7) replaces the 60-day TPO limitation calculation (1961 s. 92CA(3A)/(3AA), which yielded 30/31 Jan & 1 Nov) with 'one month prior to the month' (31 Jan & 31 Oct); relation 'partly' captures deadline delta.

### ANOM_0045 — Audit #507: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.33)`
- **Prior Pair (`partly`):** `2` <-> `43D`
- **Final Disposition:** `2` <-> `43D` (`partly`)
- **Verified Statutory Reasoning:** Verified against CBDT API id=17690532: 1961 s. 43D Explanation terms ('co-operative bank', 'non-banking financial company', 'scheduled bank') centralize into 2025 s. 2(31), 2(71), 2(98) (while operative s. 43D rules map to ss. 56 & 66).

### ANOM_0046 — Audit #509: `Confirmed with corrected reference`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.36)`
- **Prior Pair (`merged`):** `2` <-> `2(1A)(c)(i)(B)(II) [Proviso]`
- **Final Disposition:** `2(22)(c)(iii)(B) [Table: Sl. No. 2]` <-> `2(1A)(c)(i)(B)(II) [Proviso]` (`moved`)
- **Verified Statutory Reasoning:** Prior Pass C subsumption attached 1961 s. 2(1A)(c)(i)(B)(I)&(II) to top-level s. 2. Exact counterparts are 2025 s. 2(22)(c)(iii)(B) Table Sl. No. 1 (population >10k-1L -> 2 km) and Table Sl. No. 2 (>1L-10L -> 6 km). Both (B)(I) and (B)(II) re-anchored cleanly.

### ANOM_0047 — Audit #524: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `low_ngram_overlap(c4=0.23,j4=0.04)`
- **Prior Pair (`partly`):** `352(4) [Table: Sl. No. 8]` <-> `12AC`
- **Final Disposition:** `352(4) [Table: Sl. No. 8]` <-> `12AC` (`partly`)
- **Verified Statutory Reasoning:** Verified against Finance Act 2026 amended 2025 s. 352(4) Table Sl. No. 8 and child clauses (a)-(c): covers NPO merger triggers & accreted-income dates formerly regulated under 1961 s. 12AC / s. 115TD.

### ANOM_0048 — Audit #531: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `low_ngram_overlap(c4=0.11,j4=0.03)`
- **Prior Pair (`partly`):** `423(2)` <-> `234A(1)`
- **Final Disposition:** `423(2)` <-> `234A(1)` (`partly`)
- **Verified Statutory Reasoning:** Prior audit lookup shadowed ITA2025/S423/SS2 with its empty TABLE1 header node. Full container text and Table Sl. Nos. 1–2 confirm s. 423(2) tabularizes return-default interest starting/ending dates directly from 1961 s. 234A(1).

### ANOM_0049 — Audit #551: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `low_ngram_overlap(c4=0.20,j4=0.07)`
- **Prior Pair (`merged`):** `123` <-> `80CCE`
- **Final Disposition:** `123` <-> `80CCE` (`merged`)
- **Verified Statutory Reasoning:** Verified against CBDT API id=17690762 and statutory text: 2025 s. 123 ('does not exceed Rs. 1,50,000') merges the INR 1,50,000 aggregate ceiling from 1961 s. 80CCE across Schedule XV sums (pension double-claim barred u/s 124(5)).

### ANOM_0050 — Audit #558: `Confirmed unchanged`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `moderate_ngram_overlap(c4=0.43)`
- **Prior Pair (`split`):** `354(2) [Table: Sl. No. 3]` <-> `12AB(3)(ii)`
- **Final Disposition:** `354(2) [Table: Sl. No. 3]` <-> `12AB(3)(ii)` (`split`)
- **Verified Statutory Reasoning:** 2025 s. 354(2) Table Sl. No. 3 ('Within six months of commencement of activities -> Six months from end of quarter...') directly mirrors the 6-month order timeline in 1961 s. 12AB(3)(ii) / s. 80G(5).

### ANOM_0051 — Audit #562: `Incorrect mapping removed`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `low_ngram_overlap(c4=0.00,j4=0.00)`
- **Prior Pair (`merged`):** `Schedule II` <-> `10(15)(iii)`
- **Final Disposition:** `Schedule II [Table: Sl. No. 17]` <-> `10(15)(iii)` (`moved`)
- **Verified Statutory Reasoning:** Previously concealed by `anomalies[:50]` truncation. Exact counterpart 2025 Schedule II Table Sl. No. 17 <-> 1961 s. 10(15)(iii) ('Any income covered under section 10(15)(iii)... of the Income-tax Act, 1961') ALREADY exists in production pairs; removed the redundant un-targeted Schedule II container edge.

### ANOM_0052 — Audit #563: `Confirmed with corrected reference`
- **Prior Automated Warning:** `UNCERTAIN_NEEDS_HUMAN_REVIEW` | `low_ngram_overlap(c4=0.07,j4=0.03)`
- **Prior Pair (`merged`):** `Schedule IV` <-> `10(15)(iiia)`
- **Final Disposition:** `Schedule IV [Table: Sl. No. 14]` <-> `10(15)(iiia)` (`moved`)
- **Verified Statutory Reasoning:** Previously concealed by `anomalies[:50]` truncation (and failed audit lookup due to Ordinance 2/2026 empty TABLE2 shadowing Schedule IV). 2025 Schedule IV Table Sl. No. 14 expressly cites 'section ... (15)(iiia)... of the Income-tax Act, 1961'. Re-anchored cleanly to Schedule IV Table Sl. No. 14.

