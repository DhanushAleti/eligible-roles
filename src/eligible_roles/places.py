"""Turn free-text locations into ISO country codes.

Written as whole-word matching because substring matching reads "Indianapolis" as India.
Unknown places return nothing, and the gate treats nothing as a question.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

_COUNTRIES = {
    "IN": "india|bharat",
    "US": "united states|united states of america|usa|u s a|us|u s",
    "GB": "united kingdom|uk|u k|england|scotland|wales|great britain|northern ireland",
    "CA": "canada",
    "SG": "singapore",
    "HK": "hong kong",
    "CN": "china",
    "JP": "japan",
    "KR": "south korea|korea",
    "TW": "taiwan",
    "AU": "australia",
    "NZ": "new zealand",
    "DE": "germany|deutschland",
    "FR": "france",
    "NL": "netherlands|the netherlands|holland",
    "BE": "belgium",
    "LU": "luxembourg",
    "CH": "switzerland|schweiz",
    "AT": "austria|osterreich",
    "IE": "ireland",
    "ES": "spain|espana",
    "PT": "portugal",
    "IT": "italy|italia",
    "SE": "sweden",
    "NO": "norway",
    "DK": "denmark",
    "FI": "finland",
    "PL": "poland|polska",
    "CZ": "czechia|czech republic",
    "HU": "hungary",
    "RO": "romania",
    "BG": "bulgaria",
    "GR": "greece",
    "RS": "serbia",
    "HR": "croatia",
    "SK": "slovakia",
    "SI": "slovenia",
    "EE": "estonia",
    "LV": "latvia",
    "LT": "lithuania",
    "UA": "ukraine",
    "CY": "cyprus",
    "MT": "malta",
    "TR": "turkey|turkiye",
    "IL": "israel",
    "AE": "united arab emirates|uae|u a e",
    "SA": "saudi arabia",
    "QA": "qatar",
    "EG": "egypt",
    "ZA": "south africa",
    "NG": "nigeria",
    "KE": "kenya",
    "GH": "ghana",
    "MA": "morocco",
    "BR": "brazil|brasil",
    "MX": "mexico",
    "AR": "argentina",
    "CL": "chile",
    "CO": "colombia",
    "PE": "peru",
    "UY": "uruguay",
    "CR": "costa rica",
    "ID": "indonesia",
    "MY": "malaysia",
    "TH": "thailand",
    "VN": "vietnam|viet nam",
    "PH": "philippines",
    "PK": "pakistan",
    "BD": "bangladesh",
    "LK": "sri lanka",
    "NP": "nepal",
}

_CITIES = {
    "IN": "bengaluru|bangalore|mumbai|delhi|new delhi|gurugram|gurgaon|noida|hyderabad|chennai|pune|"
    "kolkata|ahmedabad|jaipur|kochi|coimbatore|indore|chandigarh|trivandrum|thiruvananthapuram|"
    "gandhinagar|vadodara|mysuru|mysore|telangana|karnataka|maharashtra|tamil nadu|haryana|"
    "uttar pradesh|gujarat|kerala|goa",
    "US": "new york|new york city|nyc|san francisco|sf|bay area|los angeles|seattle|boston|chicago|"
    "austin|dallas|houston|atlanta|denver|miami|philadelphia|san diego|san jose|palo alto|"
    "mountain view|menlo park|sunnyvale|santa clara|redwood city|cupertino|san mateo|bellevue|"
    "pittsburgh|washington dc|brooklyn|manhattan|minneapolis|detroit|phoenix|nashville|raleigh|"
    "salt lake city|silicon valley",
    "GB": "london|manchester|edinburgh|cambridge uk|oxford|bristol|leeds|glasgow|belfast",
    "CA": "toronto|vancouver|montreal|ottawa|waterloo|calgary|edmonton|ontario|quebec|"
    "british columbia|alberta|manitoba|nova scotia|saskatchewan",
    "CN": "shanghai|beijing|shenzhen|hangzhou|guangzhou",
    "JP": "tokyo|osaka|kyoto",
    "KR": "seoul",
    "TW": "taipei|hsinchu",
    "AU": "sydney|melbourne|brisbane|perth|canberra|adelaide",
    "NZ": "auckland|wellington",
    "DE": "berlin|munich|munchen|hamburg|frankfurt|cologne|koln|stuttgart|dusseldorf|heidelberg",
    "FR": "paris|lyon|toulouse|grenoble|sophia antipolis",
    "NL": "amsterdam|rotterdam|eindhoven|utrecht|the hague|delft",
    "BE": "brussels|leuven|ghent",
    "CH": "zurich|geneva|lausanne|basel|zug",
    "AT": "vienna|wien",
    "IE": "dublin|cork",
    "ES": "madrid|barcelona|valencia",
    "PT": "lisbon|lisboa|porto",
    "IT": "milan|milano|rome|turin",
    "SE": "stockholm|gothenburg",
    "NO": "oslo",
    "DK": "copenhagen|aarhus",
    "FI": "helsinki",
    "PL": "warsaw|krakow|wroclaw|gdansk",
    "CZ": "prague|brno",
    "HU": "budapest",
    "RO": "bucharest|cluj",
    "BG": "sofia",
    "GR": "athens",
    "RS": "belgrade",
    "EE": "tallinn",
    "LT": "vilnius",
    "LV": "riga",
    "TR": "istanbul",
    "IL": "tel aviv|jerusalem|haifa",
    "AE": "dubai|abu dhabi",
    "SA": "riyadh",
    "QA": "doha",
    "BR": "sao paulo|rio de janeiro",
    "MX": "mexico city|guadalajara",
    "AR": "buenos aires",
    "CL": "santiago",
    "CO": "bogota|medellin",
    "ID": "jakarta",
    "MY": "kuala lumpur|penang",
    "TH": "bangkok",
    "VN": "hanoi|ho chi minh city|ho chi minh",
    "PH": "manila|makati|taguig",
    "NG": "lagos",
    "KE": "nairobi",
    "ZA": "cape town|johannesburg",
    "EG": "cairo",
}

# Names that are also a country or a common word are left to the two-letter code or "United States".
_US_STATES = (
    "alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|hawaii|idaho|"
    "illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|"
    "mississippi|missouri|montana|nebraska|nevada|new hampshire|new jersey|new mexico|"
    "north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island|south carolina|"
    "south dakota|tennessee|texas|utah|vermont|virginia|washington|west virginia|wisconsin|wyoming"
)
_US_CODES = [
    "AL",
    "AK",
    "AZ",
    "AR",
    "CA",
    "CO",
    "CT",
    "DE",
    "FL",
    "GA",
    "HI",
    "ID",
    "IL",
    "IN",
    "IA",
    "KS",
    "KY",
    "LA",
    "ME",
    "MD",
    "MA",
    "MI",
    "MN",
    "MS",
    "MO",
    "MT",
    "NE",
    "NV",
    "NH",
    "NJ",
    "NM",
    "NY",
    "NC",
    "ND",
    "OH",
    "OK",
    "OR",
    "PA",
    "RI",
    "SC",
    "SD",
    "TN",
    "TX",
    "UT",
    "VT",
    "VA",
    "WA",
    "WV",
    "WI",
    "WY",
    "DC",
]
_CA_CODES = ["ON", "QC", "BC", "AB", "MB", "SK", "NS", "NB", "NL", "PE"]


def _words(pattern: str) -> re.Pattern[str]:
    return re.compile(rf"\b(?:{pattern})\b")


_COUNTRY_RE = {code: _words(p) for code, p in _COUNTRIES.items()}
_CITY_RE = {code: _words(p) for code, p in _CITIES.items()}
_STATE_RE = _words(_US_STATES)
_US_CODE_RE = re.compile(rf",\s*(?:{'|'.join(_US_CODES)})\b")
_CA_CODE_RE = re.compile(rf",\s*(?:{'|'.join(_CA_CODES)})\b(?:,\s*CA\b)?")


def _plain(text: str) -> str:
    text = re.sub(r"\bus\b", " ", text).replace("ł", "l")  # "contact us" is not the US
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", ascii_text.lower()).strip()


def _one(text: str) -> set[str]:
    plain = _plain(text)
    named = {code for code, rx in _COUNTRY_RE.items() if rx.search(plain)}
    if named:
        return named
    if _CA_CODE_RE.search(text):
        return {"CA"}
    if _US_CODE_RE.search(text) or _STATE_RE.search(plain):
        return {"US"}
    cities = {code for code, rx in _CITY_RE.items() if rx.search(plain)}
    # "London, Ontario": the province settles which London it is.
    return {"CA"} if {"CA", "GB"} <= cities and "ontario" in plain else cities


@lru_cache(maxsize=20_000)
def _countries(text: str) -> frozenset[str]:
    parts = re.split(r"\s+or\s+|\s+and\s+|[;|/•\n]", text)
    return frozenset(code for part in parts for code in _one(part))


def countries(text: str) -> set[str]:
    return set(_countries(text))
