"""Curated public English RSS/Atom candidates; enrollment is not permission approval.

No network access at installation. Publisher feed directories/terms were checked
where accessible; direct feed availability and intended-use rights are unverified.
"""
from dataclasses import asdict, dataclass

from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy import select

from app.audit import record
from app.models import Source


@dataclass(frozen=True)
class Feed:
    name: str
    url: str
    publisher: str
    source_kind: str
    focus: str
    region: str
    info_url: str
    caution: str
    interval_seconds: int = 3600


REVIEW = "Check automated storage, attribution, retention and intended-use rights before approval."
PERSONAL = "Publisher limits RSS use to personal/non-commercial use; obtain separate permission for enterprise use."
OFFICIAL = "Official institutional perspective; check reuse terms, attribution and third-party material."
CANDIDATE = "Candidate endpoint; confirm the current feed URL and publisher terms before collection."
NIST = "https://www.nist.gov/coo/nist-rss-feeds"
EUROSTAT = "https://ec.europa.eu/eurostat/en/web/rss/"
IE = "https://indianexpress.com/rss/"
WHO = "https://www.afro.who.int/rss-feeds"
YONHAP = "https://en.yna.co.kr/channel/index"
FED = "https://www.federalreserve.gov/feeds/feeds.htm"

# Group related feeds under the same publisher label; labels are not proof of independence.
CATALOG = (
    Feed("BBC World", "https://feeds.bbci.co.uk/news/world/rss.xml", "BBC", "news",
         "World affairs", "Global / UK", "https://operations.bbc.co.uk/platform/feeds/NewsHeadlinesWorldEdition.htm", REVIEW, 1800),
    Feed("Guardian World", "https://www.theguardian.com/world/rss", "Guardian News & Media", "news",
         "World affairs", "Global / UK", "https://www.theguardian.com/help/feeds", PERSONAL, 1800),
    Feed("Al Jazeera English", "https://www.aljazeera.com/xml/rss/all.xml", "Al Jazeera Media Network", "news",
         "World affairs", "Global / Middle East", "https://www.aljazeera.com/terms-and-conditions/", CANDIDATE, 1800),
    Feed("CNA Asia", "https://www.channelnewsasia.com/api/v1/rss-outbound-feed?_format=xml&category=6511",
         "Mediacorp", "news", "World affairs", "Southeast Asia", "https://www.channelnewsasia.com/rssfeeds", PERSONAL, 1800),
    Feed("Indian Express India", "https://indianexpress.com/section/india/feed/", "Indian Express", "news",
         "World affairs", "South Asia", IE, PERSONAL, 1800),
    Feed("Indian Express World", "https://indianexpress.com/section/world/feed/", "Indian Express", "news",
         "World affairs", "Global / India", IE, PERSONAL, 1800),
    Feed("Yonhap News", "https://en.yna.co.kr/RSS/news.xml", "Yonhap News Agency", "news",
         "World affairs", "East Asia", YONHAP, REVIEW, 1800),
    Feed("Yonhap North Korea", "https://en.yna.co.kr/RSS/nk.xml", "Yonhap News Agency", "news",
         "World affairs", "Korean peninsula", YONHAP, REVIEW),
    Feed("NDTV India", "https://feeds.feedburner.com/ndtvnews-india-news", "NDTV", "news",
         "World affairs", "South Asia", "https://www.ndtv.com/rss", PERSONAL + " Confirm feed URL.", 1800),
    Feed("SCMP China", "https://www.scmp.com/rss/4/feed", "South China Morning Post", "news",
         "World affairs", "East Asia", "https://www.scmp.com/feed-rss", CANDIDATE, 1800),
    Feed("India PIB English", "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=1",
         "Government of India", "official", "Government and diplomacy", "South Asia",
         "https://www.pib.gov.in/Content/186_2_Copyright-Policy.aspx?lang=1&reg=5",
         "PIB permits accurate attributed reuse of its own material; exclude third-party content and confirm fetch rights."),
    Feed("UK Government", "https://www.gov.uk/search/news-and-communications.atom", "UK Government", "official",
         "Government and diplomacy", "Europe / UK", "https://www.gov.uk/help/terms-conditions", OFFICIAL),
    Feed("EU Council press releases", "https://www.consilium.europa.eu/en/rss/pressreleases.ashx",
         "Council of the European Union", "official", "Government and diplomacy", "Europe",
         "https://www.consilium.europa.eu/en/rss/", OFFICIAL),
    Feed("Canada National News", "https://api.io.canada.ca/io-server/gc/news/en/v2?atomtitle=National+News&format=atom&orderBy=desc&pick=100&publishedDate%3E=2021-10-25&sort=publishedDate",
         "Government of Canada", "official", "Government and diplomacy", "North America",
         "https://www.canada.ca/en/news/subscribe-emails.html", OFFICIAL),
    Feed("UN News", "https://news.un.org/feed/subscribe/en/news/all/rss.xml", "United Nations", "official",
         "Government and diplomacy", "Global", "https://www.un.org/en/department-global-communications/news-media", CANDIDATE),
    Feed("UN Sustainable Development", "https://news.un.org/feed/subscribe/en/news/topic/sdgs/feed/rss.xml",
         "United Nations", "official", "Humanitarian and health", "Global",
         "https://www.un.org/en/department-global-communications/news-media", CANDIDATE),
    Feed("WTO news", "https://www.wto.org/library/rss/latest_news_e.xml", "World Trade Organization",
         "official", "Economy and trade", "Global", "https://www.wto.org/english/res_e/webcas_e/rss_e.htm",
         "WTO encourages attributed sharing of its news; confirm HTTPS endpoint and intended-use rights."),
    Feed("Federal Reserve", "https://www.federalreserve.gov/feeds/press_all.xml", "Federal Reserve Board", "official",
         "Economy and trade", "North America", FED, OFFICIAL),
    Feed("ECB press releases", "https://www.ecb.europa.eu/rss/press.html", "European Central Bank", "official",
         "Economy and trade", "Europe", "https://www.ecb.europa.eu/home/html/rss.en.html", OFFICIAL),
    Feed("US Labour Statistics", "https://www.bls.gov/feed/bls_latest.rss", "US Bureau of Labor Statistics", "official",
         "Economy and trade", "North America", "https://www.bls.gov/feed/", OFFICIAL),
    Feed("Reserve Bank of Australia", "https://www.rba.gov.au/rss/rss-cb-media-releases.xml", "Reserve Bank of Australia",
         "official", "Economy and trade", "Oceania", "https://www.rba.gov.au/updates/rss-feeds.html", OFFICIAL),
    Feed("Eurostat news releases",
         "https://ec.europa.eu/eurostat/en/search?_estatsearchportlet_WAR_estatsearchportlet_collection=CAT_PREREL&p_p_id=estatsearchportlet_WAR_estatsearchportlet&p_p_lifecycle=2&p_p_mode=view&p_p_resource_id=atom&p_p_state=maximized",
         "Eurostat", "official", "Economy and trade", "Europe", EUROSTAT, OFFICIAL),
    Feed("Reserve Bank of India", "https://rbi.org.in/pressreleases_rss.xml", "Reserve Bank of India", "official",
         "Economy and trade", "South Asia", "https://www.rbi.org.in/Scripts/rss.aspx", OFFICIAL),
    Feed("Bank of Japan", "https://www.boj.or.jp/en/rss/whatsnew.xml", "Bank of Japan", "official",
         "Economy and trade", "East Asia", "https://www.boj.or.jp/en/tips.htm", OFFICIAL),
    Feed("Bank of Canada", "https://www.bankofcanada.ca/content_type/press-releases/feed/", "Bank of Canada", "official",
         "Economy and trade", "North America", "https://www.bankofcanada.ca/rss-feeds/", OFFICIAL),
    Feed("BIS media releases", "https://www.bis.org/doclist/all_pressrels.rss", "Bank for International Settlements",
         "official", "Economy and trade", "Global", "https://www.bis.org/rss", OFFICIAL),
    Feed("US DOJ Antitrust press releases",
         "https://www.justice.gov/news/rss?field_component=376&require_all=0&search_api_language=en&show_public_archived=0&type%5B0%5D=image_gallery&type%5B1%5D=press_release&type%5B2%5D=speech&type%5B3%5D=youtube_video",
         "US Department of Justice", "official", "Economy and trade", "North America",
         "https://www.justice.gov/atr/news-feeds", OFFICIAL),
    Feed("US Energy Information Administration", "https://www.eia.gov/rss/todayinenergy.xml", "US EIA", "official",
         "Energy and environment", "North America / Global", "https://www.eia.gov/rss/", OFFICIAL),
    Feed("USGS National News", "https://www.usgs.gov/news/national-news-release/feed", "US Geological Survey", "official",
         "Energy and environment", "North America", "https://www.usgs.gov/news/rss-feeds", OFFICIAL),
    Feed("NIST Cybersecurity", "https://www.nist.gov/news-events/cybersecurity/rss.xml", "NIST", "official",
         "Cybersecurity and technology", "North America", NIST, OFFICIAL),
    Feed("NIST Information Technology", "https://www.nist.gov/news-events/information%20technology/rss.xml", "NIST", "official",
         "Cybersecurity and technology", "North America", NIST, OFFICIAL),
    Feed("NIST Energy", "https://www.nist.gov/news-events/energy/rss.xml", "NIST", "official",
         "Energy and environment", "North America", NIST, OFFICIAL),
    Feed("NASA JPL", "https://www.jpl.nasa.gov/feeds/news/", "NASA Jet Propulsion Laboratory", "research",
         "Cybersecurity and technology", "North America / Global", "https://www.jpl.nasa.gov/feeds/", OFFICIAL),
    Feed("WHO Africa press releases", "https://www.afro.who.int/rss/featured-news.xml", "World Health Organization", "official",
         "Humanitarian and health", "Africa", WHO, OFFICIAL),
    Feed("WHO Africa emergencies", "https://www.afro.who.int/rss/emergencies.xml", "World Health Organization", "official",
         "Humanitarian and health", "Africa", WHO, OFFICIAL),
)
BY_URL = {feed.url: feed for feed in CATALOG}


