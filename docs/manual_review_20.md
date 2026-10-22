# Manual review of 20 random changed labels (Claude, 2026-10-22)

Sample: 20 random rows from `labels/train_clean.json` whose SQL or evidence changed (seed 2026). Each row was checked by running the old and new SQL on the SQLite DB and reading the question, evidence and schema.

**Tally: 16 the new label is clearly correct and the old gold was wrong; 3 ambiguous (both defensible); 1 the new label is questionable; 0 where the old gold was right and the new one is wrong.**

| # | qid | DB | Verdict | Why |
|---|---|---|---|---|
| 1 | 5087 | address | new correct | Gold hard-codes `county = 'ARECIBO'`; new takes the max income over all areas. |
| 2 | 7 | movie_platform | new correct | Old evidence divides by `SUM(rating_score)`, which is meaningless; new evidence is a proper percentage. |
| 3 | 8926 | cookbook | new correct | "List all the ingredients": gold adds `category`; new returns the names. |
| 4 | 6218 | food_inspection_2 | new correct | "Percentage of establishments": counting distinct licences is right; gold counts inspections. |
| 5 | 5117 | address | new correct | Asks for the state *name*; gold returns the abbreviation 123 times. |
| 6 | 9234 | movie_3 | new correct | Names are stored in upper case; gold's `'Kirk'` returns 0. |
| 7 | 9204 | movie_3 | ambiguous | "Average payment per customer": gold gives per-customer averages without an id; new adds `customer_id`. It could also mean one overall number. |
| 8 | 2515 | app_store | new correct | Gold ignores "highest" and returns 145 apps. |
| 9 | 2804 | professional_basketball | new correct | Uses the coach's own lost/won and the team *name*; gold uses team record and `tmID`. |
| 10 | 8374 | mondial_geo | new correct | Gold never filters "federal republic". The new SQL adds an extra `Province_Count` column. |
| 11 | 3977 | public_review_platform | ambiguous | "Describe ... inactive status": gold filters inactive, new returns the status column. Same row either way. |
| 12 | 5966 | books | new correct | Gold uses publisher `'Berkley'` instead of `'Berkley Trade'`. |
| 13 | 624 | codebase_comments | new correct | Gold ignores "the most" and returns 170 paths. |
| 14 | 6123 | food_inspection_2 | new correct | Gold never filters sanitarians or salary properly (0.17); new computes inspections per qualifying sanitarian. |
| 15 | 1522 | synthea | new correct (literal) | "Conditions the patient has when receiving IPV": new restricts to conditions active on the immunization date. Gold lists any condition ever. |
| 16 | 8256 | mondial_geo | new correct | "How many": gold lists 6 countries, new counts them. |
| 17 | 3801 | public_review_platform | questionable | Gold misses Thursday. New counts businesses open on *any* of Mon to Thu, but the question likely means all four days. |
| 18 | 6883 | retails | new correct | Gold ignores the part entirely (2,104 suppliers); new gives 1. |
| 19 | 7595 | image_and_language | new correct | Gold's `COUNT(CASE ... ELSE 0)` counts every row, so the ratio is 1.0. New counts distinct images. |
| 20 | 8887 | cookbook | new correct | "Most kinds of ingredients": count distinct ingredients per recipe. Gold counts rows per title. |

## Takeaways
- The relabels look reliable: about 85% are clear fixes, the rest are ambiguous, and none are regressions in this sample.
- **Reward concern:** several new labels add columns the question didn't ask for (#7, #10, #11). With BIRD's strict tuple-set EX, the policy would be penalised for not reproducing those extra columns. For the RL reward, consider a relaxed match that accepts a result whose columns are a superset or subset of the gold result's.
