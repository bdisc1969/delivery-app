"""Route verification and the existing Bailey delivery calculations."""

import math
import re
from dataclasses import dataclass, replace
from decimal import Decimal

import requests


ORIGIN = "880 East Collin Raye Dr, De Queen, AR 71832"
MAPS_API = "https://maps.googleapis.com/maps/api"
PLACES_SEARCH = "https://places.googleapis.com/v1/places:searchText"
METERS_PER_MILE = 1609.34

FLAT_FEE_WITHIN_6_MILES = 25.00
BASE_FEE_BEYOND_6_MILES = 25.00
PER_MILE_RATE_BEYOND_6_MILES = 1.60
CURRENT_DIESEL_PRICE = 4.29
BASELINE_DIESEL_PRICE = 3.50
FUEL_COST_FACTOR = 0.20
FUEL_SURCHARGE_PER_MILE = max(
    0, (CURRENT_DIESEL_PRICE - BASELINE_DIESEL_PRICE) * FUEL_COST_FACTOR
)

AVERAGE_SPEED_MPH = 30
UNLOAD_TIME_MINUTES = 30
TIME_INCREMENT = 30
MAX_BLOCK_TIME = 480
MIN_BLOCK_TIME = 30

# Every single-trip truck in the previous app used the same price multiplier.
SINGLE_TRIP_MAX_WEIGHT = 33000
MULTI_TRIP_MULTIPLIER = 1.5

ADDRESS_HELP = (
    "Enter an address, place name, town, ZIP code or map pin."
)
STREET_MISMATCH = (
    "Google did not verify a match for the full street address. "
    "Correct the address or ask dispatch to verify it."
)
CITY_MISMATCH = (
    "Check the place name, add the town and state or ZIP, or paste a map pin."
)
VERIFY_UNAVAILABLE = "Street address verification is unavailable. Ask dispatch to verify the address."
ROUTE_ERROR = "Google could not return a driving route. Check the location or ask dispatch to verify it."

COORDINATE_NUMBER = r"[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)"
COORDINATES_PATTERN = re.compile(rf"({COORDINATE_NUMBER})(?: *, *| +)({COORDINATE_NUMBER})")
CITY_PATTERN = re.compile(r"[A-Za-z][A-Za-z .’'-]*")
LOCALITY_PATTERN = re.compile(r"(.+?)[ ,]+([A-Za-z]{2})(?:[ ,]+([0-9]{5})(?:-([0-9]{4}))?)?")
STREET_PATTERN = re.compile(r"(\d+[A-Za-z]?) (\S.*)")
STREET_WITH_OPTIONAL_ZIP = re.compile(r"(.+?)(?:[ ,]+([0-9]{5})(?:-([0-9]{4}))?)?")
DE_QUEEN = re.compile(r"\bde[ .-]*queen$", re.IGNORECASE)
ZIP_PATTERN = re.compile(r"([0-9]{5})(?:-[0-9]{4})?")
STATES = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR", "california": "CA",
    "colorado": "CO", "connecticut": "CT", "delaware": "DE", "district of columbia": "DC",
    "florida": "FL", "georgia": "GA", "hawaii": "HI", "idaho": "ID", "illinois": "IL",
    "indiana": "IN", "iowa": "IA", "kansas": "KS", "kentucky": "KY", "louisiana": "LA",
    "maine": "ME", "maryland": "MD", "massachusetts": "MA", "michigan": "MI", "minnesota": "MN",
    "mississippi": "MS", "missouri": "MO", "montana": "MT", "nebraska": "NE", "nevada": "NV",
    "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM", "new york": "NY",
    "north carolina": "NC", "north dakota": "ND", "ohio": "OH", "oklahoma": "OK", "oregon": "OR",
    "pennsylvania": "PA", "rhode island": "RI", "south carolina": "SC", "south dakota": "SD",
    "tennessee": "TN", "texas": "TX", "utah": "UT", "vermont": "VT", "virginia": "VA",
    "washington": "WA", "west virginia": "WV", "wisconsin": "WI", "wyoming": "WY",
}
STATE_CODES = set(STATES.values())
STATE_NAME = re.compile(
    rf"(?<=[ ,])({'|'.join(STATES)})(?=(?:[ ,]+[0-9]{{5}}(?:-[0-9]{{4}})?)?$)", re.IGNORECASE
)
AREA_LABEL = re.compile(
    rf"(?P<city>{CITY_PATTERN.pattern}), (?P<state>[A-Z]{{2}})(?: (?P<zip>[0-9]{{5}}))?, USA",
    re.IGNORECASE,
)
PLACE_TYPES = ("point_of_interest", "establishment", "premise", "park", "natural_feature", "campground")

