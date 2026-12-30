# Intelligence engine

The system uses an explainable English keyword/phrase baseline and retains
the matched terms for every article. The current report covers geopolitics,
security, economy, technology, climate, energy and humanitarian topics. Tone
is a lexical indicator from positive and negative words; no matched tone words
are identified as no signal in the brief. It does not resolve negation, irony,
stance, attribution, ambiguity or multilingual content.

The report uses publisher excerpts, descriptive statistics, source-linked
observations, comparable-source topic shares and bounded related-headline
groups. It does not fabricate a factual summary or forecast, verify claims,
measure social sentiment or establish coordination. See [analyst method](ANALYST_METHOD.md)
for the full workflow, limitations and validation gates.

The topic edge-case tests are curated fixtures, not an independent benchmark.
A trained local model requires a labeled benchmark and further evaluation.

## Research desk increment

Keyword tone now distinguishes mixed language; a title/excerpt boundary
cannot create a phrase match. The curated 30-item development set
(`evaluation/curated_topics.jsonl`) and `python -m app.evaluate` expose
multi-label metrics and errors. The set helped refine ambiguous keyword
matches and plural/phrase variants. It is not a held-out benchmark.
Publisher-balanced share, geographic/institutional mentions, textual
co-occurrence, data-quality diagnostics and evidence dossiers are documented
in [RESEARCH_DESK.md](RESEARCH_DESK.md).
