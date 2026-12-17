from pathlib import Path
from time import monotonic
from urllib.parse import urlencode

import streamlit as st

from delivery import (
    SINGLE_TRIP_MAX_WEIGHT,
    QuoteUnavailable,
    Route,
    calculate_quote,
    get_route,
    parse_destination,
)


ASSETS = Path(__file__).resolve().parent


def use_suggested_address(address):
    st.session_state.delivery_location = address
    st.session_state.requote_suggested_address = True


def search_changed():
    st.session_state.pop("last_route", None)
    st.session_state.search_requested = bool(st.session_state.delivery_location.strip())


def show_suggested_address(address):
    st.caption("Suggested address")
    st.text(address)
    st.button("Use suggested address", on_click=use_suggested_address, args=(address,))


st.set_page_config(page_title="Bailey Delivery Quote", layout="wide")
st.markdown(
    """
    <style>
    [data-testid="stMainBlockContainer"] {
        max-width: 70rem;
        padding-top: 3.25rem;
        padding-bottom: 2rem;
    }
    .st-key-quote_title {
        background: #282b71;
        border-radius: .75rem;
        padding: .5rem 1rem;
    }
    .st-key-quote_title h1 {
        color: #fff;
        padding: .35rem 0;
        font-size: clamp(1.65rem, 3vw, 2.25rem);
    }
    .st-key-quote_title [data-testid="stHorizontalBlock"] {
        align-items: center;
        flex-wrap: nowrap;
    }
    .st-key-quote_title [data-testid="stColumn"]:first-child {
        flex: 0 0 3rem;
        min-width: 3rem;
    }
    .st-key-quote_result [data-testid="stMetricValue"] {
        font-size: clamp(2.25rem, 5vw, 3.25rem);
        font-weight: 700;
    }
    /* Enter leaves focus in the field. Only hide stale quotes during pending edits.
       Text has a character count plus the apply hint. Numbers only have the hint. */
    .st-key-quote_workspace:has([data-testid="stTextInput"] [data-testid="InputInstructions"] span + span)
        .st-key-quote_result:has([data-testid="stMetricValue"]),
    .st-key-quote_workspace:has([data-testid="stNumberInput"] [data-testid="InputInstructions"] span)
        .st-key-quote_result:has([data-testid="stMetricValue"]) {
        display: none;
    }
    @media (max-width: 760px) {
        .st-key-quote_workspace > [data-testid="stVerticalBlock"]
            > [data-testid="stHorizontalBlock"] {
            flex-wrap: wrap;
        }
        .st-key-quote_workspace > [data-testid="stVerticalBlock"]
            > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
            flex: 1 1 100%;
            min-width: 0;
        }
    }
    </style>
    """,
    unsafe_allow_html=True,
)

with st.container(key="quote_title"):
    logo = ASSETS / "Bailey Discount - WhiteMan.png"
    if logo.is_file():
        logo_column, title_column = st.columns([1, 12], gap="small")
        logo_column.image(str(logo), width=48)
        title_column.title("Delivery Quote", anchor=False)
    else:
        st.title("Delivery Quote", anchor=False)

with st.container(key="quote_workspace"):
    inputs, result = st.columns([1, 1], gap="large")

with inputs:
    raw_destination = st.text_input(
        "Delivery location",
        placeholder="Business, landmark, address, town, ZIP or pin",
        max_chars=200,
        key="delivery_location",
        on_change=search_changed,
    )
    st.caption("Press Enter to search. Add a town for a closer match.")
    weight = st.number_input(
        "Shipment weight (lbs)", min_value=0.0, value=None, step=100.0, placeholder="Enter weight if known"
    )
    over_12ft = st.checkbox("Material over 12 ft")
    ride_along = st.checkbox("Ride with a scheduled delivery")
    submitted = st.button("Calculate delivery price", type="primary")
    with st.expander("Quote using road miles"):
        manual_miles = st.number_input(
            "One-way road miles from Bailey", min_value=0.0, value=None, step=0.1, format="%.2f",
        )
        use_road_miles = st.button("Calculate from road miles")

requote_suggested_address = st.session_state.pop("requote_suggested_address", False)
search_requested = st.session_state.pop("search_requested", False)
last_route = st.session_state.get("last_route")
if last_route and last_route[0] != raw_destination:
    last_route = None