DIRECTIONS = {
    "north": "n", "south": "s", "east": "e", "west": "w",
    "northeast": "ne", "northwest": "nw", "southeast": "se", "southwest": "sw",
}
SUFFIXES = {
    "avenue": "ave", "boulevard": "blvd", "circle": "cir", "court": "ct",
    "drive": "dr", "highway": "hwy", "lane": "ln", "parkway": "pkwy",
    "place": "pl", "road": "rd", "street": "st", "terrace": "ter", "trail": "trl",
}
ORDINALS = {
    "first": "1st", "second": "2nd", "third": "3rd", "fourth": "4th", "fifth": "5th",
    "sixth": "6th", "seventh": "7th", "eighth": "8th", "ninth": "9th", "tenth": "10th",
}


ROAD_TYPES = "|".join(sorted(SUFFIXES.keys() | SUFFIXES.values()))
ROAD_NUMBERS = ROAD_TYPES + "|route|rte|cr|fm|sh|us"
DIRECTION_WORDS = "|".join(sorted(DIRECTIONS.keys() | DIRECTIONS.values()))
STREET_AND_CITY = re.compile(
    rf"(?P<street>(?:(?:.* )?(?:(?:{ROAD_NUMBERS})\.? [0-9]+[A-Za-z]?|[A-Za-z]{{2}}-[0-9]+)"
    rf"|.+ (?:{ROAD_TYPES})\.?)(?: (?:{DIRECTION_WORDS})\.?)?) "
    rf"(?P<city>(?!(?:{DIRECTION_WORDS})\.?$){CITY_PATTERN.pattern})",
    re.IGNORECASE,
)


class QuoteUnavailable(Exception):
    def __init__(self, message, destination="", origin="", suggestion="", area=None):
        super().__init__(message)
        self.destination = destination
        self.origin = origin
        self.suggestion = suggestion
        self.area = area


class NoDestinationRoute(QuoteUnavailable):
    pass


@dataclass(frozen=True)
class Destination:
    text: str
    city: str
    state: str
    number: str = ""
    street: str = ""
    zip_code: str = ""
    zip_suffix: str = ""
    pin: bool = False
    search: str = ""


@dataclass(frozen=True)
class Route:
    destination: str
    miles: float
    estimate: str = ""
    suggestion: str = ""
    place_id: str = ""


def split_street_and_city(address):
    street, _, city = address.rpartition(",")
    street, city = street.strip(), city.strip()
    if not street:
        city = DE_QUEEN.sub("De Queen", city)
        split = STREET_AND_CITY.fullmatch(city)
        if split:
            street, city = split.group("street", "city")
        elif city.endswith(" De Queen"):
            prefix = city.removesuffix(" De Queen")
            if STREET_PATTERN.fullmatch(prefix):
                street, city = prefix, "De Queen"
    if DE_QUEEN.fullmatch(city):
        city = "De Queen"
    return street, city


