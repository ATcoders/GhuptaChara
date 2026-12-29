# Source onboarding for geopolitical coverage

This is a discovery list, not an approved automatic crawler configuration. The
publisher's own RSS information pages were checked on 2026-12-29. Actual feed
downloads could not be tested from this restricted workspace. Do not assume
that RSS availability grants commercial redistribution rights.

| Candidate | Focus | Official discovery page |
| --- | --- | --- |
| WTO news | Trade, tariffs, trade-policy disputes | [WTO feeds and attribution guidance](https://www.wto.org/english/res_e/webcas_e/rss_e.htm) |
| European Central Bank | Monetary policy, economic conditions | [ECB feeds](https://www.ecb.europa.eu/home/html/rss.en.html) |
| Eurostat | Economic, energy, international-trade data releases | [Eurostat feeds](https://ec.europa.eu/eurostat/en/web/rss/) |
| U.S. Department of State travel information | Official travel-risk advisories (government perspective) | [Travel.State.Gov RSS](https://travel.state.gov/content/travel/en/rss.html) |

WTO explicitly encourages sharing its news with attribution as WTO news;
additional rights and commercial terms must be checked for the intended use.
Sources include institutional communications, not neutral or independent
confirmation of the events they describe.

## Onboarding process

1. Choose a publisher's explicitly offered English feed. Check its terms,
   permitted automated access, attribution, rate limits and commercial rights.
2. Record the publisher, feed URL, permission page/date, allowed content and
   license restrictions in the team's source register. Keep only permitted
   titles/excerpts and links; don't republish full articles by default.
3. Register the exact final HTTPS feed URL using the CLI. Do not bypass access
   controls, redirect errors or throttling.
4. Run a manual collection in a test database. Check source health, sample
   timestamps, excerpts, volume and repeat-run deduplication.
5. Approve the source only after these checks, and retest regularly. Suspend
   sources if terms change, timestamps become unreliable or the feed fails.
6. Build a balanced source set across regions, source types and editorial
   perspectives. A group of feeds from the same publisher is not independent
   corroboration.

For actual media-sentiment research, collect a defensible sample and validate
the annotation methodology. No social accounts, personal profiles, private
sources or engagement automation are part of this platform.