with result, st.container(border=True, key="quote_result"):
    if submitted or requote_suggested_address or use_road_miles or search_requested or last_route:
        try:
            destination = None
            if use_road_miles:
                st.session_state.pop("last_route", None)
                if manual_miles is None:
                    raise QuoteUnavailable("Enter the one-way road miles from Bailey.")
                route = Route(raw_destination.strip() or "Mileage entered at the counter", manual_miles, "manual mileage")
            elif last_route and not requote_suggested_address and (not submitted or monotonic() - last_route[3] < 5):
                _, destination, route, _ = last_route
            else:
                st.session_state.pop("last_route", None)
                destination = parse_destination(raw_destination)
                try:
                    api_key = st.secrets["GOOGLE_API_KEY"]
                    verify_streets = st.secrets.get("VERIFY_STREET_ADDRESSES", True) is True
                except (FileNotFoundError, KeyError):
                    raise QuoteUnavailable("Google routing is unavailable.") from None
                if not isinstance(api_key, str) or not api_key.strip():
                    raise QuoteUnavailable("Google routing is unavailable.")
                route = get_route(destination, api_key, verify_streets)
                st.session_state.last_route = (raw_destination, destination, route, monotonic())
            pricing_weight = SINGLE_TRIP_MAX_WEIGHT if weight is None else weight
            price, time_block, multiple_trips = calculate_quote(route.miles, pricing_weight)
            if weight is None:
                heavier_price, _, _ = calculate_quote(route.miles, SINGLE_TRIP_MAX_WEIGHT + 1)
        except QuoteUnavailable as error:
            st.info(str(error))
            if error.suggestion:
                show_suggested_address(error.suggestion)
            elif error.destination:
                st.caption("Google returned this destination")
                st.text(error.destination)
            if error.origin:
                st.caption("Google returned this origin")
                st.text(error.origin)
            if not use_road_miles:
                st.caption("Try just the town or ZIP for an estimate, or open Quote using road miles.")
        else:
            suggested_match = route.suggestion == route.destination
            if route.suggestion and not suggested_match:
                show_suggested_address(route.suggestion)
            label = f"Delivery Price ({route.estimate} estimate)" if route.estimate else "Delivery Price"
            if weight is None:
                limit = f"{SINGLE_TRIP_MAX_WEIGHT:,} lb"
                estimate_label = f" ({route.estimate})" if route.estimate else ""
                st.metric(f"Estimated delivery price{estimate_label} · Up to {limit}", f"${price:,.2f}")
                st.markdown(f"**Over {limit}** · ${heavier_price:,.2f}")
                st.caption("Enter shipment weight to select the applicable price.")
            else:
                st.metric(label, f"${price:,.2f}")
            if suggested_match:
                show_suggested_address(route.destination)
            elif use_road_miles:
                st.caption("Mileage supplied at the counter")
            elif destination.pin:
                st.caption("Delivery pin (latitude, longitude)")
            elif route.estimate == "place":
                st.caption("Closest Google Maps match · Confirm the delivery location")
            elif destination.street and route.estimate == "city" and not route.suggestion:
                st.caption("Suggested town for estimate")
            else:
                st.caption("Estimate location" if route.estimate else "Matched address")
            if not suggested_match:
                st.text(route.destination)
            if route.estimate in {"place", "city", "ZIP code", "address", "nearby"}:
                params = {"api": "1", "query": route.destination.split(" · ")[-1]}
                if route.place_id:
                    params["query_place_id"] = route.place_id
                query = urlencode(params)
                st.markdown(f"[Check location in Google Maps](https://www.google.com/maps/search/?{query})")
            st.markdown(f"**Road miles** · {route.miles:,.2f} mi")
            block_label = "Estimated Paladin time block" if route.estimate else "Paladin time block"
            st.markdown(f"**{block_label}** · {time_block} min")
            if destination and destination.street and route.estimate == "city" and not route.suggestion:
                st.caption("Confirm the jobsite address before scheduling, or paste a map pin to recalculate.")
            elif route.estimate:
                st.caption("Confirm the jobsite address before scheduling.")
            if destination and destination.pin:
                st.caption("Confirm the truck entrance before scheduling.")
            if multiple_trips:
                st.warning("Multiple trips required. Confirm total schedule time with dispatch.")
            if over_12ft:
                st.caption("Dispatch must confirm capacity for material over 12 ft.")
            if ride_along:
                st.caption("Dispatch must confirm the combined load fits the scheduled delivery.")
    else:
        st.caption("Enter the delivery details to calculate a price.")

qr_code = ASSETS / "qr_code.png"
if not qr_code.is_file():
    qr_code = ASSETS / "Screenshot 2025-05-20 164932.jpg"
if qr_code.is_file():
    with st.expander("App QR code"):
        st.image(str(qr_code), caption="Scan to open the delivery calculator", width=150)