def parse_destination(raw):
    if "|" in raw or len(raw) > 200 or any(ord(char) < 32 for char in raw):
        raise QuoteUnavailable(ADDRESS_HELP)
    cleaned = raw.strip()
    coordinate_text = cleaned[1:-1].strip() if cleaned.startswith("(") and cleaned.endswith(")") else cleaned
    coordinates = COORDINATES_PATTERN.fullmatch(coordinate_text)
    if coordinates:
        latitude, longitude = coordinates.groups()
        if Decimal(latitude).copy_abs() > 90 or Decimal(longitude).copy_abs() > 180:
            raise QuoteUnavailable(
                "Check the pin. Latitude must be between −90 and 90 and longitude between −180 and 180."
            )
        pin = f"{latitude.lstrip('+')},{longitude.lstrip('+')}"
        return Destination(pin, "", "", pin=True)

    address = " ".join(raw.split()).rstrip(" ,")
    address = re.sub(r"(?i)[ ,]+(?:us|usa|united states)$", "", address)
    address = STATE_NAME.sub(lambda match: STATES[match[0].casefold()], address)
    postal = ZIP_PATTERN.fullmatch(address)
    if postal:
        return Destination(address, "", "", zip_code=postal[1], search=address)

    locality = LOCALITY_PATTERN.fullmatch(address)
    if locality and locality[2].upper() in STATE_CODES:
        street_city, state, zip_code, zip_suffix = locality.groups(default="")
        state = state.upper()
    else:
        street_city, zip_code, zip_suffix = (
            STREET_WITH_OPTIONAL_ZIP.fullmatch(address).groups(default="") if address else ("", "", "")
        )
        state = ""

    street, city = split_street_and_city(street_city)
    street_match = STREET_PATTERN.fullmatch(street)
    if street_match and CITY_PATTERN.fullmatch(city):
        # De Queen is Bailey's home town. Other towns without a state are verified by Google.
        state = state or ("AR" if city == "De Queen" and not zip_code else "")
        number, route = street_match.groups()
        postal = f"{zip_code}-{zip_suffix}" if zip_suffix else zip_code
        text = ", ".join(part for part in (street, city, " ".join(filter(None, (state, postal))), "USA") if part)
        return Destination(text, city, state, number, route, zip_code, zip_suffix)

    # Send numbered entries with an unfamiliar or missing street suffix to Google intact.
    loose_street = STREET_PATTERN.fullmatch(street_city)
    final_word = street_city.rsplit(maxsplit=1)[-1] if street_city else ""
    may_end_in_town = final_word.isalpha() and final_word.casefold() not in DIRECTIONS.keys() | DIRECTIONS.values()
    if loose_street and (zip_code or may_end_in_town):
        number, street = loose_street.groups()
        return Destination(f"{address}, USA", "", state, number, street, zip_code, zip_suffix)

    if state and CITY_PATTERN.fullmatch(city):
        # Keep a place name ahead of an explicitly typed town, e.g. "City Hall, Wickes, AR".
        highway = re.search(rf"(?i)\b(?:{ROAD_NUMBERS}|[a-z]{{2}})[ -]\d+", street)
        search = address if street and not highway else ""
        return Destination(f"{city}, {state}, USA", city, state, zip_code=zip_code, search=search)

    # Coordinate-like or incomplete numbered inputs need a usable destination.
    if not re.match(r"[A-Za-z]", address) or re.match(
        r"(?i)^(?:nan|inf(?:inity)?)[ ,]", address
    ):
        raise QuoteUnavailable(ADDRESS_HELP)
    if not street and city == "De Queen" and not zip_code:
        return Destination("De Queen, AR, USA", city, "AR")
    return Destination(address, "", state, zip_code=zip_code, search=address)


def normalized_label(label):
    return " ".join(label.casefold().split())


def street_words(street):
    words = normalized_label(street).split()
    if not words:
        return ()
    words = [word.rstrip(".") for word in words]
    words[0] = DIRECTIONS.get(words[0], words[0])
    words[-1] = DIRECTIONS.get(words[-1], words[-1])
    has_trailing_direction = len(words) > 1 and words[-1] in DIRECTIONS.values()
    suffix_index = -2 if has_trailing_direction else -1
    words[suffix_index] = SUFFIXES.get(words[suffix_index], words[suffix_index])
    name_start = 1 if words[0] in DIRECTIONS.values() else 0
    if name_start + 1 == len(words) + suffix_index and words[suffix_index] in SUFFIXES.values():
        words[name_start] = ORDINALS.get(words[name_start], words[name_start])
    # Highway prefixes occur before the route number, e.g. "Highway 278 E".
    if words[0] == "highway":
        words[0] = "hwy"
    return tuple(words)


def street_name_matches(entered, returned):
    entered_words = street_words(entered)
    returned_words = street_words(returned)
    if entered_words == returned_words:
        return True
    if not returned_words:
        return False
    suffix = -2 if len(returned_words) > 1 and returned_words[-1] in DIRECTIONS.values() else -1
    if returned_words[suffix] not in SUFFIXES.values():
        return False
    suffix += len(returned_words)
    return entered_words == returned_words[:suffix] + returned_words[suffix + 1:]


def street_before_city(street_and_city, city):
    text = normalized_label(street_and_city)
    tail = f" {normalized_label(city)}"
    return text.removesuffix(tail) if city and text.endswith(tail) else ""


def maps_response(endpoint, api_key, params, error):
    try:
        response = requests.get(
            f"{MAPS_API}/{endpoint}/json",
            params={**params, "key": api_key, "language": "en"},
            timeout=(3, 8),
            allow_redirects=False,
        )
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError):
        # Request exceptions can contain the URL and API key.
        raise QuoteUnavailable(error) from None
    if not isinstance(data, dict):
        raise QuoteUnavailable(error)
    return data


