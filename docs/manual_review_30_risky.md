# Manual review of 30 more labels, risky groups (Claude, 2026-10-22)

Stratified sample (seed 77) from `labels/train_clean.json`: 15 evidence rewrites, 10 judge-written SQL, 5 untouched gold. Old and new SQL were both executed.

**Tally: 25 correct, 3 ambiguous, 2 problems (both fixed by hand).**

| # | Group | qid | DB | Verdict | Note |
|---|---|---|---|---|---|
| 1 | evidence | 2966 | shakespeare | correct | Old: `SUM(DISTINCT id)/COUNT` is meaningless; new averages distinct characters per work. |
| 2 | evidence | 7752 | hockey | correct | "Power play chances" is the `PPC` column; old computed PPG/PPC (the percentage). |
| 3 | evidence | 5699 | language_corpus | correct | Evidence now says `page`, matching the SQL, instead of `pid`. |
| 4 | evidence | 9069 | bike_share_1 | correct | Old joined weather by zip only, never by the trip's day. |
| 5 | evidence | 5108 | address | correct | Old returned one representative per state; the question asks for all of them. |
| 6 | evidence | 3963 | public_review_platform | ambiguous | Fixes the "uber fans" evidence typo. `number_of_compliments` is categorical ('High'), so a row count vs the stored level are both defensible for "how many". |
| 7 | evidence | 1466 | synthea | **wrong, fixed** | The rewrite put double spaces in the vaccine name, which contradicts the SQL literal that actually matches. Reverted to the original evidence. |
| 8 | evidence | 1615 | car_retails | correct | Contact name is contactFirst/LastName, not customerName. |
| 9 | evidence | 4092 | public_review_platform | correct | Old result is -90; new converts AM/PM times and averages per day (10.5 h). |
| 10 | evidence | 5459 | sales | correct | Evidence now matches the real product name ('Road-650 Red, 60'). |
| 11 | evidence | 3635 | authors | correct | "How many times more" means DIVIDE, not SUBTRACT. |
| 12 | evidence | 3640 | authors | correct | Evidence says `= ''`, matching how the data stores missing short names. |
| 13 | evidence | 2671 | regional_sales | correct | 6th June is '6/6/18', not '6/5/18'. |
| 14 | evidence | 6907 | retails | correct | "Number of indebted suppliers" means COUNT, not SUM of balances (adds a count column). |
| 15 | evidence | 3011 | shakespeare | ambiguous | Now filters the play (old also counted another Juliet). The percentage denominator, paragraphs vs characters, is debatable. |
| 16 | judge SQL | 162 | movie_platform | correct | Old ignored the movie title and trial eligibility (1M users). |
| 17 | judge SQL | 1160 | talkingdata | correct | Female:male, not male:female, and no integer division. |
| 18 | judge SQL | 3199 | donor | correct | Old had `incl - incl` (always 0) and timed out. The correct answer is a NULL vendor. |
| 19 | judge SQL | 3296 | donor | correct | "How many donations" means COUNT, not SUM of amounts. |
| 20 | judge SQL | 7453 | works_cycles | correct | Uses current Product prices instead of 4 history rows. |
| 21 | judge SQL | 1272 | law_episode | correct | Counts people; old returned per-person counts. |
| 22 | judge SQL | 6904 | retails | correct | Distinct customers and ">= 50,000" for "no less than". |
| 23 | judge SQL | 3830 | public_review_platform | ambiguous | Same categorical `number_of_compliments` issue as #6. |
| 24 | judge SQL | 3181 | donor | correct | Distinct schools and the right column (`project_resource_type`). |
| 25 | judge SQL | 6767 | retails | **minor, fixed** | Distinct customers is right, but it used `>= 0` while the evidence says `> 0`. Aligned with the evidence; the result is unchanged (86,279). |
| 26 to 30 | untouched gold | 3405, 2035, 2015, 3991, 5988 | various | correct | All five untouched gold labels are right. |

## Combined with the first 20 (50 reviewed)
- **41 clearly correct, 6 ambiguous, 3 problems (2 fixed by hand, 1 questionable), and only 1 case where a change made things worse** (the #7 evidence rewrite, now reverted).
- Estimated error rate in the changed labels: about 5% wrong, plus about 12% ambiguous. The original gold for those same rows was wrong in essentially every case reviewed.
- Recurring ambiguity: BIRD stores some "counts" as categories (e.g. `number_of_compliments` = 'Low' / 'High'), so "how many" is genuinely unclear there.
