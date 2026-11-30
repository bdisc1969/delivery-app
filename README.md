# Bailey Delivery Quote

Run the existing Streamlit entry point with `python -m streamlit run delivery_calculator.py`.
The app reads `GOOGLE_API_KEY` from Streamlit Secrets. Keep keys in the deployed app's Secrets or in an ignored `.streamlit/secrets.toml` when testing locally.

## Address matching

The Delivery location field accepts street addresses, landmarks, town names, ZIP codes and map pins. Try a plain search such as `Bogg Springs Wickes AR`. The app shows a **place estimate** for a verified landmark or a **city estimate** if Google resolves just the town entered in the search. Estimates always display the location priced. Add a state or ZIP, or use a map pin, when the search has no clear match.

- The starting address is Bailey Discount Building Supply, 880 East Collin Raye Dr, De Queen, AR 71832. The app checks Google's returned origin before using the route.
- Paste a decimal map pin as `latitude, longitude`. The app sends the coordinates directly to Distance Matrix and displays the pin used for pricing. Google snaps coordinates to a nearby road, so confirm the truck entrance before scheduling.
- Enter a street address with the city, state and ZIP for a jobsite quote. Common street and highway formats also work without a comma before the city.
- A single non-partial rooftop match for the same house number, street, city, state and ZIP produces a jobsite quote. An interpolated point meeting those same checks produces a **nearby estimate**. Distance Matrix routes to that place ID, and the returned destination must match.
- When a street or its route cannot be verified, the app asks Distance Matrix for a separate route to the entered city and state. If it returns the same city and state, the app shows a **city estimate** with the location used. Entering `City, ST` goes directly to this estimate. Estimates include a provisional Paladin time block and a prompt to confirm the jobsite before scheduling.
- If Google cannot route to the entered city, there is no reliable mileage to price. The app shows a short informational message. To use city estimates exclusively during a Geocoding outage, set `VERIFY_STREET_ADDRESSES = false` in Streamlit Secrets.
- [Google's Geocoding precision and match details](https://developers.google.com/maps/documentation/geocoding/guides-v3/requests-geocoding#Results) provide the verification signals. [Distance Matrix](https://developers.google.com/maps/documentation/distance-matrix/distance-matrix#DistanceMatrixResponse) supplies the road distance and formatted route labels.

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
