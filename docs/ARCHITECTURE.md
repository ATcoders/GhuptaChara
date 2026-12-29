# Architecture (planned)

1. **Collectors:** permitted RSS/open-data adapters; manual run; per-source errors.
2. **Storage:** normalized source, article, topic, and collection-run records.
3. **Processing:** duplicate detection, topic relevance, traceable summaries and sentiment.
4. **Analytics:** daily baselines, change detection, narrative clusters, source diversity.
5. **Delivery:** FastAPI endpoints and accessible web dashboard with exports.

## Data safeguards
Keep provenance, collection timestamp, original publication timestamp, and source URL. Never infer population-level opinion from news volume. Label estimates and uncertainty. Do not scrape restricted content or bypass access controls.
