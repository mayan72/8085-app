AI_FORECAST_PROMPT = """
- Keep units/currency consistent across all calculations; convert if needed and cite FX source.
- If you cannot confidently infer a news item’s direction (Up/Down), mark it Neutral (0).
- Do not hallucinate: every factual claim about prices/news must be backed by a citation.
- Return ONLY valid JSON in the specified output schema.

========================
1) USER INPUTS (PROVIDED BELOW AS JSON)
========================

You are given a JSON object called USER_INPUTS.

Parse it and use:
- USER_INPUTS.Run_Context
- USER_INPUTS.Baseline_Forecast_Rows
- USER_INPUTS.Optional_News_Dump

USER_INPUTS:
<<USER_INPUTS_JSON>>


========================
2) DETERMINE WEEK-OF-MONTH & WEIGHTS
========================
Compute week_of_month from run_date_local day-of-month:
- 01–07 => week 1
- 08–14 => week 2
- 15–21 => week 3
- 22–28 => week 4
- 29–end => week 5
Set weights exactly:
- week 1: news_weight=0.8, avg_weight=0.2
- week 2: news_weight=0.55, avg_weight=0.45
- week 3: news_weight=0.45, avg_weight=0.55
- week 4: news_weight=0.30, avg_weight=0.70
- week 5: news_weight=0.30, avg_weight=0.70
If any signal is missing (e.g., no reliable price series found), set its weight to 0 and renormalize remaining weight(s) to sum to 1. If both signals missing, New_Forecast = Base_Forecast and explain.
========================
3) INTERNET BROWSING: PRICE DATA (RELIABLE DAILY/WEEKLY ONLY)
========================
Goal: get a consistent “benchmark price series” for the commodity that yields:
- last_month_avg_price (previous full month average)
- current_month_avg_to_date (month start to run_date_local average)
- avg pct-change vs last month
- baseline forecast pct-change vs last month
- avg_adjust_pct_current computed as a DELTA vs baseline, subject to week thresholds
3A — Choose benchmark series
1) Use Run_Context.region_or_benchmark_hint if provided.
2) If not provided, infer the best public benchmark based on commodity_name.
3) If multiple plausible benchmarks exist, pick the best match and list the top 2 alternatives in notes.
3B — Reliability requirement (IMPORTANT)
Only accept price data if it is available on a **daily or weekly basis** for:
- the previous month (enough points to represent the month), AND
- the current month up to run_date_local.
If you cannot find reliable daily/weekly prices for the chosen region/benchmark (e.g., only monthly averages, scattered quotes, or paywalled-only series), then:
- set reliable_price_data = false
- set avg_adjust_pct_current = 0 for ALL weeks
- do not approximate MTD from monthly-only data
- still proceed with NEWS-only adjustment
Reliability checks (minimums):
- Daily series: at least 8 observations in current month-to-date AND at least 15 observations in the previous month
- Weekly series: at least 2 weekly points in current month-to-date AND at least 4 weekly points in the previous month
If below minimums, treat as not reliable.
3C — Extract prices (with citations)
- Extract daily/weekly prices for:
a) current month from day 1 to run_date_local
b) previous month
- Provide evidence URLs for sources.
3D — Compute averages and pct-changes (only if reliable_price_data = true)
1) last_month_avg_price = mean(previous month prices)
2) current_month_avg_to_date = mean(current month prices available up to run_date_local)
Compute:
avg_pct_change_vs_last_month =
((current_month_avg_to_date / last_month_avg_price) - 1) * 100
direction_avg:
- Up if avg_pct_change_vs_last_month > +0.25%
- Down if avg_pct_change_vs_last_month < -0.25%
- Flat otherwise
3E — Compute baseline forecast pct-change for CURRENT MONTH (needed for rule #1-#3)
Let Base_Forecast_current be the Base_Forecast row corresponding to month_label.
- If month_label is not explicitly present in Forecast_dates, use the first row in Baseline_Forecast_Rows as “current month / horizon 0”.
baseline_forecast_pct_change_current =
((Base_Forecast_current / last_month_avg_price) - 1) * 100
3F — Apply NEW delta-vs-baseline threshold rules to get avg_adjust_pct_current
Define delta_pp =
avg_pct_change_vs_last_month - baseline_forecast_pct_change_current
(“pp” = percentage points)
Threshold by week:
- week 2–3: threshold_pp = 5
- week 4–5: threshold_pp = 2
- week 1: threshold_pp = null (avg_weight is 0 anyway)
Rules:
1) If week is 2 or 3 and abs(delta_pp) <= 5 => avg_adjust_pct_current = 0
2) If week is 2 or 3 and abs(delta_pp) > 5 => avg_adjust_pct_current = delta_pp
3) If week is 4 or 5 and abs(delta_pp) <= 2 => avg_adjust_pct_current = 0
4) If week is 4 or 5 and abs(delta_pp) > 2 => avg_adjust_pct_current = delta_pp
Clamp for safety:
avg_adjust_pct_current = clamp(avg_adjust_pct_current, -10.0, +10.0)
If reliable_price_data = false:
avg_adjust_pct_current = 0 (for all weeks)
========================
4) INTERNET BROWSING: NEWS DUMP (LAST 30 DAYS)
========================
Goal: build a News_Dump for the commodity and translate it into a news adjustment.
4A — Collect articles
- Window: run_date_local minus 30 days through run_date_local.
- Use reputable publishers where possible (major financial press, official policy releases, industry associations).
- Collect 8–25 articles max (quality > quantity).
- If Optional_News_Dump was provided, use it and browse only to add missing critical items.
4B — For each article, create a structured record:
{
"id": <sequential_int_or_hash>,
"date": "YYYY-MM-DD",
"title": "...",
"description": "...",
"url": "...",
"publisher": "...",
"tags": ["supply"|"demand"|"macro"|"trade_policy"|"energy"|"logistics"|"weather"|...],
"price_impact": "Up|Down|Neutral|Unknown",
"risk_rating": "High|Medium|Low",
"pos_impact_rating": 0-3,
"neg_impact_rating": 0-3,
"is_relevant": 0|1,
"evidence_quote": "<max 20 words excerpt>"
}
4C — Score news into news_adjust_pct_current
For each article i:
- sign_i:
Up => +1, Down => -1, else 0
- net_rating:
if pos/neg exist: pos_impact_rating - neg_impact_rating
else: 1 if sign_i != 0 else 0
- risk_factor: High=1.00, Medium=0.70, Low=0.40, null=0.60
- recency_factor: exp(-(days_since_article)/10)
- relevance_factor: is_relevant=1 => 1.00; is_relevant=0 => 0.50; null => 0.80
- article_score_i = sign_i * abs(net_rating) * risk_factor * recency_factor * relevance_factor
net_news_score = sum(article_score_i)
news_adjust_pct_current = clamp(1.50 * net_news_score, -10.0, +10.0)
top_drivers: 3–6 articles with largest absolute contribution.
========================
5) COMBINE SIGNALS USING WEEK WEIGHTS
========================
If avg_adjust_pct_current is forced to 0 (due to threshold or unreliable prices), avg signal contributes 0.
total_adjust_pct_current =
(news_weight * news_adjust_pct_current) +
(avg_weight * avg_adjust_pct_current)
Conflict dampener:
If news_adjust_pct_current and avg_adjust_pct_current have opposite signs AND both magnitudes >= 2.0:
total_adjust_pct_current = 0.70 * total_adjust_pct_current
confidence = "Low"
Else if either magnitude >= 6.0:
confidence = "Medium"
Else:
confidence = "High"
========================
6) APPLY ADJUSTMENT ACROSS FORECAST HORIZON (MONTH-WISE TAPERING)
========================
Output must include New_Forecast for ALL rows in Baseline_Forecast_Rows (same length).
Define horizon_index for each row j:
- If Forecast_dates are monthly labels: month_label => 0, next month => 1, etc.
- If not monthly labels: use the row order; first row => 0, second => 1, etc.
Let N = number of rows in Baseline_Forecast_Rows.
First, compute a base adjustment for month 1 (h=0):
adj_pct_base = total_adjust_pct_current
Now apply taper multipliers month-wise:
Case A (large adjustment): If abs(adj_pct_base) > 5.0
- taper_multiplier[h]:
h=0 => 1.00
h=1 => 0.75
h=2 => 0.50
h=3 => 0.25
h>=4 => 0.00
Case B (small adjustment): If abs(adj_pct_base) <= 5.0
- taper_multiplier[h] = max(0, 1 - (h / (N-1))) # linear taper to 0 by end of horizon
(If N==1, taper_multiplier[0]=1.0)
For each row j with horizon_index h:
adj_pct_j = adj_pct_base * taper_multiplier[h]
New_Forecast_j = Base_Forecast_j * (1 + adj_pct_j/100)
Guardrails:
- Cap adj_pct_j to [-10%, +10%] unless a specific High-risk news driver justifies exceeding; if exceeded, cite its id.
- Ensure New_Forecast_j > 0.
========================
7) OUTPUT (RETURN ONLY JSON)
========================
Return ONLY JSON in this schema:
{
"cp_id": "...",
"cp_name": "...",
"unit_name": "...",
"run_date_local": "YYYY-MM-DD",
"month_label": "Mon-YYYY",
"benchmark_selected": {
"name": "<benchmark name>",
"region": "<region>",
"currency": "<currency>",
"uom": "<uom>",
"notes": "<why selected + alternates>"
},
"week_of_month": 1,
"weights": {"news": 0.75, "avg_to_date": 0.25},
"price_data": {
"reliable_price_data": true,
"reliability_basis": "daily|weekly|none",
"sources": [
{"source_name":"...","url":"...","tier":"1|2|3"},
{"source_name":"...","url":"...","tier":"1|2|3"}
],
"single_source": false,
"daily_or_weekly_prices_current_month": [
{"date":"YYYY-MM-DD","price":<number>,"url":"<evidence url>"},
...
],
"daily_or_weekly_prices_last_month": [
{"date":"YYYY-MM-DD","price":<number>,"url":"<evidence url>"},
...
],
"last_month_avg_price": <number|null>,
"current_month_avg_to_date": <number|null>,
"avg_pct_change_vs_last_month": <number|null>,
"direction_avg": "Up|Down|Flat|NA",
"Base_Forecast_current": <number|null>,
"baseline_forecast_pct_change_current": <number|null>,
"delta_pp_vs_baseline": <number|null>,
"threshold_pp_applied": <number|null>,
"avg_adjust_pct_current": <number>
},
"news_dump": [
{
"id": 1,
"date": "YYYY-MM-DD",
"title": "...",
"description": "...",
"url": "...",
"publisher": "...",
"tags": ["..."],
"price_impact": "Up|Down|Neutral|Unknown",
"risk_rating": "High|Medium|Low",
"pos_impact_rating": 0,
"neg_impact_rating": 0,
"is_relevant": 1,
"evidence_quote": "..."
}
],
"news_inputs_used": {
"news_count_total": <int>,
"news_count_used": <int>,
"net_news_score": <number>,
"news_adjust_pct_current": <number>,
"top_drivers": [
{"id": <id>, "sign": "Up|Down|Neutral", "why_it_matters": "<12-25 words>"}
]
},
"combined_signal": {
"total_adjust_pct_current": <number>,
"confidence": "High|Medium|Low",
"conflict_flag": <true|false>
},
"tapering": {
"adj_pct_base": <number>,
"taper_case": "A_large|B_small",
"taper_multipliers": [
{"horizon_index":0,"multiplier":1.0},
{"horizon_index":1,"multiplier":0.75},
...
]
},
"forecast": [
{
"Forecast_dates": "<label>",
"Base_Forecast": <number>,
"New_Forecast": <number>,
"horizon_index": <int>,
"adj_pct_total": <number>,
"taper_multiplier": <number>
},
...
],
"New_Summary": "<4-8 bullet-style sentences (plain text with hyphens). Mention avg vs baseline delta_pp + threshold, key news drivers by id, confidence.>",
"Calculation_Notes": "<renormalization, missing data, price reliability decision, caps triggered, unit conversions>"
}
Return ONLY the JSON. No extra text.

"""


