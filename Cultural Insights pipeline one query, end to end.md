# Cultural Insights pipeline: one query, end to end

Nov 25, 2026 · @Umamaheswari Azhakesan

## Big picture

A campaign run is two independent notebooks reading the same query, and a third that runs only when someone edits the themes. They share nothing in memory; each reads from and writes to one ADLS folder per campaign.

&#91;embedded content: pipeline flow · 3 notebooks, 2 output files\]

Notebooks 1 and 3 can run in parallel because neither reads the other's output. Notebook 2 (dashed) needs the Excel file from notebook 1 and replaces it. An upstream service, not covered here, fetches the Brandwatch mentions and saves `brandwatch-mention.json` into the folder before notebook 1 starts.

A theme is a cluster of related keywords with a short editorial name written by gpt-4o-mini. Each run starts with 13 clusters and keeps the ones that at least 30 mentions map to.

## The example run

The run traced here is the "Drinking and Fitness" campaign for the UK over the last 32 days, written to the folder `A_CARLS/6b06e3b6f34a4d3feeeaad90/`.

| Parameter | Value | Used by |
| --- | --- | --- |
| `campaign_focus` | Drinking and Fitness | Notebook 1 |
| `query` | Boolean query: run club, hyrox and fitness-community terms, with a NOT block of sales, hiring and spam terms | Notebooks 1 and 3 |
| `location` | GBR | Notebooks 1 and 3 |
| `dateRange` | 32 | Notebook 1 (GumGum only) |
| `language` | en | Notebook 1 |
| `isGumgumData` | true | Notebook 1 |
| `file_name` | brandwatch-mention.json | Notebook 1 |
| `folder_path` | A\_CARLS/6b06e3b6f34a4d3feeeaad90/ | Notebooks 1 and 3 |
| `env` | prod-g1ds | Notebook 3 only; notebooks 1 and 2 always use prod storage |

The query has five positive groups joined by OR:

1. Run club terms: "run club", runclub, "running club", "run crew", #runclub, #runcrew, #runningcommunity
2. Fitness community terms: hyrox, #hyrox, "fitness community", "social fitness", "group workout", "workout club"
3. Friend terms: "fitness friends", "gym friends", "workout friends", "training together"
4. (running OR runners OR jogging) AND (community OR social OR friends OR meetup OR club)
5. (fitness OR workout OR exercise OR training) AND (community OR social OR friends OR group)

It then excludes 41 terms such as sale, discount, giveaway, hiring, "link in bio", scam and nsfw.

## Step 1: Brandwatch analysis

Notebook 1 turns the raw mentions into themes with scores and writes `brandwatch-mention.xlsx` to the campaign folder. It discovers the themes itself, so no separate clustering run is needed for a first pass.

1. **Setup.** `language=en` loads the spaCy model `en_core_web_lg` (keyword extraction) and the sentence-embedding model `all-MiniLM-L6-v2` (turns text into numeric vectors). Both come from ADLS, not the internet. A 2-hour deadline and per-call timeouts guard against hangs.
2. **Load Brandwatch mentions.** Reads `brandwatch-mention.json` from the folder, keeps the first 2,000 rows, then drops rows with a blank or duplicate title.
3. **Clean the text.** Title, snippet and full text are merged into one description. URLs, HTML, numbers, punctuation and non-ASCII characters are removed and the text is lowercased.
4. **Extract keywords per mention.** spaCy keeps named entities (organisations, people, places, products, events), noun phrases of up to 3 words, and single nouns.
5. **Pull GumGum pages.** Runs because `isGumgumData=true`.
   - `GBR` maps to GumGum country `GB`; `dateRange=32` becomes "processed in the last 32 days"; language must be `en`.
   - The query is split into 169 tokens and rebuilt as a SQL filter of about 2,400 characters. Each term becomes `KEYWORDS LIKE '%"run club"%'`, so it matches a page's keyword tags, not its free text.
   - AND groups and the NOT block are kept. Hashtags lose the `#`, so `#runclub` and `runclub` are one condition.
   - Up to 2,000 pages are returned, newest first.
   - Fewer than 200 rows across Brandwatch and GumGum stops the run with an error. Fewer than 30 GumGum rows means GumGum is skipped without an error.
   - GumGum sentiment is set from positive minus negative score: above 0.05 is positive, below -0.05 is negative, otherwise neutral.
   - The GumGum rows are appended to the Brandwatch rows.
