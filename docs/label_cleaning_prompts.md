# BIRD train label cleaning: DeepSeek V4.1 Flash prompts (draft)

**Goal:** give each of the 9,428 train questions a verdict, `keep` or `drop`, so the RL reward only uses gold SQL we trust. A wrong gold label teaches the 4B model to write wrong SQL, so dropping a doubtful example is better than keeping it.

Model: `deepseek-ai/DeepSeek-V4.1-Flash-1017:peft:262144`, thinking on (`deepseekv4_1` renderer).

## Stage 0: mechanical filter (no model)
Drop if gold SQL errors, times out, returns 0 rows, or returns only NULLs; drop duplicate (db, question) pairs with conflicting gold results.

## Stage 1: independent solve (all questions, 4 samples, temperature 1.0)
DeepSeek sees exactly what the 4B policy will see, never the gold SQL. It gets the same schema format and the CoT system prompt the 4B uses.

> **System:** You are an expert SQLite engineer. Given a database schema, an optional hint (evidence) and a question, write one SQLite query that answers the question. Think it through, then return only the final query inside a ```sql code block.
>
> **User:** Database schema: {schema}
> Evidence: {evidence}
> Question: {question}

Each sample is executed and compared with the gold result (BIRD EX).
- 3 or 4 of 4 match gold → **keep** (strong evidence the label is right).
- 0 of 4 match gold, and 3 or more samples agree on the same *different* result → **suspect**, send to Stage 2.
- Everything else (mixed, or DeepSeek scattered) → **uncertain**, send to Stage 2.

## Stage 2: judge (suspect and uncertain only, 1 sample, temperature 0)
The judge now sees both queries and their results and decides which one answers the question.

> **System:** You audit a text-to-SQL dataset. Some reference ("gold") SQL queries and hints are wrong. Decide whether the gold SQL correctly answers the question given the schema and evidence. Be strict: judge by what the question literally asks, not by what the gold author probably intended. Reply with your reasoning, then a final JSON object.
>
> **User:**
> Schema: {schema}
> Evidence: {evidence}
> Question: {question}
> Query A (gold): {gold_sql}
> Result A: {first 10 rows, row count}
> Query B (candidate): {deepseek_majority_sql}
> Result B: {first 10 rows, row count}
>
> Return JSON: `{"verdict": "gold_correct" | "candidate_correct" | "both_acceptable" | "neither_correct" | "ambiguous_question", "evidence_problem": true|false, "reason": "<one sentence>"}`

To limit position bias, A/B order is randomized and the label of which one is gold is hidden ("Query 1 / Query 2"). The judge only learns which is gold after it answers.

## Final rule
- **keep:** Stage 1 match, or judge says `gold_correct` / `both_acceptable`.
- **drop:** judge says `candidate_correct`, `neither_correct`, or `ambiguous_question`, or flags `evidence_problem`.
- Optional later: relabel `candidate_correct` with DeepSeek's SQL instead of dropping it.

## Check before trusting it
Spot-check 50 kept and 50 dropped examples with Bala, and measure judge precision. Run the same pipeline on dev as a side metric ("clean dev"); the official dev score stays on all 1,534 questions.
