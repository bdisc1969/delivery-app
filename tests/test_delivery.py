import unittest
from unittest.mock import Mock, patch

import requests
from streamlit.testing.v1 import AppTest

from delivery import ORIGIN, QuoteUnavailable, calculate_quote, get_route, parse_destination


CITY = "Wickes, AR"
CITY_MATCH = CITY + ", USA"
CITY_HALL = "132 Highway 278 E, Wickes, AR 71973"
CITY_HALL_MATCH = "132 Hwy 278 E, Wickes, AR 71973, USA"
DE_QUEEN_HALL = "220 NORTH 2ND ST DEQUEEN"
DE_QUEEN_HALL_MATCH = "220 N 2nd St, De Queen, AR 71832, USA"
GILLHAM_ENTRY = "1234 south second street gilliam ar 71841"
GILLHAM_TOWN = "Gillham, AR 71841, USA"
GILLHAM_ADDRESS = "1234 S 2nd St, " + GILLHAM_TOWN
LOCKESBURG_ENTRY = "1234 north park lockesburg ar 71846"
LOCKESBURG_TOWN = "Lockesburg, AR 71846, USA"
LOCKESBURG_ADDRESS = "1234 N Park Ave, " + LOCKESBURG_TOWN
ORIGIN_MATCH = "880 E Collin Raye Dr, De Queen, AR 71832, USA"
TEST_KEY = "fake-key-for-tests"
PARK_PIN = "34.04191, -94.33225"
PRECISE_PARK_PIN = "34.041910010020003, -94.332250060050004"


def matrix_response(destination=CITY_MATCH, origin=ORIGIN_MATCH, meters=32139, status="OK"):
    return {
        "status": "OK",
        "origin_addresses": [origin],
        "destination_addresses": [destination],
        "rows": [{"elements": [{"status": status, "distance": {"value": meters}}]}],
    }


def geocode_response():
    components = [
        ("street_number", "132", "132"),
        ("route", "Hwy 278 E", "Hwy 278 E"),
        ("locality", "Wickes", "Wickes"),
        ("administrative_area_level_1", "Arkansas", "AR"),
        ("postal_code", "71973", "71973"),
        ("country", "United States", "US"),
    ]
    return {
        "status": "OK",
        "results": [{
            "formatted_address": CITY_HALL_MATCH,
            "place_id": "test-wickes-city-hall",
            "types": ["street_address"],
            "geometry": {"location_type": "ROOFTOP"},
            "address_components": [
                {"long_name": long, "short_name": short, "types": [kind]}
                for kind, long, short in components
            ],
        }],
    }


def de_queen_geocode():
    data = geocode_response()
    match = data["results"][0]
    match.update(formatted_address=DE_QUEEN_HALL_MATCH, place_id="test-de-queen-city-hall")
    changes = {
        "street_number": "220",
        "route": "N 2nd St",
        "locality": "De Queen",
        "postal_code": "71832",
    }
    for component in match["address_components"]:
        kind = component["types"][0]
        if kind in changes:
            component.update(long_name=changes[kind], short_name=changes[kind])
    return data


def general_geocode(kind, label, name=""):
    result = geocode_response()["results"][0]
    result["types"] = [kind]
    result["formatted_address"] = label
    result["address_components"] = [
        component for component in result["address_components"]
        if component["types"][0] not in {"street_number", "route"}
    ]
    if name:
        result["address_components"].append({
            "long_name": name, "short_name": name, "types": ["premise"]
        })
    return {"status": "OK", "results": [result]}


def gillham_geocode():
    return street_geocode(GILLHAM_ADDRESS, "S 2nd St", "Gillham", "71841")


def street_geocode(label, street, city, zip_code):
    data = geocode_response()
    match = data["results"][0]
    match.update(formatted_address=label, place_id="test-local-address")
    changes = {"street_number": "1234", "route": street, "locality": city, "postal_code": zip_code}
    for component in match["address_components"]:
        kind = component["types"][0]
        if kind in changes:
            component.update(long_name=changes[kind], short_name=changes[kind])
    return data


def response(body):
    result = Mock()
    result.json.return_value = body
    return result


class SearchTests(unittest.TestCase):
    def setUp(self):
        places = patch("delivery.requests.post", return_value=response({"places": []}))
        self.places = places.start()
        self.addCleanup(places.stop)