6. **Pool the keywords.** All keywords from all rows are deduplicated. Keywords over 5 words, over 40 characters, or with any word over 12 characters are dropped.
7. **Build the themes (clustering step 1).**
   - Every keyword is embedded and KMeans groups them into 13 clusters.
   - For each cluster, the keywords closest to its centre are kept: 3% of the keyword pool, rounded down to the hundred, with a floor of 100 and a cap of 1,250.
   - gpt-4o-mini picks 50 of those and writes a 2 to 5 word editorial label. If the reply is not valid JSON, it retries asking for 40, then 30. A cluster that fails all three is dropped.
8. **Assign mentions to themes (clustering step 2).** Each mention's keywords and each theme's keywords become spaCy vectors. The two most similar themes are stored as `topTopic1` and `topTopic2`.
9. **Co-mention matrix.** Up to 750 keywords (theme keywords first, then the most frequent others). Each pair is scored by Jaccard: mentions containing both, divided by mentions containing either.
10. **Top 10 keywords.** The 10 matrix keywords most similar in meaning to "Drinking and Fitness".
11. **Score each theme.**
    - Volume: mentions with the theme as first topic and as second topic. Themes with fewer than 30 in total are removed.
    - Growth: gpt-4o-mini rates attention, growth potential and novelty from 1 to 5; the weighted score (0.4, 0.4, 0.2) is rescaled to roughly 1.2 to 4.8 with a 0.4 minimum gap between themes.
    - Relevance: share of the theme's mentions whose text contains the campaign focus, rescaled the same way.
    - Sentiment split, top 4 media types plus "others", and top 5 domains, counted per theme.
12. **Top 5 mentions per theme.** Ranked by the average of two similarities: mention to theme keywords, and mention to "Drinking and Fitness".
13. **Write the output.** `A_CARLS/6b06e3b6f34a4d3feeeaad90/brandwatch-mention.xlsx`, replacing any existing file.

| Sheet | Contents |
| --- | --- |
| `mentions_data` | One row per mention with keywords, `topTopic1`, `topTopic2` |
| `topics` | One row per theme: keywords, volumes, growth, relevance, sentiment, media types, domains, top mentions |
| `comention` | Keyword by keyword Jaccard matrix |
| `top_10_keywords` | Keywords closest to the campaign focus |
| `gumgum_top_keywords` | 20 most frequent GumGum keywords |
| `top_domains_by_volume` | Top 5 GumGum domains by page count |
| `top_domains_by_impressions` | Top 5 GumGum domains by impressions |

## Step 2: Manual clustering

Notebook 2 does not discover themes. It takes an edited list of themes and re-sorts the existing mentions into them, so it only makes sense after notebook 1 has produced the Excel file. That it runs when a user edits themes is an inference from its inputs; the job definition was not in the files reviewed.

For this campaign it would be called with `folder_path=A_CARLS/6b06e3b6f34a4d3feeeaad90/` and `campaign_focus=Drinking and Fitness`. The `file_name` parameter is ignored because both input names are hardcoded.

1. **Read two files from the folder.** `topics-cluster-payload.json` holds the edited theme names and their keywords. `brandwatch-mention.xlsx` supplies the mentions, the co-mention matrix and the top 10 keywords from step 1.
2. **Re-assign every mention.** Each mention's keywords are compared with each theme's name plus keywords. A small penalty on themes that already hold many mentions spreads the assignments more evenly. The top two become the new `topTopic1` and `topTopic2`.
3. **Recompute the scores.** Volume, the 30-mention cut-off, growth, relevance, sentiment, media types, domains and top 5 mentions, using the same rules as step 1.
4. **Overwrite the Excel file.** The `mentions_data` and `topics` sheets are rebuilt. The `comention` and `top_10_keywords` sheets are copied through unchanged, and the three GumGum sheets are not written back.

