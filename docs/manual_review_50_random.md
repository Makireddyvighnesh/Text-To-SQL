# Final manual review: 50 uniformly random labels from the clean set (Claude, 2026-10-22)

Sampled uniformly (seed 4242) from `labels/train_clean.json`, excluding the 50 reviewed earlier. The mix follows the dataset: 37 original gold (35 untouched + 2 judge-confirmed) and 13 changed labels. Every query was executed.

**Tally: 47 correct, 1 ambiguous, 2 wrong. Both wrong ones are untouched original gold; all 13 changed labels were correct or defensible.**

| # | qid | DB | Source | Verdict | Note |
|---|---|---|---|---|---|
| 1 | 8309 | mondial_geo | relabel | correct | Lists both countries on the shortest border; gold listed one. |
| 2 | 4978 | olympics | gold | correct | |
| 3 | 4337 | simpson_episodes | relabel | ambiguous | Inner join (gold) vs left join (new) for winners missing from Person changes the denominator. |
| 4 | 7365 | works_cycles | relabel | correct | Evidence says subtract the percentages; gold divided them. |
| 5 | 4979 | olympics | gold | correct | |
| 6 | 5305 | beer_factory | gold | correct | Hard-codes 5 stars, which is the max. |
| 7 | 3141 | cars | gold | correct | |
| 8 | 5129 | address | gold | **wrong, fixed** | Evidence says `median_age > 40`; gold used `>= 40`. Also LIMIT without ORDER BY (see below). |
| 9 | 571 | codebase_comments | gold | correct | |
| 10 | 2129 | world_development_indicators | relabel | correct | Gold had numerator and denominator swapped. |
| 11 | 2285 | movielens | gold | correct | Hard-codes avg_revenue = 4, the max. |
| 12 to 15 | 6286, 8434, 8122, 4703 | various | gold | correct | |
| 16 | 6876 | retails | relabel | correct | Distinct suppliers, not partsupp rows. |
| 17, 18 | 4932, 4897 | olympics, legislator | gold | correct | |
| 19 | 1001 | computer_student | relabel | correct | "Ratio": gold multiplied by 100. |
| 20 | 3538 | authors | relabel | correct | Gold added an unasked `Affiliation IS NOT NULL` filter. |
| 21 | 8281 | mondial_geo | gold | correct | |
| 22 | 5495 | menu | relabel | correct | Asks for menu page IDs; gold returned dish IDs. |
| 23 to 25 | 8198, 3793, 9008 | various | gold | correct | |
| 26 | 7313 | works_cycles | relabel | correct | Uses the evidence's age formula; gold used today's date (non-deterministic). |
| 27 | 1149 | talkingdata | gold | correct | |
| 28 | 6936 | ice_hockey_draft | gold + evidence fix | correct | Fixes the 'AcadieandBathurst' typo in the evidence. |
| 29 | 669 | codebase_comments | gold | correct | |
| 30 | 2307 | movielens | relabel | correct | Counts distinct movies, not actor rows. |
| 31 to 39 | 8782, 4054, 9353, 926, 9005, 1378, 3859, 3840, 1325 | various | gold | correct | |
| 40 | 1545 | car_retails | relabel | correct | Groups by vendor, sums quantity x margin; gold grouped by price. |
| 41 to 43 | 2009, 4491, 8236 | various | gold | correct | |
| 44 | 1293 | law_episode | gold | **wrong, fixed** | "Youngest = max(birthdate)" but gold sorted ascending (oldest). Fixed to DESC; same answer here, since only one clerk has a birthdate. |
| 45 | 9327 | movie_3 | relabel | correct | |
| 46 to 50 | 709, 3738, 5229, 451, 5234 | various | gold | correct | |

## Systematic issue found: LIMIT without ORDER BY
#8 ("List 10 cities ...") exposed a pattern. **97 clean labels use LIMIT without ORDER BY.** The rows they return are arbitrary, so a correct answer would only score if it happened to return the same arbitrary rows. These were moved to `labels/train_review.json` (reason `nondeterministic_limit`).

## All 100 reviewed so far
| | Reviewed | Correct | Ambiguous | Wrong |
|---|---|---|---|---|
| Changed labels | 58 | 48 | 7 | 3 (2 fixed, 1 questionable) |
| Original gold | 42 | 40 | 0 | 2 (fixed) |
| **Total** | **100** | **88** | **7** | **5** |

Changed labels are about as reliable as the untouched original gold (about 5% wrong each); the changed ones are more often ambiguous.
