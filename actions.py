from rasa_sdk import Action, Tracker
from rasa_sdk.executor import CollectingDispatcher
import re
import requests
import time
from datetime import datetime
from fuzzywuzzy import process

BASE_URL = "https://transnova-qyc2.onrender.com"
TICKETS_API = f"{BASE_URL}/customer/tickets"
PARCEL_API = f"{BASE_URL}/api/parcels/track"

CITIES = {
    "karachi": "Karachi", "lahore": "Lahore", "islamabad": "Islamabad",
    "rawalpindi": "Rawalpindi", "peshawar": "Peshawar", "quetta": "Quetta",
    "multan": "Multan", "faisalabad": "Faisalabad", "sialkot": "Sialkot",
    "gujranwala": "Gujranwala", "hyderabad": "Hyderabad", "sukkur": "Sukkur",
    "bahawalpur": "Bahawalpur", "sargodha": "Sargodha", "okara": "Okara",
    "sahiwal": "Sahiwal", "gujrat": "Gujrat", "jhang": "Jhang",
    "mardan": "Mardan", "abbottabad": "Abbottabad", "gilgit": "Gilgit",
    "rahim": "Rahim Yar Khan", "kasur": "Kasur", "attock": "Attock",
    "chakwal": "Chakwal", "jhelum": "Jhelum", "vehari": "Vehari",
    "chiniot": "Chiniot", "hafizabad": "Hafizabad", "narowal": "Narowal",
    "sheikhupura": "Sheikhupura", "mianwali": "Mianwali",
    "muzaffargarh": "Muzaffargarh", "layyah": "Layyah",
    "pakpattan": "Pakpattan", "nankana": "Nankana Sahib",
    "toba": "Toba Tek Singh", "wah": "Wah Cantt",
}

CITY_ALIASES = {
    "lhr": "lahore", "khi": "karachi", "isl": "islamabad",
    "rwp": "rawalpindi", "psh": "peshawar", "lyl": "layyah",
    "bwp": "bahawalpur", "sgd": "sargodha", "fsd": "faisalabad",
    "qta": "quetta", "mtn": "multan",
}

STOP_WORDS = {
    "to", "from", "bus", "any", "the", "want", "show", "tell",
    "going", "route", "ticket", "book", "please", "next", "when",
    "time", "how", "much", "what", "need", "give", "okay", "sure",
    "check", "find", "get", "see", "can", "via", "for", "and",
    "track", "parcel", "help", "support", "price", "cost", "fare",
    "seat", "seats", "available", "schedule", "departure", "arrival",
    "long", "take", "does", "duration", "journey", "travel",
    "send", "deliver", "delivery", "courier", "package", "weight",
    "ship", "shipping", "rate", "charges", "fee", "per",
}

PARCEL_BASE_FARE = 200
PARCEL_PER_KG_RATE = 40
AVERAGE_BUS_SPEED_KMH = 60

_tickets_cache = {"data": None, "ts": 0}


def fetch_tickets():
    global _tickets_cache
    if time.time() - _tickets_cache["ts"] < 60 and _tickets_cache["data"]:
        return _tickets_cache["data"]
    try:
        response = requests.get(TICKETS_API, timeout=10)
        if response.status_code == 200:
            data = response.json()
            if data.get("success") and data.get("data"):
                _tickets_cache = {"data": data["data"], "ts": time.time()}
                return _tickets_cache["data"]
    except Exception as e:
        print(f"[fetch_tickets] API Error: {e}")
        if _tickets_cache["data"]:
            return _tickets_cache["data"]
    return None


def extract_cities(text):
    text = text.lower()
    words = re.findall(r"\b\w+\b", text)
    found = []
    for word in words:
        if word in STOP_WORDS or len(word) < 3:
            continue
        if word in CITY_ALIASES:
            canonical = CITY_ALIASES[word]
            if canonical not in found:
                found.append(canonical)
            continue
        if word in CITIES:
            if word not in found:
                found.append(word)
            continue
        if len(word) >= 4:
            match, score = process.extractOne(word, CITIES.keys())
            if score >= 80 and match not in found:
                found.append(match)
    return found[:2]


def extract_weight(text):
    match = re.search(r"(\d+(?:\.\d+)?)\s*kg", text.lower())
    if match:
        try:
            return float(match.group(1))
        except Exception:
            return None
    return None