| Difference from notebook 1 | Notebook 1 | Notebook 2 |
| --- | --- | --- |
| Where themes come from | KMeans plus gpt-4o-mini | The edited JSON payload |
| Language support | 6 languages | English models only |
| Assignment | Plain top-2 similarity | Top-2 with a balancing penalty, so row order affects results |
| Model loading | From ADLS, offline | Downloaded at run time |
| Hang protection | 2-hour deadline and timeouts | None |

## Step 3: Google insights

Notebook 3 asks the Google Ads Audience Insights API who the UK audience for these topics is and writes `GoogleAudienceInsights.json` to the same folder. It needs only `query`, `location` and `folder_path`, so it does not depend on steps 1 or 2.

1. **Reduce the query to search terms.** The whole NOT block is removed. Every remaining word or quoted phrase becomes its own term, deduplicated, with AND and OR discarded. This query yields 28 terms:
   - run club, runclub, running club, run crew, runcrew, runningcommunity
   - hyrox, fitness community, social fitness, group workout, workout club
   - fitness friends, gym friends, workout friends, training together
   - running, runners, jogging, community, social, friends, meetup, club
   - fitness, workout, exercise, training, group
2. **Resolve the location.** `GBR` maps to Google geo ID `2826`.
3. **Look up Knowledge Graph entities.** One call sends all 28 terms as a single string; if Google rejects it, the run carries on. Then one call per term, 28 more. Up to 3 entities are kept per term. The run stops if 6 or more term lookups error, or if nothing resolves at all.
4. **Choose up to 5 entity IDs.** The notebook walks the terms in order and takes one entity from each until 5 are chosen, skipping duplicates. For this query the first terms to resolve (the run club group) fill the slots first.
5. **Audience composition.** The baseline is everyone in the UK. The target is UK users interested in any of the 5 entities. Google returns gender, age range, parental status, affinity interests, in-market segments and YouTube channels for the target against the baseline.
6. **Suggested targeting.** Google proposes audiences; the notebook keeps the top 2 by index and the top 2 by potential YouTube reach.
7. **Shape the output.** Because `env=prod-g1ds`, the top 30 affinity and top 30 in-market segments are kept (10 in other environments), plus the top 6 YouTube channels and the YouTube categories with at least 2 channels. Keys are converted to camelCase.
8. **Write the output.** `A_CARLS/6b06e3b6f34a4d3feeeaad90/GoogleAudienceInsights.json`, replacing any existing file.

If the run stops for any reason (no locations, no entities, no insights data), it posts the reason to a Teams channel and the job fails.

## What this example exposes

Tracing this query through the code surfaced five things worth checking. The first two change what the user sees for this campaign.

| # | Finding | Effect on this run | Check or fix |
| --- | --- | --- | --- |
| 1 | Relevance looks for the campaign focus as one literal string. "Drinking and Fitness" becomes "drinkingandfitness". | Almost no mention contains it, so every theme scores 0. The 0.4 minimum-gap rule then spreads the ties into 1.2, 1.6, 2.0 and upward in arbitrary order. | Compare the `relevanceScore` column with theme content in the output file. Multi-word focuses need token or embedding matching. |
| 2 | Step 3 drops the AND logic. | "community", "social", "friends", "club" and "group" become standalone terms. They are late in the list, so they only take a slot if earlier terms fail to resolve. | Read the "Selected topic combinations" lines in the notebook 3 run log. |
| 3 | `GBR` maps to GumGum country `GB`; a second entry mapping it to `UK` is never reached. | If the GumGum table stores `UK`, zero pages return and the run continues on Brandwatch data alone, without an error. | Check distinct `country` values in the GumGum view. |
| 4 | Secrets are hardcoded: the Azure OpenAI key in notebooks 1 and 2, the Google Ads developer token in notebook 3. | Anyone with notebook access can read them. | Move both to the Databricks secret scope and rotate them. |
| 5 | A growth reply that fails to parse is swallowed by a broad `except`. | That theme gets the default growth score of 2.5 with only a log line. | Search the run log for "Error in Growth". |

Finding 1 follows from the code alone and has not been checked against an output file. Findings 2 and 3 depend on what Google and the GumGum table return for this query.