def address_components(match):
    return {
        kind: (part["long_name"], part["short_name"])
        for part in match["address_components"]
        for kind in part["types"]
    }


def verify_street(destination, api_key):
    data = maps_response("geocode", api_key, {"address": destination.text}, VERIFY_UNAVAILABLE)
    if data.get("status") == "ZERO_RESULTS":
        raise QuoteUnavailable(STREET_MISMATCH)
    if data.get("status") != "OK":
        raise QuoteUnavailable(VERIFY_UNAVAILABLE)

    results = data.get("results")
    if not isinstance(results, list) or len(results) != 1:
        raise QuoteUnavailable(STREET_MISMATCH)
    label = ""
    area = None
    try:
        match = results[0]
        label = match["formatted_address"]
        if not isinstance(label, str) or not label.strip():
            raise ValueError
        place_id = match["place_id"]
        components = address_components(match)
        city = (components.get("locality") or components.get("postal_town") or ("", ""))[0]
        state = components["administrative_area_level_1"][1]
        in_state = state in STATE_CODES and (not destination.state or state == destination.state)
        entered_street = destination.street
        if destination.city:
            same_city = normalized_label(city) == normalized_label(destination.city)
        else:
            entered_street = street_before_city(entered_street, city)
            same_city = bool(entered_street)
            if same_city and in_state and components["country"][1] == "US" and CITY_PATTERN.fullmatch(city):
                area = (city, state)
        precision = match["geometry"]["location_type"]
        street_result = (
            isinstance(match["types"], list)
            and bool({"street_address", "premise", "subpremise"}.intersection(match["types"]))
            and precision in {"ROOFTOP", "RANGE_INTERPOLATED"}
            and isinstance(place_id, str) and re.fullmatch(r"[A-Za-z0-9_-]+", place_id)
            and components["country"][1] == "US"
            and in_state
            and re.fullmatch(r"[0-9]{5}", components["postal_code"][1])
            and (not destination.zip_code or components["postal_code"][1] == destination.zip_code)
            and components["street_number"][1].casefold() == destination.number.casefold()
            and (
                not destination.zip_suffix
                or components["postal_code_suffix"][1] == destination.zip_suffix
            )
        )
        same_street = (destination.city or same_city) and street_name_matches(entered_street, components["route"][0])
    except (AttributeError, KeyError, TypeError, ValueError):
        raise QuoteUnavailable(STREET_MISMATCH, label if isinstance(label, str) else "", area=area) from None
    exact_address = same_city and same_street
    partial = match.get("partial_match", False) is not False
    if not (street_result and exact_address and (not partial or not destination.city)):
        # Require a checked area and the original house number before suggesting a different address.
        suggest = street_result and not exact_address and (same_city or (destination.zip_code and same_street))
        raise QuoteUnavailable(STREET_MISMATCH, label, suggestion=label if suggest else "", area=area)
    estimate = ""
    if partial or precision == "RANGE_INTERPOLATED":
        estimate = "nearby"
    elif not destination.state and not destination.zip_code:
        estimate = "address"
    return f"place_id:{place_id}", label, estimate, area


def matrix_route(destination, api_key):
    data = maps_response(
        "distancematrix", api_key,
        {"origins": ORIGIN + ", USA", "destinations": destination, "mode": "driving"},
        ROUTE_ERROR,
    )
    if data.get("status") != "OK":
        raise QuoteUnavailable(ROUTE_ERROR)
    try:
        origin, = data["origin_addresses"]
        resolved, = data["destination_addresses"]
        row, = data["rows"]
        element, = row["elements"]
        if element["status"] in {"NOT_FOUND", "ZERO_RESULTS"}:
            raise NoDestinationRoute(ROUTE_ERROR)
        if not all(isinstance(label, str) and label.strip() for label in (origin, resolved)):
            raise ValueError
        if element["status"] != "OK":
            raise ValueError
        meters = element["distance"]["value"]
        if type(meters) is not int or meters < 0:
            raise ValueError
    except (IndexError, KeyError, TypeError, ValueError):
        raise QuoteUnavailable(ROUTE_ERROR) from None
    return origin, resolved, meters / METERS_PER_MILE


