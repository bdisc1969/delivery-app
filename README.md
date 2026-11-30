# Bailey Delivery Quote

Run the existing Streamlit entry point with `python -m streamlit run delivery_calculator.py`.
The app reads `GOOGLE_API_KEY` from Streamlit Secrets. Keep keys in the deployed app's Secrets or in an ignored `.streamlit/secrets.toml` when testing locally.

## Address matching

- The starting address is Bailey Discount Building Supply, 880 East Collin Raye Dr, De Queen, AR 71832. The app checks Google's returned origin before using the route.
- Enter `City, ST` for a **city estimate**. The app compares the whole returned city label to the requested city and state. It displays the matched location.
- Enter `House number and street, City, ST ZIP` for a jobsite quote. An incomplete address, a different address, or a routing error leaves the price and time block blank. Dispatch can verify addresses that Google cannot resolve precisely, including some rural addresses with alternate highway names.
- Distance Matrix returns formatted labels and route distance. It provides no structured address components, partial-match flag, or address-level precision. A successful routing status alone is insufficient to verify a jobsite. See the [Distance Matrix response fields](https://developers.google.com/maps/documentation/distance-matrix/distance-matrix#DistanceMatrixResponse).
- Street verification uses the Geocoding API and is enabled by default. To send street quotes to dispatch during an outage, set `VERIFY_STREET_ADDRESSES = false` in Streamlit Secrets. Geocoding must return a single, precise (`ROOFTOP`), non-partial street or premise match with the same house number, street, city, state and ZIP. Distance Matrix then routes to that place ID. The app withholds the quote if the routed destination differs. See the [Geocoding response fields](https://developers.google.com/maps/documentation/geocoding/guides-v3/requests-geocoding#Results).

## Existing quote rules

| Item | Rule |
| --- | --- |
| Up to 6 road miles | $25.00 base price |
| Over 6 road miles | $25.00 plus $1.758 per one-way road mile, using all miles |
| Fuel | Add $0.158 per mile to the $1.60 rate, from `max(0, ($4.29 − $3.50) × 0.20)`. Applies to mileage on routes over 6 miles. |
| Multiple trips | Over 33,000 lb multiplies the entire price by 1.5, including the flat rate. The calculation uses the weight entered for this shipment. |
| Paladin time block | One-way distance at 30 mph plus 30 minutes to unload. Round up to a 30-minute increment and keep within 30–480 minutes. The multiple-trip multiplier changes price only. |
| Ride-along | No price discount or time adjustment. The old selector assigned the highest-capacity truck when the entered weight was at most 33,000 lb. Dispatch should verify the combined load fits the scheduled delivery. |
| Material over 12 ft | The old selector excluded the smallest truck. Price and time stayed the same. Dispatch should confirm the load can be carried. |

The old selector used a 2,500 lb limit and a 15-mile radius for the smallest truck, 14,000 lb for the next truck, and 33,000 lb for the largest truck. Only the 33,000 lb cutoff affected the price. Confirm the cutoff and whether to keep the single-route Paladin block for multiple trips before changing those calculations.

## Verification

Run `python -m unittest discover -s tests -v` from the repo root with Streamlit and Requests installed. Tests mock all Google requests. The browser layout was checked with mocked route responses. The original live app was checked with the public Wickes City Hall address, the city of Wickes, and the highway-only input. The live screen does not expose the Google origin and destination labels, so the exact Google match behind the long route remains unverified.