def format_datetime(dt_str):
    if not dt_str:
        return "N/A"
    try:
        dt_str = dt_str.replace("Z", "").replace("T", " ")
        date_part, time_part = dt_str.split(" ")
        y, m, d = date_part.split("-")
        h, mi, _ = time_part.split(":")
        months = ["Jan","Feb","Mar","Apr","May","Jun",
                  "Jul","Aug","Sep","Oct","Nov","Dec"]
        month_name = months[int(m) - 1]
        hour = int(h)
        suffix = "AM" if hour < 12 else "PM"
        hour = hour % 12 or 12
        return f"{month_name} {d}, {y} at {hour}:{mi} {suffix}"
    except Exception:
        return dt_str


def calculate_travel_time(departure_str, arrival_str):
    """Calculate travel duration from two ISO datetime strings."""
    try:
        fmt = "%Y-%m-%dT%H:%M:%S.000Z"
        dep = datetime.strptime(departure_str, fmt)
        arr = datetime.strptime(arrival_str, fmt)
        diff = arr - dep
        total_minutes = int(diff.total_seconds() / 60)
        hours = total_minutes // 60
        minutes = total_minutes % 60
        if hours > 0 and minutes > 0:
            return f"{hours} hr {minutes} min"
        elif hours > 0:
            return f"{hours} hr"
        else:
            return f"{minutes} min"
    except Exception:
        return "N/A"


class ActionLiveBusSchedule(Action):
    def name(self):
        return "action_live_bus_schedule"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain):
        user_msg = tracker.latest_message.get("text", "")
        cities = extract_cities(user_msg)
        if len(cities) < 2:
            dispatcher.utter_message(
                text="Please tell me your route.\n\nExample: Okara to Sahiwal or Lahore to Islamabad"
            )
            return []
        src, dst = cities[0], cities[1]
        src_api = CITIES[src]
        dst_api = CITIES[dst]
        tickets = fetch_tickets()
        if tickets is None:
            dispatcher.utter_message(
                text="Could not reach database right now.\nPlease call 111-222-333"
            )
            return []
        matches = [
            t for t in tickets
            if t.get("source") == src_api and t.get("destination") == dst_api
        ]
        if not matches:
            dispatcher.utter_message(
                text=(
                    f"No bus found from {src_api} to {dst_api} right now.\n\n"
                    f"Call 111-222-333 or check back later."
                )
            )
            return []
        for ticket in matches:
            vehicle = ticket.get("vehicle", {})
            seats = ticket.get("availableSeats", 0)
            total_seats = ticket.get("totalSeats", 0)
            seats_text = f"{seats} out of {total_seats} available" if seats > 0 else "Fully booked"
            travel_time = calculate_travel_time(
                ticket.get("departureAt", ""),
                ticket.get("arrivalAt", "")
            )
            msg = (
                f"Bus: {src_api} to {dst_api}\n\n"
                f"Departure    : {format_datetime(ticket.get('departureAt'))}\n"
                f"Arrival      : {format_datetime(ticket.get('arrivalAt'))}\n"
                f"Travel Time  : {travel_time}\n"
                f"Price        : PKR {ticket.get('price'):,}\n"
                f"Seats        : {seats_text}\n"
                f"Vehicle      : {vehicle.get('make','')} {vehicle.get('vehicleModel','')}\n\n"
                f"To book call : 111-222-333"
            )
            dispatcher.utter_message(text=msg)
        return []


class ActionLivePricing(Action):
    def name(self):
        return "action_live_pricing"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain):
        user_msg = tracker.latest_message.get("text", "")
        cities = extract_cities(user_msg)
        tickets = fetch_tickets()
        if tickets is None:
            dispatcher.utter_message(text="Cannot fetch prices right now. Call 111-222-333")
            return []
        if len(cities) >= 2:
            src_api = CITIES[cities[0]]
            dst_api = CITIES[cities[1]]
            for t in tickets:
                if t.get("source") == src_api and t.get("destination") == dst_api:
                    travel_time = calculate_travel_time(
                        t.get("departureAt", ""),
                        t.get("arrivalAt", "")
                    )
                    dispatcher.utter_message(
                        text=(
                            f"Price: {src_api} to {dst_api}\n\n"
                            f"Fare        : PKR {t.get('price'):,}\n"
                            f"Travel Time : {travel_time}\n"
                            f"Seats       : {t.get('availableSeats')} available\n\n"
                            f"To book call : 111-222-333"
                        )
                    )
                    return []
            dispatcher.utter_message(
                text=f"No pricing found for {src_api} to {dst_api}.\nCall 111-222-333"
            )
        else:
            lines = []
            for t in tickets:
                travel_time = calculate_travel_time(
                    t.get("departureAt", ""),
                    t.get("arrivalAt", "")
                )
                lines.append(
                    f"- {t.get('source')} to {t.get('destination')} : PKR {t.get('price'):,} | {travel_time}"
                )
            if lines:
                dispatcher.utter_message(
                    text="Current Bus Prices:\n\n" + "\n".join(lines)
                )
            else:
                dispatcher.utter_message(text="No routes available. Call 111-222-333")
        return []