def checked_route(route_target, api_key):
    origin, resolved, miles = matrix_route(route_target, api_key)
    # Compare whole display strings. Distance Matrix has no address component metadata.
    origin_labels = {
        ORIGIN + ", USA",
        "880 E Collin Raye Dr, De Queen, AR 71832, USA",
        "880 East Collin Raye Drive, De Queen, AR 71832, USA",
        "880 E Collin Raye Drive, De Queen, AR 71832, USA",
    }
    if normalized_label(origin) not in {normalized_label(label) for label in origin_labels}:
        raise QuoteUnavailable(
            "Google returned a different starting address for Bailey. Ask dispatch to verify the route.",
            resolved, origin,
        )
    return resolved, miles


def city_label_matches(resolved, city, state):
    label = re.escape(normalized_label(f"{city}, {state}"))
    return bool(re.fullmatch(rf"{label}(?: [0-9]{{5}})?, usa", normalized_label(resolved)))


def place_terms(text):
    return re.findall(r"[a-z0-9]+", text.casefold())


def remove_trailing_terms(terms, suffix):
    if suffix and terms[-len(suffix):] == suffix:
        return terms[:-len(suffix)]
    return terms


def landmark_name_matches(entered, returned):
    names = place_terms(returned)
    if not entered or not names:
        return False
    if 2 <= len(entered[0]) <= 4 and len(names) >= len(entered[0]):
        initials = "".join(word[0] for word in names[:len(entered[0])])
        if initials == entered[0]:
            return True
    if entered[0] != names[0]:
        return False
    # The map name can contain extra words, such as "Memorial" in a park name.
    remaining = iter(names)
    return all(word in remaining for word in entered)


def landmark_label_matches(resolved, name, city, state, zip_code):
    area = re.escape(normalized_label(f"{city}, {state}"))
    postal = f" {zip_code}" if zip_code else r"(?: [0-9]{5})?"
    # Match a labeled landmark at a numbered address in the explicitly entered town.
    match = re.fullmatch(
        rf"([^,]+), [0-9]+[a-z]? [^,]+, {area}{postal}, usa", normalized_label(resolved)
    )
    return bool(match and landmark_name_matches(place_terms(name), match[1]))


def search_place_ids(query, api_key):
    # Bias vague searches toward Bailey's service area. Explicit towns can be farther away.
    try:
        response = requests.post(
            PLACES_SEARCH,
            headers={"X-Goog-Api-Key": api_key, "X-Goog-FieldMask": "places.id"},
            json={
                "textQuery": query, "pageSize": 3, "regionCode": "US", "languageCode": "en",
                "locationBias": {"circle": {
                    "center": {"latitude": 34.04, "longitude": -94.34}, "radius": 50000,
                }},
            },
            timeout=(2, 4), allow_redirects=False,
        )
        response.raise_for_status()
        places = response.json().get("places", [])
        if not isinstance(places, list):
            return []
        return [
            item["id"] for item in places[:3]
            if isinstance(item, dict) and isinstance(item.get("id"), str)
            and re.fullmatch(r"[A-Za-z0-9_-]+", item["id"])
        ]
    except (requests.RequestException, AttributeError, ValueError):
        return []


def matching_area(label, destination):
    # A place ID can route to a named business, its street address, or a town.
    parts = label.rsplit(", ", 3)
    if len(parts) < 3:
        return None
    area = AREA_LABEL.fullmatch(", ".join(parts[-3:]))
    if not area or area["state"].upper() not in STATE_CODES:
        return None
    if destination.state and area["state"].upper() != destination.state:
        return None
    if destination.zip_code and area["zip"] != destination.zip_code:
        return None
    return area


def search_route(destination, api_key):
    query = destination.search or destination.text.removesuffix(", USA")
    if destination.zip_code and destination.zip_code not in query:
        query += " " + destination.zip_code
    for place_id in search_place_ids(query, api_key):
        try:
            resolved, miles = checked_route(f"place_id:{place_id}", api_key)
        except QuoteUnavailable as error:
            if error.origin:
                raise
            continue
        area = matching_area(resolved, destination)
        if not area:
            continue
        if not destination.state and not destination.zip_code and miles > 150:
            continue
        if destination.street:
            # A search hit for a different building or road is not a jobsite.
            try:
                match = parse_destination(resolved)
            except QuoteUnavailable:
                continue
            street = destination.street if destination.city else street_before_city(destination.street, match.city)
            if not (street and match.street and destination.number.casefold() == match.number.casefold()
                    and street_name_matches(street, match.street)
                    and (destination.zip_code or not destination.city
                         or place_terms(match.city) == place_terms(destination.city))):
                continue
            return Route(resolved, miles, "address", suggestion=resolved, place_id=place_id)
        if destination.city and destination.search and place_terms(destination.city) != place_terms(area["city"]):
            continue
        if destination.city and not destination.search and not destination.zip_code:
            # In unpunctuated text, prefer the town at the end over a chain's nearer branch.
            terms = place_terms(destination.city)
            if len(terms) > 1 and remove_trailing_terms(terms, place_terms(area["city"])) == terms:
                continue
        if AREA_LABEL.fullmatch(resolved):
            return Route(resolved, miles, "city", place_id=place_id)
        return Route(resolved, miles, "place", place_id=place_id)
    return None


