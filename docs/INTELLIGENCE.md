# Intelligence engine: first baseline

The first version uses deterministic keyword matching to categorize article topics and estimate the tone of article text. It is intentionally **not** described as a trained model, a factual truth detector, or a measure of public opinion.

Each result retains its article URL and matched evidence terms. Aggregate reports show counts and source-domain diversity. This is a baseline for comparison with later trained models and analyst review.

## Known limitations
- Negation, irony, ambiguous terms, multilingual content and context are not modeled.
- A positive or negative article tone is not a measure of a population's opinion.
- Duplicate reporting across distinct URLs can skew trends.
- Summary text from feeds can be incomplete.
- No LLM-generated claims or unsupported predictions are produced.

Run tests with `python -m pytest -q`.