class ActionLiveTravelTime(Action):
    def name(self):
        return "action_live_travel_time"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain):
        user_msg = tracker.latest_message.get("text", "")
        cities = extract_cities(user_msg)
        tickets = fetch_tickets()
        if tickets is None:
            dispatcher.utter_message(text="Cannot reach database. Call 111-222-333")
            return []
        if len(cities) >= 2:
            src_api = CITIES[cities[0]]
            dst_api = CITIES[cities[1]]
            for t in tickets:
                if t.get("source") == src_api and t.get("destination") == dst_api:
                    travel_time = calculate_travel_time(
                        t.get("departureAt", ""),
                        t.get("arrivalAt", "")
                    )
                    dispatcher.utter_message(
                        text=(
                            f"Travel Time: {src_api} to {dst_api}\n\n"
                            f"Duration    : {travel_time}\n"
                            f"Departure   : {format_datetime(t.get('departureAt'))}\n"
                            f"Arrival     : {format_datetime(t.get('arrivalAt'))}\n\n"
                            f"To book call : 111-222-333"
                        )
                    )
                    return []
            dispatcher.utter_message(
                text=f"No route found from {src_api} to {dst_api}.\nCall 111-222-333"
            )
        else:
            dispatcher.utter_message(
                text="Please tell me the route.\n\nExample: how long from Okara to Sahiwal"
            )
        return []


class ActionLiveTrackParcel(Action):
    def name(self):
        return "action_live_track_parcel"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain):
        user_msg = tracker.latest_message.get("text", "")
        match = re.search(
            r"(TN-[A-Z]{2,}-\d{4,}-[A-Z0-9]+|[A-Z]{2,4}[-]?\d{5,})",
            user_msg.upper()
        )
        if not match:
            dispatcher.utter_message(
                text="Please send your parcel tracking ID.\n\nExample: TN-PCL-20260525-QJXX"
            )
            return []
        parcel_id = match.group(1)
        try:
            response = requests.get(f"{PARCEL_API}/{parcel_id}", timeout=10)
            if response.status_code == 200:
                data = response.json()
                if data.get("success") and data.get("data"):
                    p = data["data"]
                    status     = p.get("status", "Unknown")
                    pickup     = p.get("pickup", {}).get("city", "Unknown")
                    delivery   = p.get("delivery", {}).get("city", "Unknown")
                    weight     = p.get("parcelInfo", {}).get("weight", "N/A")
                    category   = p.get("parcelInfo", {}).get("category", "N/A")
                    corridor   = p.get("corridor", "N/A")
                    est_pickup = p.get("estimatedPickupAt") or "Not scheduled yet"
                    est_del    = p.get("estimatedDeliveryAt") or "Not scheduled yet"
                    history    = p.get("statusHistory", [])
                    last_note  = history[-1].get("note", "") if history else "N/A"
                    status_icons = {
                        "AWAITING_TRIP": "Waiting for pickup",
                        "IN_TRANSIT":    "On the way",
                        "DELIVERED":     "Delivered",
                        "CANCELLED":     "Cancelled",
                    }
                    status_text = status_icons.get(status, status)
                    msg = (
                        f"Parcel: {parcel_id}\n\n"
                        f"Status       : {status_text}\n"
                        f"From         : {pickup}\n"
                        f"To           : {delivery}\n"
                        f"Route        : {corridor}\n"
                        f"Weight       : {weight} kg\n"
                        f"Category     : {category}\n"
                        f"Est. Pickup  : {est_pickup}\n"
                        f"Est. Delivery: {est_del}\n"
                        f"Last Update  : {last_note}"
                    )
                    dispatcher.utter_message(text=msg)
                    return []
            dispatcher.utter_message(
                text=f"Parcel {parcel_id} not found.\nCall 111-222-333"
            )
        except Exception as e:
            print(f"[track_parcel] API Error: {e}")
            dispatcher.utter_message(
                text="Tracking service unavailable.\nCall 111-222-333"
            )
        return []