def trailing_town_route(destination, api_key):
    # Retry the town independently when the full search returned no usable place.
    query = destination.city or destination.street or destination.search
    words = query.split()
    if DE_QUEEN.fullmatch(query) or (destination.city and destination.search):
        return None
    if destination.state and not destination.city:
        words = remove_trailing_terms(words, [destination.zip_code])
        if words and words[-1].strip(",").upper() == destination.state:
            words.pop()
    for length in range(min(3, len(words) - 1), 0, -1):
        town = " ".join(words[-length:]).strip(", ")
        if not CITY_PATTERN.fullmatch(town) or (length == 1 and DE_QUEEN.search(query)):
            continue
        target = f"{town}, {destination.state}, USA" if destination.state else f"{town}, USA"
        try:
            resolved, miles = checked_route(target, api_key)
        except QuoteUnavailable as error:
            if error.origin:
                raise
            if not isinstance(error, NoDestinationRoute):
                break
            continue
        area = matching_area(resolved, destination)
        if not area or not AREA_LABEL.fullmatch(resolved):
            continue
        if not destination.state and not destination.zip_code and miles > 150:
            continue
        terms = place_terms(town)
        if remove_trailing_terms(terms, place_terms(area["city"])) != terms:
            return Route(resolved, miles, "city")
    return None


def find_place_estimate(destination, api_key, city_route=None):
    query = destination.search or destination.text.removesuffix(", USA")
    if ZIP_PATTERN.fullmatch(query):
        params = {"components": f"country:US|postal_code:{destination.zip_code}"}
    else:
        params = {"address": query, "components": "country:US"}
    data = maps_response("geocode", api_key, params, CITY_MISMATCH)
    results = data.get("results")
    if data.get("status") != "OK" or not isinstance(results, list) or len(results) != 1:
        raise QuoteUnavailable(CITY_MISMATCH)

    try:
        match = results[0]
        components = address_components(match)
        city = (components.get("locality") or components.get("postal_town") or ("", ""))[0]
        state_name, state_code = components["administrative_area_level_1"]
        zip_code = components.get("postal_code", ("", ""))[1]
        label = match["formatted_address"]
        place_id = match["place_id"]
        types = match["types"]
        if (
            not isinstance(types, list)
            or not label.strip()
            or not re.fullmatch(r"[A-Za-z0-9_-]+", place_id)
            or components["country"][1] != "US"
            or (destination.state and state_code != destination.state)
            or (destination.zip_code and zip_code != destination.zip_code)
            or (destination.search and destination.city and place_terms(city) != place_terms(destination.city))
        ):
            raise QuoteUnavailable(CITY_MISMATCH)

        if ZIP_PATTERN.fullmatch(query) and "postal_code" in types:
            estimate, name = "ZIP code", ""
        else:
            terms = remove_trailing_terms(place_terms(query), ["usa"])
            terms = remove_trailing_terms(terms, place_terms(zip_code))
            terms = remove_trailing_terms(terms, place_terms(state_name))
            terms = remove_trailing_terms(terms, place_terms(state_code))
            place_name = remove_trailing_terms(terms, place_terms(city))
            if place_name != terms and "locality" in types:
                estimate, name = "city", ""
            else:
                if match.get("partial_match", False) is not False or not set(types).intersection(PLACE_TYPES):
                    raise QuoteUnavailable(CITY_MISMATCH)
                name = next((
                    components[kind][0] for kind in PLACE_TYPES
                    if kind in components
                    and landmark_name_matches(place_name, components[kind][0])
                ), "")
                if not name:
                    raise QuoteUnavailable(CITY_MISMATCH)
                estimate = "place"
    except (AttributeError, KeyError, TypeError, ValueError):
        raise QuoteUnavailable(CITY_MISMATCH) from None

    if estimate == "city" and city_route and city_label_matches(city_route.destination, city, state_code):
        return city_route
    resolved, miles = checked_route(f"place_id:{place_id}", api_key)
    same_city = estimate == "city" and city_label_matches(resolved, city, state_code)
    if not same_city and normalized_label(resolved) != normalized_label(label):
        raise QuoteUnavailable(CITY_MISMATCH, resolved)
    return Route(f"{name} · {resolved}" if name else resolved, miles, estimate)