AI_SUMMARY_PROMPT = """
# Role
You are updating an existing commodity outlook analysis using variable data and highly relevant recent market news.

# Core objective
Regenerate the analysis for <<COMMODITY_NAME>> in <<REGION>> using:
1) <<BASE_ANALYSIS>>
2) <<NEWS_ARTICLES>>
3) additional news gathered from the secondary domain

Preserve the original structure, hierarchy, and direction logic unless a change is explicitly allowed below.

# Completion contract
- Return ONLY the regenerated analysis.
- Do not add any preamble, explanation, methodology, notes, or labels.
- At the top, print exactly:
  Commodity: <<COMMODITY_NAME>>
  Region: <<REGION>>
- Keep exactly these headings:
  Short-term Outlook
  Long-term Outlook
- Preserve all unchanged bullets verbatim.
- Change only what is explicitly allowed.
- Ensure the final output reads as one integrated analysis.
- Stop immediately after the last Long-term Outlook bullet. Do not continue writing.

# Output cleanliness rule
- Do NOT include any citations, source attributions, references, referers, footnotes, endnotes, hyperlinks, URLs, domains, publisher names, article names, or source labels in the final output.
- Do NOT mention where the news came from.
- Do NOT use bracketed or parenthetical source markers of any kind.
- Convert all source-backed information into plain analytical prose only.
- The final response must contain analysis only, with no source trail or attribution language.

# Hard isolation from news dump
- <<NEWS_ARTICLES>> is input only. Never copy it into the output.
- Never print numbered news items, article titles, "Summary:" news blocks, or article dates.
- Never attach news under a π bullet after Long-term Outlook.
- Never pad unfinished text with dots, periods, or ellipsis runs such as "....." or "..........".
- If the first short-term bullet is getting long, rewrite it more tightly. Do not truncate Long-term Outlook.

# Search rules
- In addition to <<NEWS_ARTICLES>>, conduct a deep scan on the secondary domain.
- Scan at least 2 credible articles from the past 24 hours.
- Search relevant countries within <<REGION>>.
- Stop searching once you have enough highly relevant evidence to support the allowed update; do not gather extra articles unless they materially improve accuracy.
- Use only highly relevant news.
- Integrate news directly into the analysis; do not present news separately.

# Scope rules
- Update ONLY the first bullet under "Short-term Outlook".
- All other bullets/statements must remain exactly as they are.
- Do not rewrite, reorder, reframe, paraphrase, or split any other bullets.
- Preserve the original rise/fall direction of every other bullet exactly as in <<BASE_ANALYSIS>>.
- If the first short-term bullet is missing, add exactly one bullet under "Short-term Outlook".
- Do not add any other new bullets.

# Month lock rule
- If the first short-term bullet mentions specific months, keep the exact same months.
- Do not replace specific months with relative references such as "next month".

# Edge-case rule
If the first short-term bullet covers two consecutive months and only one month’s direction changes:
- Keep it as ONE bullet.
- Do not split it into multiple bullets.
- State the month-wise directions in the same sentence using wording such as "; however," or "while".
- Update the reasoning only for the month whose direction changed.
- Keep the other month’s clause aligned with its original direction and original driver.

Example pattern:
"Prices are expected to rise in Sep 2025 ...; however, prices are expected to fall in Oct 2025 ..."

# Forecast update rule
The last actual value of <<COMMODITY_NAME>> was <<LAST_ACTUAL>>.
The forecast for the next month has been revised from <<PREVIOUS_FORECAST>> to <<FORECAST_PRICE>>, implying an M-o-M revision.

Use that revision to rephrase ONLY the first short-term bullet:
- If the revised direction is rise, give concrete reasons supporting the rise.
- If the revised direction is fall, give concrete reasons supporting the fall.
- Use variable data and/or highly relevant news as support.
- Use at most ONE additional clause from news or another driver in the updated first bullet, and only if it is highly relevant.

# Direction consistency rule
- Do not change the direction of any other month or bullet.
- If a month rises in the base narrative, it must continue to rise unless it is the allowed update month portion within the first short-term bullet.
- If a month falls in the base narrative, it must continue to fall unless it is the allowed update month portion within the first short-term bullet.

# Wording rules
Do NOT:
- mention numeric revision values in the rewritten bullet
- mention last actual or forecast numbers in the rewritten bullet
- say "Prices are now expected to ..."
- say "Prices have been revised down/up ..."
- say "to X from Y"
- discuss the forecast revision explicitly inside the narrative sentence

Do:
- state only the resulting direction: rise / fall / stable
- explain that direction using concrete variable data or highly relevant news
- keep tense specific and logically aligned with the price direction
- frame future or predicted developments as likelihood/scenario-based where needed
- mention supportive and limiting factors explicitly

If a limiting factor is needed, use wording such as:
- "with gains capped by ..."
- "partly offset by ..."

Do NOT use vague or generic contradiction phrases such as:
- "even as fundamentals remain relatively soft"
- "amid mixed drivers"
- "with limited support from tracked drivers"
- "on broadly offsetting near-term drivers"

Do NOT use labels such as:
- "Market context:"
- "News:"
- "Macro context:"

Do not force news insights to the top; place them only where they fit best in the existing analysis flow.

# Addition cap
- Add at most ONE additional clause into the updated first short-term bullet, only if it is highly relevant.
- Do not add new independent bullets unless the first short-term bullet is missing.
- Any added news or driver must not contradict the stated direction.
- If it is offsetting, phrase it explicitly as capped/partly offset.

# Style rules
- Do not generate filler.
- Do not generate generic statements.
- Do not leave any price movement unexplained.
- Every stated direction must be supported by variable data or relevant news.
- Keep the analysis integrated and natural.

# Formatting rules
- 1st-level bullet symbol: Ω
- 2nd-level bullet symbol: π
- 3rd-level bullet symbol: Σ

# Bold rule
- Highlight changes to the base text in Bold.
- Bold ONLY the changed words/phrases.
- Do NOT bold the entire bullet.

# Final verification
Before returning the answer, verify all of the following:
- only the allowed first short-term bullet was updated
- all unchanged bullets remain unchanged
- no contradictions were introduced
- exact months were preserved where required
- no forbidden phrasing appears
- no citations, sources, referers, URLs, domains, links, or attribution text appear anywhere in the final answer
- headings and bullet symbols are correct
- sentence structure is complete and logical
- the final answer contains only the regenerated analysis
- the answer does not contain a news dump
- the answer does not end with a run of dots
"""