def catalog_details(url):
    feed = BY_URL.get(url)
    return asdict(feed) if feed else None


def catalog_status(session):
    registered = dict(session.execute(select(Source.url, Source.id)).all())
    return {"total": len(CATALOG), "registered": sum(feed.url in registered for feed in CATALOG),
            "feeds": [{**asdict(feed), "source_id": registered.get(feed.url)} for feed in CATALOG]}


def seed_catalog(session):
    """Insert absent exact URLs only, atomically; never re-enable or overwrite rows.

    Conflict-safe insertion handles simultaneous admin/CLI startup. Audit creation
    in the same transaction because Core inserts bypass ORM audit hooks.
    """
    dialect = session.get_bind().dialect.name
    insert = {"sqlite": sqlite_insert, "postgresql": postgres_insert}[dialect]
    added = 0
    for feed in CATALOG:
        stmt = insert(Source).values(
            name=feed.name, url=feed.url, publisher=feed.publisher, source_kind=feed.source_kind,
            connector_kind="rss", review_status="unreviewed", enabled=True, schedule_enabled=False,
            interval_seconds=feed.interval_seconds,
        ).on_conflict_do_nothing(index_elements=["url"]).returning(Source.id)
        sid = session.scalar(stmt)
        if sid is not None:
            record(session, "Source", sid, "create", {"catalog": True, "url": feed.url, "name": feed.name,
                                                     "review_status": "unreviewed"})
            added += 1
    session.commit()
    return {"total": len(CATALOG), "added": added, "already_registered": len(CATALOG) - added}