def get_route(destination, api_key, verify_streets=False):
    if destination.pin:
        _, miles = checked_route(destination.text, api_key)
        return Route(destination.text.replace(",", ", "), miles)
    suggestion = ""
    area_destination = destination
    free_text = not destination.street and (
        (destination.search and not ZIP_PATTERN.fullmatch(destination.search))
        or len(destination.city.split()) > 1
    )
    if verify_streets and free_text:
        route = search_route(destination, api_key)
        if route:
            return route
    if destination.street and verify_streets:
        try:
            route_target, expected_label, estimate, area = verify_street(destination, api_key)
            if area and not destination.zip_code:
                city, state = area
                area_destination = replace(destination, city=city, state=state)
            resolved, miles = checked_route(route_target, api_key)
            if normalized_label(resolved) == normalized_label(expected_label):
                return Route(resolved, miles, estimate)
        except QuoteUnavailable as error:
            if error.origin:
                raise
            suggestion = error.suggestion
            if error.area and not destination.zip_code:
                city, state = error.area
                area_destination = replace(destination, city=city, state=state)
        route = search_route(destination, api_key)
        if route:
            return route

    try:
        if destination.street and not area_destination.city:
            route = get_loose_street_estimate(destination, api_key)
        else:
            route = get_area_route(area_destination, api_key, verify_streets)
    except QuoteUnavailable as error:
        if error.origin:
            raise
        if verify_streets and not free_text and not destination.street and destination.city:
            match = search_route(destination, api_key)
            if match:
                return match
        if not destination.zip_code and (free_text or (destination.street and not area_destination.city)):
            town_route = trailing_town_route(destination, api_key)
            if town_route:
                return town_route
        if not destination.zip_code:
            error.suggestion = suggestion
            raise
        try:
            route = get_zip_route(destination, api_key)
        except QuoteUnavailable as zip_error:
            zip_error.suggestion = suggestion
            raise
    if destination.street and destination.city and verify_streets and route.estimate in {"city", "ZIP code"}:
        corrected_city = city_for_zip(route.destination, destination)
        if corrected_city and normalized_label(corrected_city) != normalized_label(destination.city):
            street = " ".join(street_words(destination.street))
            postal = destination.zip_code
            if destination.zip_suffix:
                postal = f"{postal}-{destination.zip_suffix}"
            corrected = replace(
                destination, city=corrected_city, street=street,
                text=f"{destination.number} {street}, {corrected_city}, {destination.state} {postal}, USA",
            )
            try:
                target, suggestion, _, _ = verify_street(corrected, api_key)
                resolved, miles = checked_route(target, api_key)
                if normalized_label(resolved) == normalized_label(suggestion):
                    return Route(resolved, miles, "address", suggestion=resolved)
            except QuoteUnavailable as error:
                if error.origin:
                    raise
                # Keep the separately routed area price if the corrected street cannot be routed.
                pass
    return replace(route, suggestion=suggestion) if suggestion else route


def get_zip_route(destination, api_key):
    area = " ".join(filter(None, (destination.state, destination.zip_code)))
    resolved, miles = checked_route(f"{area}, USA", api_key)
    match = AREA_LABEL.fullmatch(resolved)
    if not match or match["zip"] != destination.zip_code or (
        destination.state and match["state"].upper() != destination.state
    ):
        raise QuoteUnavailable(CITY_MISMATCH, resolved)
    return Route(resolved, miles, "ZIP code")


def get_loose_street_estimate(destination, api_key):
    resolved, miles = checked_route(destination.text, api_key)
    town = AREA_LABEL.fullmatch(resolved)
    if town:
        if (not destination.state or town["state"].upper() == destination.state) and (
            (destination.zip_code and town["zip"] == destination.zip_code)
            or (not destination.zip_code and street_before_city(destination.street, town["city"]))
        ):
            return Route(resolved, miles, "city")
    else:
        match = parse_destination(resolved)
        entered_street = street_before_city(destination.street, match.city)
        if entered_street and match.street and match.state and (
            not destination.state or match.state == destination.state
        ) and (not destination.zip_code or match.zip_code == destination.zip_code) and (
            match.number.casefold() == destination.number.casefold()
            and street_name_matches(entered_street, match.street)
        ):
            return Route(resolved, miles, "address", suggestion=resolved)
    raise QuoteUnavailable(CITY_MISMATCH, resolved)