class RouteTests(SearchTests):
    def test_ranked_search_skips_wrong_town_and_state(self):
        self.places.return_value = response({"places": [{"id": p} for p in ("wrong", "other", "right")]})
        label = "1 GP Ln, Gurdon, AR 71743, USA"
        with patch("delivery.requests.get", side_effect=[
            response(matrix_response("1 GP Ln, Gurdon, OK 74728, USA")),
            response(matrix_response("1 GP Ln, Hope, AR 71801, USA")),
            response(matrix_response(label, meters=135574)),
        ]) as http:
            route = get_route(parse_destination("GP PLANT GURDON ARKANSAS"), TEST_KEY, True)
        self.assertEqual((route.destination, route.estimate, route.place_id), (label, "place", "right"))
        self.assertEqual(http.call_args.kwargs["params"]["destinations"], "place_id:right")
        self.assertEqual(self.places.call_args.kwargs["headers"]["X-Goog-FieldMask"], "places.id")
        self.assertIn("GP PLANT GURDON", self.places.call_args.kwargs["json"]["textQuery"])

    def test_full_state_and_multiword_town_without_places(self):
        for query, town, state in (("GP PLANT GURDON ARKANSAS", "Gurdon", "AR"),
                                   ("Supply depot Broken Bow Oklahoma", "Broken Bow", "OK")):
            label = f"{town}, {state}, USA"
            self.places.side_effect = requests.Timeout()
            with self.subTest(query=query), patch("delivery.requests.get", side_effect=[
                response(matrix_response("", status="NOT_FOUND")), response({"status": "ZERO_RESULTS"}),
                response(matrix_response(label)),
            ]):
                route = get_route(parse_destination(query), TEST_KEY, True)
                self.assertEqual((route.estimate, route.destination), ("city", label))

    def test_partial_street_search_requires_matching_number_and_zip(self):
        self.places.return_value = response({"places": [{"id": "wrong"}, {"id": "right"}]})
        with patch("delivery.requests.get", side_effect=[
            response({"status": "ZERO_RESULTS"}),
            response(matrix_response(LOCKESBURG_ADDRESS.replace("1234", "1235"))),
            response(matrix_response(LOCKESBURG_ADDRESS)),
        ]):
            route = get_route(parse_destination(LOCKESBURG_ENTRY), TEST_KEY, True)
            self.assertEqual((route.place_id, route.suggestion), ("right", LOCKESBURG_ADDRESS))

    def test_place_search_never_overrides_bad_origin(self):
        self.places.return_value = response({"places": [{"id": "store"}]})
        with patch("delivery.requests.get", return_value=response(matrix_response(origin="Elsewhere"))) as http:
            with self.assertRaisesRegex(QuoteUnavailable, "starting address"):
                get_route(parse_destination("Hardware store, Wickes, Arkansas"), TEST_KEY, True)
            http.assert_called_once()

    def test_short_search_uses_nearby_driving_match_if_places_and_geocoding_fail(self):
        self.places.side_effect = requests.HTTPError()
        with patch("delivery.requests.get", side_effect=[
            response({"status": "ZERO_RESULTS"}), response(matrix_response(CITY_HALL_MATCH)),
        ]):
            route = get_route(parse_destination("Wickes City Hall"), TEST_KEY, True)
        self.assertEqual((route.estimate, route.destination), ("place", CITY_HALL_MATCH))

    def test_abbreviated_business_can_match_full_name_without_places(self):
        label = "Example Supply Company, 55 State Rd, Broken Bow, OK 74728, USA"
        with patch("delivery.requests.get", return_value=response(matrix_response(label))):
            route = get_route(parse_destination("ES warehouse Broken Bow Oklahoma"), TEST_KEY, True)
        self.assertEqual((route.estimate, route.destination), ("place", label))

    def test_unqualified_chain_search_skips_distant_branch(self):
        self.places.return_value = response({"places": [{"id": "far"}, {"id": "near"}]})
        with patch("delivery.requests.get", side_effect=[
            response(matrix_response("10 Market St, Denver, CO 80205, USA", meters=1609340)),
            response(matrix_response(DE_QUEEN_HALL_MATCH)),
        ]):
            route = get_route(parse_destination("Example Hardware"), TEST_KEY, True)
        self.assertEqual((route.destination, route.place_id), (DE_QUEEN_HALL_MATCH, "near"))

    def test_zip_recovery_when_business_is_missing(self):
        with patch("delivery.requests.get", side_effect=[
            response(matrix_response("", status="NOT_FOUND")), response({"status": "ZERO_RESULTS"}),
            response(matrix_response(LOCKESBURG_TOWN)),
        ]):
            route = get_route(parse_destination("New building Lockesburg Arkansas 71846"), TEST_KEY, True)
        self.assertEqual((route.destination, route.estimate), (LOCKESBURG_TOWN, "ZIP code"))

    def test_cashier_query_prices_a_street_response_without_places(self):
        label = "1 GP Ln, Gurdon, AR 71743, USA"
        with patch("delivery.requests.get", return_value=response(matrix_response(label))) as http:
            route = get_route(parse_destination("GP PLANT GURDON ARKANSAS"), TEST_KEY, True)
        self.assertEqual((route.estimate, route.destination), ("place", label))
        http.assert_called_once()

    def test_plain_language_place_gets_city_estimate_if_google_finds_only_the_entered_town(self):
        for query in ("bogg springs wickes ar", "Bogg Springs, Wickes, AR"):
            replies = [
                response(matrix_response()),
                response(general_geocode("locality", CITY_MATCH)),
            ]
            if "," in query:
                replies.reverse()
            with self.subTest(query=query), patch("delivery.requests.get", side_effect=replies) as http:
                route = get_route(parse_destination(query), TEST_KEY, verify_streets=True)
                self.assertEqual((route.estimate, route.destination), ("city", CITY_MATCH))
                self.assertAlmostEqual(route.miles, 19.97, places=2)
                self.assertEqual(http.call_count, 2)

    def test_named_place_prefers_a_matching_landmark_over_the_town(self):
        place = "Wickes City Hall"
        address = f"{place} Wickes AR"
        with patch("delivery.requests.get", side_effect=[
            response(matrix_response()),
            response(general_geocode("point_of_interest", CITY_HALL_MATCH, place)),
            response(matrix_response(CITY_HALL_MATCH, meters=33300)),
        ]) as http:
            route = get_route(parse_destination(address), TEST_KEY, verify_streets=True)
        self.assertEqual(route.estimate, "place")
        self.assertEqual(route.destination, f"{place} · {CITY_HALL_MATCH}")
        self.assertEqual(http.call_args.kwargs["params"]["destinations"], "place_id:test-wickes-city-hall")

    def test_routed_landmark_can_include_extra_words_in_its_name(self):
        label = "Herman Dierks Memorial Park, 613 E Haes Ave, De Queen, AR 71832, USA"
        with patch(
            "delivery.requests.get", return_value=response(matrix_response(label, meters=1400))
        ) as http:
            route = get_route(
                parse_destination("Herman Dierks Park De Queen AR"), TEST_KEY, verify_streets=True
            )
        self.assertEqual((route.estimate, route.destination), ("place", label))
        http.assert_called_once()

    def test_routed_landmark_must_match_town_state_and_zip(self):
        unwanted = (
            "Herman Dierks Memorial Park, 613 E Haes Ave, Wickes, AR 71832, USA",
            "Herman Dierks Memorial Park, 613 E Haes Ave, De Queen, OK 71832, USA",
            "Herman Dierks Memorial Park, 613 E Haes Ave, De Queen, AR 71973, USA",
            "Different Park, 613 E Haes Ave, De Queen, AR 71832, USA",
        )
        for label in unwanted:
            with self.subTest(label=label), patch("delivery.requests.get", side_effect=[
                response(matrix_response(label)), response({"status": "ZERO_RESULTS"}),
                response(matrix_response(LOCKESBURG_TOWN)),
            ]):
                with self.assertRaises(QuoteUnavailable):
                    get_route(
                        parse_destination("Herman Dierks Park De Queen AR 71832"), TEST_KEY, verify_streets=True
                    )

    def test_town_only_and_zip_only_are_estimates(self):
        zip_label = "Wickes, AR 71973, USA"
        cases = [("Wickes", "locality", zip_label, CITY_MATCH, "city"),
                 ("71973", "postal_code", zip_label, zip_label, "ZIP code")]
        for query, kind, geocoded, routed, estimate in cases:
            with self.subTest(query=query), patch("delivery.requests.get", side_effect=[
                response(general_geocode(kind, geocoded)), response(matrix_response(routed)),
            ]):
                route = get_route(parse_destination(query), TEST_KEY, verify_streets=True)
            self.assertEqual((route.estimate, route.destination), (estimate, routed))

    def test_zip_only_still_prices_if_geocoding_is_unavailable(self):
        with patch("delivery.requests.get", side_effect=[
            response({"status": "REQUEST_DENIED"}), response(matrix_response(LOCKESBURG_TOWN)),
        ]):
            route = get_route(parse_destination("71846"), TEST_KEY, verify_streets=True)
        self.assertEqual((route.estimate, route.destination), ("ZIP code", LOCKESBURG_TOWN))

    def test_unroutable_place_text_can_still_verify_town(self):
        with patch("delivery.requests.get", side_effect=[
            response(matrix_response(status="NOT_FOUND")),
            response(general_geocode("locality", CITY_MATCH)),
            response(matrix_response()),
        ]):
            route = get_route(parse_destination("Bogg Springs Wickes AR"), TEST_KEY, verify_streets=True)
        self.assertEqual((route.estimate, route.destination), ("city", CITY_MATCH))

    def test_wrong_state_or_multiple_matches_require_an_independent_town_route(self):
        wrong_state = general_geocode("point_of_interest", CITY_HALL_MATCH, "Bogg Springs Baptist Camp")
        for part in wrong_state["results"][0]["address_components"]:
            if "administrative_area_level_1" in part["types"]:
                part.update(long_name="Oklahoma", short_name="OK")
        ambiguous = general_geocode("point_of_interest", CITY_HALL_MATCH, "Bogg Springs Baptist Camp")
        ambiguous["results"].append(ambiguous["results"][0].copy())
        for geocode in (wrong_state, ambiguous):
            with self.subTest(geocode=geocode), patch("delivery.requests.get", side_effect=[
                response(matrix_response("Wickes, OK, USA", meters=200000)), response(geocode),
                response(matrix_response("Wickes, OK, USA")), response(matrix_response()),
            ]) as http:
                route = get_route(parse_destination("bogg springs wickes ar"), TEST_KEY, verify_streets=True)
                self.assertEqual(route.destination, CITY_MATCH)
                self.assertAlmostEqual(route.miles, 19.97, places=2)
                self.assertEqual(http.call_count, 4)

    def test_pin_routes_directly_without_address_lookup(self):
        for entered in (
            PRECISE_PARK_PIN, PRECISE_PARK_PIN.replace(" ", ""),
            PRECISE_PARK_PIN.replace(",", ""), f"({PRECISE_PARK_PIN})",
        ):
            with self.subTest(entered=entered), patch(
                "delivery.requests.get", return_value=response(matrix_response("Herman Dierks Park, De Queen, AR"))
            ) as http:
                destination = parse_destination(entered)
                self.assertTrue(destination.pin)
                route = get_route(destination, TEST_KEY, verify_streets=True)
                self.assertEqual(route.destination, PRECISE_PARK_PIN)
                self.assertEqual(route.estimate, "")
                self.assertAlmostEqual(route.miles, 19.97, places=2)
                http.assert_called_once()
                self.assertTrue(http.call_args.args[0].endswith("/distancematrix/json"))
                self.assertEqual(http.call_args.kwargs["params"]["destinations"], PRECISE_PARK_PIN.replace(" ", ""))
                self.assertEqual(http.call_args.kwargs["params"]["origins"], ORIGIN + ", USA")

    def test_invalid_coordinates_are_rejected_before_routing(self):
        for value in ("91, -94", "34, -181", "-90.000000000000000000000000000001, 0"):
            with self.subTest(value=value), self.assertRaisesRegex(QuoteUnavailable, "Check the pin"):
                parse_destination(value)
        for value in ("NaN, -94", "34, Infinity", "34, -94, 35, -93", "34, -94|35,-93"):
            with self.subTest(value=value), self.assertRaises(QuoteUnavailable):
                parse_destination(value)

    def test_pin_route_requires_the_correct_origin(self):
        with patch(
            "delivery.requests.get", return_value=response(matrix_response(origin="De Queen, AR 71832, USA"))
        ) as http:
            with self.assertRaisesRegex(QuoteUnavailable, "different starting address"):
                get_route(parse_destination(PARK_PIN), TEST_KEY, verify_streets=True)
        http.assert_called_once()

    def test_wickes_city_estimate_and_origin_request(self):
        with patch("delivery.requests.get", return_value=response(matrix_response())) as http:
            route = get_route(parse_destination(CITY), TEST_KEY)
        self.assertEqual(route.destination, CITY_MATCH)
        self.assertEqual(route.estimate, "city")
        self.assertAlmostEqual(route.miles, 19.97, places=2)
        self.assertTrue(http.call_args.args[0].endswith("/distancematrix/json"))
        self.assertEqual(http.call_args.kwargs["params"]["origins"], ORIGIN + ", USA")
        self.assertEqual(http.call_args.kwargs["params"]["destinations"], CITY_MATCH)

    def test_city_estimate_accepts_same_city_label_with_a_zip(self):
        match = "Wickes, AR 71973, USA"
        with patch("delivery.requests.get", return_value=response(matrix_response(match))):
            route = get_route(parse_destination(CITY), TEST_KEY)
        self.assertEqual(route.estimate, "city")
        self.assertEqual(route.destination, match)

    def test_verified_full_address_routes_to_place_id(self):
        replies = [response(geocode_response()), response(matrix_response(CITY_HALL_MATCH))]
        with patch("delivery.requests.get", side_effect=replies) as http:
            route = get_route(parse_destination(CITY_HALL), TEST_KEY, verify_streets=True)
        self.assertEqual(route.estimate, "")
        self.assertEqual(route.destination, CITY_HALL_MATCH)
        geocode, matrix = http.call_args_list
        self.assertTrue(geocode.args[0].endswith("/geocode/json"))
        self.assertEqual(geocode.kwargs["params"]["address"], CITY_HALL + ", USA")
        self.assertEqual(matrix.kwargs["params"]["destinations"], "place_id:test-wickes-city-hall")

    def test_missing_commas_and_common_road_formats(self):
        cases = (
            ("132 HWY 278 E WICKES, AR 71973", "HWY 278 E", "WICKES"),
            ("132 HIGHWAY 278 E WICKES AR 71973", "HIGHWAY 278 E", "WICKES"),
            ("220 North 2nd St De Queen, AR 71832", "North 2nd St", "De Queen"),
            ("132 US-278 Wickes, AR 71973", "US-278", "Wickes"),
        )
        for address, street, city in cases:
            with self.subTest(address=address):
                destination = parse_destination(address)
                self.assertEqual(destination.street, street)
                self.assertEqual(destination.city, city)
                self.assertIn(f", {city}, AR ", destination.text)

    def test_dequeen_street_without_state_or_zip_can_be_verified(self):
        for entered in (DE_QUEEN_HALL, "220 N 2nd St, DEQUEEN", "220 N 2nd St De Queen AR"):
            with self.subTest(entered=entered), patch("delivery.requests.get", side_effect=[
                response(de_queen_geocode()), response(matrix_response(DE_QUEEN_HALL_MATCH, meters=2527)),
            ]) as http:
                route = get_route(parse_destination(entered), TEST_KEY, verify_streets=True)
                self.assertEqual((route.destination, route.estimate), (DE_QUEEN_HALL_MATCH, ""))
                self.assertIn(", De Queen, AR, USA", http.call_args_list[0].kwargs["params"]["address"])
                self.assertEqual(http.call_args.kwargs["params"]["destinations"], "place_id:test-de-queen-city-hall")

    def test_dequeen_unverified_street_uses_separate_city_route(self):
        city = "De Queen, AR, USA"
        for street in ("999 W Haes Avenue DeQueen", "999 W Haes Avenue DeQueen AR"):
            with self.subTest(street=street), patch("delivery.requests.get", side_effect=[
                response(de_queen_geocode()), response(matrix_response(city, meters=2736)),
            ]) as http:
                route = get_route(parse_destination(street), TEST_KEY, verify_streets=True)
                self.assertEqual((route.destination, route.estimate), (city, "city"))
                self.assertEqual(http.call_args.kwargs["params"]["destinations"], city)

    def test_other_town_without_state_or_zip_requires_a_unique_match_and_shows_estimate(self):
        entry = "132 Highway 278 E Wickes"
        with patch("delivery.requests.get", side_effect=[
            response(geocode_response()), response(matrix_response(CITY_HALL_MATCH)),
        ]) as http:
            route = get_route(parse_destination(entry), TEST_KEY, verify_streets=True)
        self.assertEqual((route.destination, route.estimate), (CITY_HALL_MATCH, "address"))
        self.assertEqual(http.call_args_list[0].kwargs["params"]["address"], "132 Highway 278 E, Wickes, USA")

        ambiguous = geocode_response()
        ambiguous["results"].append(ambiguous["results"][0].copy())
        with patch("delivery.requests.get", side_effect=[
            response(ambiguous), response(general_geocode("locality", CITY_MATCH)),
            response(matrix_response()),
        ]):
            route = get_route(parse_destination(entry), TEST_KEY, verify_streets=True)
        self.assertEqual((route.destination, route.estimate), (CITY_MATCH, "city"))

    def test_incomplete_highway_uses_only_the_city(self):
        for address in ("Hwy 84, Wickes, AR 71973", "HWY 84 WICKES AR 71973", "Wickes AR 71973"):
            with self.subTest(address=address), patch(
                "delivery.requests.get", return_value=response(matrix_response())
            ) as http:
                route = get_route(parse_destination(address), TEST_KEY, verify_streets=True)
                self.assertEqual(route.estimate, "city")
                self.assertEqual(http.call_args.kwargs["params"]["destinations"].casefold(), CITY_MATCH.casefold())
                http.assert_called_once()

    def test_no_usable_city_or_multiple_destinations_are_rejected(self):
        for address in ("132 Hwy 278 E, AR", "132 Hwy 278 East, AR", "719", "", "Wickes|De Queen, AR"):
            with self.subTest(address=address), self.assertRaises(QuoteUnavailable):
                parse_destination(address)

    def test_interpolated_match_uses_a_nearby_estimate(self):
        data = geocode_response()
        data["results"][0]["geometry"]["location_type"] = "RANGE_INTERPOLATED"
        with patch("delivery.requests.get", side_effect=[
            response(data), response(matrix_response(CITY_HALL_MATCH)),
        ]) as http:
            route = get_route(parse_destination(CITY_HALL), TEST_KEY, verify_streets=True)
        self.assertEqual(route.estimate, "nearby")
        self.assertEqual(route.destination, CITY_HALL_MATCH)
        self.assertEqual(http.call_args.kwargs["params"]["destinations"], "place_id:test-wickes-city-hall")

    def test_changed_street_address_fields_use_only_the_entered_city(self):
        cases = (
            ("133 Highway 278 E, Wickes, AR 71973", CITY_MATCH),
            ("132 Highway 84 E, Wickes, AR 71973", CITY_MATCH),
            ("132 Highway 278 W, Wickes, AR 71973", CITY_MATCH),
            ("132 Highway 278 E, De Queen, AR 71973", "De Queen, AR, USA"),
            ("132 Highway 278 E, Wickes, OK 71973", "Wickes, OK, USA"),
            ("132 Highway 278 E, Wickes, AR 71832", CITY_MATCH),
        )
        for address, city in cases:
            with self.subTest(address=address), patch(
                "delivery.requests.get",
                side_effect=[response(geocode_response()), response(matrix_response(city))],
            ) as http:
                route = get_route(parse_destination(address), TEST_KEY, verify_streets=True)
                self.assertEqual(route.estimate, "city")
                self.assertEqual(route.destination, city)
                self.assertEqual(http.call_args.kwargs["params"]["destinations"], city)
                self.assertEqual(http.call_count, 2)

    def test_partial_coarse_or_ambiguous_geocodes_use_city_estimate(self):
        replies = [{"status": "ZERO_RESULTS"}, {"status": "REQUEST_DENIED"}]
        for change in (
            {"partial_match": True},
            {"types": ["locality"]},
            {"types": ["postal_code"]},
            {"geometry": {"location_type": "APPROXIMATE"}},
            {"formatted_address": ""},
        ):
            data = geocode_response()
            data["results"][0].update(change)
            replies.append(data)
        ambiguous = geocode_response()
        ambiguous["results"].append(ambiguous["results"][0].copy())
        replies.append(ambiguous)
        for data in replies:
            with self.subTest(data=data), patch(
                "delivery.requests.get", side_effect=[response(data), response(matrix_response())]
            ) as http:
                route = get_route(parse_destination(CITY_HALL), TEST_KEY, verify_streets=True)
                self.assertEqual(route.estimate, "city")
                self.assertEqual(http.call_args.kwargs["params"]["destinations"], CITY_MATCH)
                self.assertEqual(http.call_count, 2)

    def test_street_route_mismatch_or_failure_retries_city_separately(self):
        for street_route in (matrix_response(meters=276299), matrix_response(status="ZERO_RESULTS")):
            with self.subTest(street_route=street_route), patch(
                "delivery.requests.get",
                side_effect=[response(geocode_response()), response(street_route), response(matrix_response())],
            ) as http:
                route = get_route(parse_destination(CITY_HALL), TEST_KEY, verify_streets=True)
                self.assertEqual(route.estimate, "city")
                self.assertAlmostEqual(route.miles, 19.97, places=2)
                self.assertEqual(http.call_args.kwargs["params"]["destinations"], CITY_MATCH)
                self.assertEqual(http.call_count, 3)

    def test_corrected_town_requires_the_entered_state_and_zip(self):
        for town in ("Gillham, AR, USA", "Gillham, AR 71842, USA", "Gillham, OK 71841, USA"):
            with self.subTest(town=town), patch("delivery.requests.get", side_effect=[
                response({"status": "ZERO_RESULTS"}), response(matrix_response(town)), response(matrix_response(town)),
            ]) as http:
                with self.assertRaises(QuoteUnavailable) as caught:
                    get_route(parse_destination(GILLHAM_ENTRY), TEST_KEY, verify_streets=True)
                self.assertFalse(caught.exception.suggestion)
                self.assertEqual(http.call_count, 3)

    def test_google_street_suggestion_survives_unavailable_city_pricing(self):
        data = gillham_geocode()
        data["results"][0]["partial_match"] = True
        with patch("delivery.requests.get", side_effect=[
            response(data), response(matrix_response(status="ZERO_RESULTS")), response(matrix_response(status="ZERO_RESULTS")),
        ]) as http:
            with self.assertRaises(QuoteUnavailable) as caught:
                get_route(parse_destination(GILLHAM_ENTRY), TEST_KEY, verify_streets=True)
            self.assertEqual(caught.exception.suggestion, GILLHAM_ADDRESS)
            self.assertEqual(http.call_count, 3)

    def test_loose_address_can_use_a_checked_matrix_match_when_geocoding_is_unavailable(self):
        with patch("delivery.requests.get", side_effect=[
            response({"status": "REQUEST_DENIED"}), response(matrix_response(LOCKESBURG_ADDRESS)),
        ]):
            route = get_route(parse_destination(LOCKESBURG_ENTRY), TEST_KEY, verify_streets=True)
        self.assertEqual((route.destination, route.estimate, route.suggestion), (LOCKESBURG_ADDRESS, "address", LOCKESBURG_ADDRESS))

    def test_loose_address_routes_to_its_town_without_a_zip(self):
        with patch("delivery.requests.get", side_effect=[
            response({"status": "ZERO_RESULTS"}), response(matrix_response(LOCKESBURG_TOWN)),
        ]):
            route = get_route(parse_destination(LOCKESBURG_ENTRY.removesuffix(" ar 71846")), TEST_KEY, verify_streets=True)
        self.assertEqual((route.destination, route.estimate), (LOCKESBURG_TOWN, "city"))

    def test_loose_address_cannot_price_a_different_house_or_zip(self):
        for address, town in ((LOCKESBURG_ADDRESS.replace("1234", "1235"), "Lockesburg, AR 71832, USA"),
                              (LOCKESBURG_ADDRESS.replace("71846", "71832"), "Lockesburg, OK 71846, USA")):
            with self.subTest(address=address), patch("delivery.requests.get", side_effect=[
                response({"status": "ZERO_RESULTS"}), response(matrix_response(address)), response(matrix_response(town)),
            ]):
                with self.assertRaises(QuoteUnavailable):
                    get_route(parse_destination(LOCKESBURG_ENTRY), TEST_KEY, verify_streets=True)

    def test_unexpected_origin_or_city_cannot_produce_a_price(self):
        cases = [
            (CITY, [matrix_response(origin="De Queen, AR 71832, USA")]),
            (CITY, [matrix_response(destination="Wickes, OK, USA")]),
            (CITY, [matrix_response(destination=CITY_HALL_MATCH)]),
            (CITY_HALL, [geocode_response(), matrix_response(CITY_HALL_MATCH, origin="De Queen, AR 71832, USA")]),
            (CITY_HALL, [{"status": "ZERO_RESULTS"}, matrix_response(destination="Wickes, OK, USA"),
                         matrix_response(destination="Wickes, OK 71973, USA")]),
        ]
        for address, bodies in cases:
            with self.subTest(address=address, bodies=len(bodies)), patch(
                "delivery.requests.get", side_effect=[response(body) for body in bodies]
            ) as http:
                with self.assertRaises(QuoteUnavailable):
                    get_route(parse_destination(address), TEST_KEY, verify_streets=True)
                self.assertEqual(http.call_count, len(bodies))

    def test_routing_errors_withhold_price_and_redact_request_details(self):
        errors = (
            response({"status": "REQUEST_DENIED", "error_message": TEST_KEY}),
            response(matrix_response(status="ZERO_RESULTS")),
            response(matrix_response(meters=-1)),
            response({"status": "OK", "rows": []}),
            requests.Timeout(f"Request failed with key={TEST_KEY}"),
        )
        for error in errors:
            with self.subTest(error=type(error)), patch(
                "delivery.requests.get", side_effect=[error]
            ):
                with self.assertRaisesRegex(QuoteUnavailable, "could not return a driving route") as failure:
                    get_route(parse_destination(CITY), TEST_KEY)
                self.assertNotIn(TEST_KEY, str(failure.exception))