class ActionLiveParcelPrice(Action):
    def name(self):
        return "action_live_parcel_price"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain):
        user_msg = tracker.latest_message.get("text", "")
        cities = extract_cities(user_msg)
        weight = extract_weight(user_msg)
        weight_used = weight if weight else 1.0
        estimated = PARCEL_BASE_FARE + (PARCEL_PER_KG_RATE * weight_used)

        route_line = ""
        if len(cities) >= 2:
            src_api = CITIES[cities[0]]
            dst_api = CITIES[cities[1]]
            route_line = f"Route        : {src_api} to {dst_api}\n"

        if weight:
            weight_line = f"Weight       : {weight_used:g} kg\n"
        else:
            weight_line = "Weight       : 1 kg (default estimate, tell me exact weight for accuracy)\n"

        msg = (
            "Parcel Price (Estimated)\n\n"
            f"{route_line}"
            f"{weight_line}"
            f"Base Fare    : PKR {PARCEL_BASE_FARE}\n"
            f"Per Kg Rate  : PKR {PARCEL_PER_KG_RATE}\n"
            f"Estimated Total : PKR {estimated:,.0f}\n\n"
            "Note: This is an estimate. Final price may vary by size and category.\n"
            "For confirmed price call 111-222-333"
        )
        dispatcher.utter_message(text=msg)
        return []


class ActionLiveDistanceKm(Action):
    def name(self):
        return "action_live_distance_km"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain):
        user_msg = tracker.latest_message.get("text", "")
        cities = extract_cities(user_msg)
        if len(cities) < 2:
            dispatcher.utter_message(
                text="Please tell me the route.\n\nExample: distance from Lahore to Islamabad"
            )
            return []
        src_api = CITIES[cities[0]]
        dst_api = CITIES[cities[1]]
        tickets = fetch_tickets()
        if tickets:
            for t in tickets:
                if t.get("source") == src_api and t.get("destination") == dst_api:
                    try:
                        fmt = "%Y-%m-%dT%H:%M:%S.000Z"
                        dep = datetime.strptime(t.get("departureAt", ""), fmt)
                        arr = datetime.strptime(t.get("arrivalAt", ""), fmt)
                        hours = (arr - dep).total_seconds() / 3600
                        distance_km = round(hours * AVERAGE_BUS_SPEED_KMH)
                        travel_time = calculate_travel_time(
                            t.get("departureAt", ""), t.get("arrivalAt", "")
                        )
                        dispatcher.utter_message(
                            text=(
                                f"Distance (Estimated): {src_api} to {dst_api}\n\n"
                                f"Approx Distance : {distance_km} km\n"
                                f"Travel Time     : {travel_time}\n\n"
                                "Note: Estimated from average road travel time.\n"
                                "For exact distance call 111-222-333"
                            )
                        )
                        return []
                    except Exception:
                        pass
        dispatcher.utter_message(
            text=f"Could not estimate distance for {src_api} to {dst_api} right now.\nCall 111-222-333"
        )
        return []


class ActionLiveBookTicket(Action):
    def name(self):
        return "action_live_book_ticket"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain):
        tickets = fetch_tickets()
        if tickets:
            available = [t for t in tickets if t.get("availableSeats", 0) > 0]
            if available:
                lines = []
                for t in available:
                    dep = format_datetime(t.get("departureAt"))
                    travel_time = calculate_travel_time(
                        t.get("departureAt", ""),
                        t.get("arrivalAt", "")
                    )
                    lines.append(
                        f"- {t.get('source')} to {t.get('destination')}"
                        f" | PKR {t.get('price'):,}"
                        f" | {t.get('availableSeats')} seats"
                        f" | {travel_time}"
                        f" | {dep}"
                    )
                msg = (
                    "Available Buses:\n\n"
                    + "\n".join(lines)
                    + f"\n\nTo book call: 111-222-333"
                )
            else:
                msg = "No buses available right now.\nCall 111-222-333"
        else:
            msg = "To book call: 111-222-333"
        dispatcher.utter_message(text=msg)
        return []


class ActionLiveContactSupport(Action):
    def name(self):
        return "action_live_contact_support"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain):
        dispatcher.utter_message(
            text=(
                "TransNova Support\n\n"
                "Phone : 111-222-333\n"
                "Email : support@transnova.pk\n"
                "Hours : 24/7\n\n"
                "We are always here to help!"
            )
        )
        return []


class ActionLiveFallback(Action):
    def name(self):
        return "action_live_fallback"

    def run(self, dispatcher: CollectingDispatcher, tracker: Tracker, domain):
        dispatcher.utter_message(
            text=(
                "I can help you with:\n\n"
                "- Bus schedule   : Okara to Sahiwal\n"
                "- Travel time    : how long from Okara to Sahiwal\n"
                "- Prices         : price from Lahore to Islamabad\n"
                "- Track parcel   : track TN-PCL-20260525-QJXX\n"
                "- Parcel price   : parcel price 2kg Lahore to Karachi\n"
                "- Book parcel    : I want to send a parcel\n"
                "- Book ticket    : book a ticket\n"
                "- Baggage        : baggage limit\n"
                "- Refund         : refund policy\n"
                "- Support        : contact support"
            )
        )
        return []