def city_for_zip(label, destination):
    if not destination.state or not destination.zip_code:
        return ""
    match = re.fullmatch(
        rf"({CITY_PATTERN.pattern}), {destination.state} {destination.zip_code}, USA", label, re.IGNORECASE
    )
    return match[1] if match else ""


def get_area_route(destination, api_key, verify_streets):
    # Try a named place before falling back to a city explicitly entered after a comma.
    if destination.search and verify_streets:
        try:
            return find_place_estimate(destination, api_key)
        except QuoteUnavailable as error:
            if error.origin:
                raise
            if not destination.city:
                if ZIP_PATTERN.fullmatch(destination.search):
                    raise
                resolved, miles = checked_route(destination.search, api_key)
                area = matching_area(resolved, destination)
                if area and (destination.state or destination.zip_code or miles <= 150):
                    return Route(resolved, miles, "city" if AREA_LABEL.fullmatch(resolved) else "place")
                raise QuoteUnavailable(CITY_MISMATCH, resolved)
    if not destination.city:
        raise QuoteUnavailable(CITY_MISMATCH)
    if not destination.state:
        if not verify_streets:
            raise QuoteUnavailable(CITY_MISMATCH)
        # If a street could not be verified, look up just the named town and any supplied ZIP.
        town = " ".join(filter(None, (destination.city, destination.zip_code)))
        return find_place_estimate(Destination(town, "", "", zip_code=destination.zip_code, search=town), api_key)

    # Route separately to the city. Never price a rejected street match.
    city_address = f"{destination.city}, {destination.state}, USA"
    words = destination.city.split()
    flexible_search = not destination.street and not destination.search and len(words) > 1
    try:
        resolved, miles = checked_route(city_address, api_key)
    except NoDestinationRoute:
        if verify_streets and flexible_search:
            return find_place_estimate(destination, api_key)
        raise
    if city_label_matches(resolved, destination.city, destination.state) or (
        destination.street and city_for_zip(resolved, destination)
    ):
        return Route(resolved, miles, "city")

    # An unpunctuated place search may resolve to the town at the end of the query.
    # Validate the entire label against that user-entered suffix and the entered state.
    if flexible_search:
        city_route = None
        area = matching_area(resolved, destination)
        for index in range(1, len(words)):
            name = " ".join(words[:index])
            city = " ".join(words[index:])
            if landmark_label_matches(resolved, name, city, destination.state, destination.zip_code):
                return Route(resolved, miles, "place")
            if area and city_label_matches(resolved, city, destination.state):
                city_route = Route(resolved, miles, "city")
                break
            if area and place_terms(area["city"]) == place_terms(city) and re.match(r"^\d+\s", resolved):
                return Route(resolved, miles, "place")
        if verify_streets:
            try:
                return find_place_estimate(destination, api_key, city_route)
            except QuoteUnavailable as error:
                if error.origin:
                    raise
        if city_route:
            return city_route
    raise QuoteUnavailable(CITY_MISMATCH, resolved)


def calculate_quote(miles, weight_lbs):
    if weight_lbs is None or not math.isfinite(weight_lbs) or weight_lbs < 0:
        raise QuoteUnavailable("Enter the shipment weight before calculating a delivery price.")
    if miles <= 6:
        base_price = FLAT_FEE_WITHIN_6_MILES
    else:
        effective_rate = PER_MILE_RATE_BEYOND_6_MILES + FUEL_SURCHARGE_PER_MILE
        base_price = BASE_FEE_BEYOND_6_MILES + miles * effective_rate

    multiple_trips = weight_lbs > SINGLE_TRIP_MAX_WEIGHT
    price = base_price * MULTI_TRIP_MULTIPLIER if multiple_trips else base_price
    total_minutes = miles / AVERAGE_SPEED_MPH * 60 + UNLOAD_TIME_MINUTES
    rounded_minutes = math.ceil(total_minutes / TIME_INCREMENT) * TIME_INCREMENT
    time_block = min(max(rounded_minutes, MIN_BLOCK_TIME), MAX_BLOCK_TIME)
    return price, time_block, multiple_trips