class PricingTests(unittest.TestCase):
    def test_current_rate_multipliers_and_time_blocks(self):
        cases = (
            (0, 33000, "$25.00", 30, False),
            (6, 1000, "$25.00", 60, False),
            (6, 33001, "$37.50", 60, True),
            (6.01, 1000, "$35.57", 60, False),
            (15, 2500, "$51.37", 60, False),
            (15.01, 14000, "$51.39", 90, False),
            (19.97, 33000, "$60.11", 90, False),
            (19.97, 33001, "$90.16", 90, True),
            (300, 1000, "$552.40", 480, False),
        )
        for miles, weight, expected_price, block, trips in cases:
            with self.subTest(miles=miles, weight=weight):
                price, minutes, multiple_trips = calculate_quote(miles, weight)
                self.assertEqual((f"${price:.2f}", minutes, multiple_trips), (expected_price, block, trips))

    def test_missing_weight_withholds_price(self):
        with self.assertRaisesRegex(QuoteUnavailable, "shipment weight"):
            calculate_quote(19.97, None)


class AppTests(SearchTests):
    def setUp(self):
        super().setUp()
        self.app = AppTest.from_file("../delivery_calculator.py")
        self.app.secrets["GOOGLE_API_KEY"] = TEST_KEY
        self.app.run()

    def submit(self, address, weight=1000.0):
        self.app.text_input[0].set_value(address)
        self.app.number_input[0].set_value(weight)
        self.app.button[0].click().run()
        self.assertFalse(self.app.exception)

    def button(self, label):
        return next(item for item in self.app.button if item.label == label)

    def test_location_change_prices_without_button_and_weight_reuses_the_route(self):
        self.places.return_value = response({"places": [{"id": "test-map-pin"}]})
        with patch("delivery.requests.get", return_value=response(matrix_response(CITY_HALL_MATCH))) as http:
            self.app.text_input[0].set_value("City hall Wickes Arkansas").run()
            self.assertEqual(self.app.metric[0].value, "$60.11")
            self.assertTrue(any("query_place_id=test-map-pin" in item.value for item in self.app.markdown))
            self.app.number_input[0].set_value(33001.0).run()
            self.assertEqual(self.app.metric[0].value, "$90.16")
            self.app.text_input[0].set_value("").run()
            self.assertFalse(self.app.metric)
            http.assert_called_once()

    def test_cashier_place_query_shows_a_price_and_estimate_location(self):
        with patch("delivery.requests.get", side_effect=[
            response(matrix_response()), response(general_geocode("locality", CITY_MATCH)),
        ]):
            self.submit("bogg springs wickes ar", 33000.0)
        self.assertEqual(self.app.metric[0].label, "Delivery Price (city estimate)")
        self.assertEqual(self.app.metric[0].value, "$60.11")
        self.assertEqual(self.app.text[0].value, CITY_MATCH)
        self.assertFalse(self.app.info)

    def test_pin_displays_coordinates_and_failed_second_pin_has_no_price(self):
        with patch("delivery.requests.get", side_effect=[
            response(matrix_response("Herman Dierks Park, De Queen, AR", meters=1400)),
            response(matrix_response(status="ZERO_RESULTS")),
        ]) as http:
            self.submit(PARK_PIN, 33000.0)
            self.assertEqual(self.app.metric[0].label, "Delivery Price")
            self.assertEqual(self.app.metric[0].value, "$25.00")
            self.assertEqual(self.app.text[0].value, PARK_PIN)
            self.assertTrue(any("Delivery pin" in item.value for item in self.app.caption))
            self.assertTrue(any("Paladin time block" in item.value and "60 min" in item.value for item in self.app.markdown))

            self.submit("0, 0", 33000.0)
            self.assertFalse(self.app.metric)
            self.assertIn("could not return a driving route", self.app.info[0].value)
        self.assertEqual(http.call_count, 2)

    def test_success_then_edit_error_and_second_success(self):
        with patch("delivery.requests.get", side_effect=[
            response(matrix_response()), requests.Timeout(),
            response(matrix_response("De Queen, AR, USA", meters=8047)),
        ]):
            self.submit(CITY)
            self.assertEqual(self.app.metric[0].label, "Delivery Price (city estimate)")
            self.assertEqual(self.app.metric[0].value, "$60.11")
            self.assertEqual(self.app.text[0].value, CITY_MATCH)

            self.app.text_input[0].set_value("De Queen, AR").run()
            self.assertFalse(self.app.metric)
            self.assertFalse(self.app.text)
            self.assertIn("could not return a driving route", self.app.info[0].value)

            self.submit("De Queen, AR")
            self.assertEqual(self.app.metric[0].value, "$25.00")
            self.assertEqual(self.app.text[0].value, "De Queen, AR, USA")

    def test_default_street_verification_uses_one_quote_and_dispatch_flags(self):
        self.app.checkbox[0].check()
        self.app.checkbox[1].check()
        with patch("delivery.requests.get", side_effect=[
            response(geocode_response()), response(matrix_response(CITY_HALL_MATCH)),
        ]):
            self.submit(CITY_HALL, 33001.0)
        self.assertEqual(len(self.app.metric), 1)
        self.assertEqual(self.app.metric[0].label, "Delivery Price")
        self.assertEqual(self.app.metric[0].value, "$90.16")
        self.assertEqual(self.app.text[0].value, CITY_HALL_MATCH)
        self.assertTrue(any("Paladin time block" in item.value and "90 min" in item.value for item in self.app.markdown))
        self.assertTrue(any("Multiple trips" in item.value for item in self.app.warning))
        self.assertTrue(any("combined load" in item.value for item in self.app.caption))
        self.assertTrue(any("over 12 ft" in item.value for item in self.app.caption))

    def test_city_estimate_when_street_verification_is_disabled(self):
        self.app.secrets["VERIFY_STREET_ADDRESSES"] = False
        with patch(
            "delivery.requests.get", return_value=response(matrix_response())
        ) as http:
            self.submit(CITY_HALL)
        self.assertEqual(self.app.metric[0].label, "Delivery Price (city estimate)")
        self.assertEqual(self.app.metric[0].value, "$60.11")
        http.assert_called_once()
        self.assertTrue(http.call_args.args[0].endswith("/distancematrix/json"))

    def test_counter_can_price_local_street_before_weight_is_known(self):
        with patch("delivery.requests.get", side_effect=[
            response(de_queen_geocode()), response(matrix_response(DE_QUEEN_HALL_MATCH, meters=2527)),
            response(de_queen_geocode()), response(matrix_response(DE_QUEEN_HALL_MATCH, meters=2527)),
        ]):
            self.submit(DE_QUEEN_HALL, None)
            self.assertEqual(self.app.metric[0].label, "Estimated delivery price · Up to 33,000 lb")
            self.assertEqual(self.app.metric[0].value, "$25.00")
            self.assertEqual(self.app.text[0].value, DE_QUEEN_HALL_MATCH)
            self.assertTrue(any("Over 33,000 lb" in item.value and "$37.50" in item.value for item in self.app.markdown))
            self.assertTrue(any("Enter shipment weight" in item.value for item in self.app.caption))
            self.assertFalse(self.app.warning)

            self.app.number_input[0].set_value(33001.0).run()
            self.assertEqual(self.app.metric[0].value, "$37.50")
            self.submit(DE_QUEEN_HALL, 33001.0)
            self.assertEqual(self.app.metric[0].label, "Delivery Price")
            self.assertEqual(self.app.metric[0].value, "$37.50")
            self.assertTrue(any("Multiple trips" in item.value for item in self.app.warning))

    def test_blank_weight_city_estimate_identifies_location_precision(self):
        with patch("delivery.requests.get", return_value=response(matrix_response())):
            self.submit(CITY, None)
        self.assertEqual(self.app.metric[0].value, "$60.11")
        self.assertEqual(self.app.text[0].value, CITY_MATCH)
        self.assertTrue(any("Over 33,000 lb" in item.value and "$90.16" in item.value for item in self.app.markdown))
        self.assertIn("(city)", self.app.metric[0].label)

    def test_no_usable_city_shows_a_helpful_message(self):
        with patch("delivery.requests.get") as http:
            self.submit("", None)
            self.assertFalse(self.app.metric)
            self.assertIn("Enter an address, place name", self.app.info[0].value)
            self.assertFalse(self.app.error)
        http.assert_not_called()

    def test_unmatched_highway_format_produces_a_city_estimate(self):
        with patch("delivery.requests.get", side_effect=[
            response({"status": "ZERO_RESULTS"}), response(matrix_response()),
        ]) as http:
            self.submit("132 HWY 278 E WICKES, AR 71973", 25000.0)
        self.assertEqual(self.app.metric[0].label, "Delivery Price (city estimate)")
        self.assertEqual(self.app.metric[0].value, "$60.11")
        self.assertEqual(self.app.text[0].value, CITY_MATCH)
        self.assertTrue(any("Estimated Paladin time block" in item.value for item in self.app.markdown))
        self.assertTrue(any("Confirm the jobsite address" in item.value for item in self.app.caption))
        self.assertFalse(self.app.error)
        self.assertIn("132 HWY 278 E, WICKES", http.call_args_list[0].kwargs["params"]["address"])

    def test_cashier_can_use_a_corrected_address_and_requote(self):
        with patch("delivery.requests.get", side_effect=[
            response({"status": "ZERO_RESULTS"}), response(matrix_response(GILLHAM_TOWN)),
            response(gillham_geocode()), response(matrix_response(GILLHAM_ADDRESS, meters=16093)),
            response(gillham_geocode()),
            response(matrix_response(GILLHAM_ADDRESS, meters=16093)),
        ]) as http:
            self.submit(GILLHAM_ENTRY, 33001.0)
            self.assertEqual(self.app.metric[0].label, "Delivery Price (address estimate)")
            self.assertEqual(self.app.metric[0].value, "$63.87")
            self.assertEqual([item.value for item in self.app.text], [GILLHAM_ADDRESS])
            self.button("Use suggested address").click().run()
            self.assertFalse(self.app.exception)
            self.assertEqual(self.app.text_input[0].value, GILLHAM_ADDRESS)
            self.assertEqual(self.app.number_input[0].value, 33001.0)
            self.assertEqual(self.app.metric[0].label, "Delivery Price")
            self.assertEqual(self.app.metric[0].value, "$63.87")
            self.assertEqual(self.app.text[0].value, GILLHAM_ADDRESS)
            self.assertNotIn("Use suggested address", [item.label for item in self.app.button])
        self.assertIn("1234 s 2nd st, Gillham, AR 71841", http.call_args_list[2].kwargs["params"]["address"])
        self.assertEqual(http.call_args.kwargs["params"]["destinations"], "place_id:test-local-address")

    def test_failed_corrected_street_keeps_the_area_quote(self):
        with patch("delivery.requests.get", side_effect=[
            response({"status": "ZERO_RESULTS"}), response(matrix_response(GILLHAM_TOWN)),
            response(gillham_geocode()), response(matrix_response("", status="NOT_FOUND")),
        ]):
            self.submit(GILLHAM_ENTRY, None)
        self.assertIn("(city)", self.app.metric[0].label)
        self.assertEqual(self.app.metric[0].value, "$60.11")
        self.assertEqual([item.value for item in self.app.text], [GILLHAM_ADDRESS, GILLHAM_TOWN])

    def test_cashier_gets_city_estimate_when_corrected_street_is_unverified(self):
        with patch("delivery.requests.get", side_effect=[
            response({"status": "ZERO_RESULTS"}), response(matrix_response(GILLHAM_TOWN)),
            response({"status": "ZERO_RESULTS"}),
        ]):
            self.submit(GILLHAM_ENTRY)
        self.assertEqual(self.app.metric[0].label, "Delivery Price (city estimate)")
        self.assertEqual([item.value for item in self.app.text], [GILLHAM_TOWN])
        self.assertIn("Suggested town for estimate", [item.value for item in self.app.caption])
        self.assertNotIn("Use suggested address", [item.label for item in self.app.button])

    def test_missing_street_suffix_uses_the_matched_address_with_blank_weight(self):
        with patch("delivery.requests.get", side_effect=[
            response(street_geocode(LOCKESBURG_ADDRESS, "N Park Ave", "Lockesburg", "71846")),
            response(matrix_response(LOCKESBURG_ADDRESS, meters=16093)),
        ]):
            self.submit(LOCKESBURG_ENTRY, None)
        self.assertEqual(self.app.metric[0].value, "$42.58")
        self.assertEqual(self.app.text[0].value, LOCKESBURG_ADDRESS)
        self.assertTrue(any("$63.87" in item.value for item in self.app.markdown))

    def test_missing_street_suffix_uses_zip_if_neither_service_finds_the_street(self):
        with patch("delivery.requests.get", side_effect=[
            response({"status": "ZERO_RESULTS"}), response(matrix_response(status="NOT_FOUND")),
            response(matrix_response(LOCKESBURG_TOWN, meters=16093)),
        ]) as http:
            self.submit(LOCKESBURG_ENTRY, None)
        self.assertIn("ZIP code", self.app.metric[0].label)
        self.assertEqual(self.app.metric[0].value, "$42.58")
        self.assertEqual(self.app.text[0].value, LOCKESBURG_TOWN)
        self.assertEqual(http.call_args.kwargs["params"]["destinations"], "AR 71846, USA")

    def test_road_miles_gives_both_prices_without_google(self):
        with patch("delivery.requests.get", side_effect=requests.Timeout()) as http:
            self.submit(LOCKESBURG_ENTRY, None)
            self.assertFalse(self.app.metric)
            calls = http.call_count
            self.app.number_input[1].set_value(10.0)
            self.button("Calculate from road miles").click().run()
            self.assertFalse(self.app.exception)
            self.assertEqual(http.call_count, calls)
        self.assertIn("manual mileage", self.app.metric[0].label)
        self.assertEqual(self.app.metric[0].value, "$42.58")
        self.assertTrue(any("$63.87" in item.value for item in self.app.markdown))

    def test_nearby_estimate_explains_when_to_confirm_the_address(self):
        data = geocode_response()
        data["results"][0]["geometry"]["location_type"] = "RANGE_INTERPOLATED"
        with patch("delivery.requests.get", side_effect=[
            response(data), response(matrix_response(CITY_HALL_MATCH)),
        ]):
            self.submit(CITY_HALL)
        self.assertEqual(self.app.metric[0].label, "Delivery Price (nearby estimate)")
        self.assertTrue(any("Confirm the jobsite address" in item.value for item in self.app.caption))


if __name__ == "__main__":
    unittest.main()
