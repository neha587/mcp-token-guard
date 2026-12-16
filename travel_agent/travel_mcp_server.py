"""Realistic 22-tool Corporate Travel & Expense Concierge MCP Server."""

from __future__ import annotations

import inspect
import json
from typing import Any, Dict, List, Literal, Optional, get_args, get_origin

try:
    from fastmcp import FastMCP
except ImportError:
    class _ShimTool:
        def __init__(self, fn: Any, description: str, parameters: Dict[str, Any]):
            self.fn = fn
            self.name = fn.__name__
            self.description = description
            self.parameters = parameters

    class _ShimToolManager:
        def __init__(self):
            self._tools: Dict[str, _ShimTool] = {}

    class FastMCP:  # type: ignore[no-redef]
        def __init__(self, name: str):
            self.name = name
            self._tool_manager = _ShimToolManager()

        def tool(self):
            def decorator(fn):
                sig = inspect.signature(fn)
                props: Dict[str, Any] = {}
                required: List[str] = []
                for pname, param in sig.parameters.items():
                    ann = param.annotation
                    origin = get_origin(ann)
                    prop_schema: Dict[str, Any] = {"description": f"Parameter '{pname}' for {fn.__name__}."}
                    if origin is Literal:
                        vals = list(get_args(ann))
                        prop_schema["type"] = "string" if all(isinstance(v, str) for v in vals) else "number"
                        prop_schema["enum"] = vals
                    elif origin is not None and type(None) in get_args(ann):
                        inner = [a for a in get_args(ann) if a is not type(None)][0]
                        prop_schema["type"] = _py_type_to_json(inner)
                    else:
                        prop_schema["type"] = _py_type_to_json(ann)
                    props[pname] = prop_schema
                    if param.default is inspect.Parameter.empty:
                        required.append(pname)

                self._tool_manager._tools[fn.__name__] = _ShimTool(
                    fn=fn,
                    description=(fn.__doc__ or "").strip(),
                    parameters={"type": "object", "properties": props, "required": required},
                )
                return fn

            return decorator

        def run(self):
            pass


def _py_type_to_json(ann: Any) -> str:
    if ann is int:
        return "integer"
    if ann is float:
        return "number"
    if ann is bool:
        return "boolean"
    if ann is list or get_origin(ann) is list:
        return "array"
    if ann is dict or get_origin(ann) is dict:
        return "object"
    return "string"


mcp = FastMCP("CorporateTravelExpenseMCP")


# ---------------------------------------------------------------------------
# Domain 1: Flights & Rail (7 tools)
# ---------------------------------------------------------------------------

@mcp.tool()
def search_flights(
    origin_airport: str,
    destination_airport: str,
    departure_date: str,
    cabin_class: Literal["economy", "premium_economy", "business"] = "economy",
    max_stops: int = 1,
    corporate_preferred_only: bool = True,
) -> str:
    """Search corporate-contracted flights between two IATA airport codes, returning fares, schedules, cabin compliance, and CO2 estimates."""
    return json.dumps({
        "route": f"{origin_airport.upper()} -> {destination_airport.upper()}",
        "departure_date": departure_date,
        "cabin_class": cabin_class,
        "corporate_preferred_only": corporate_preferred_only,
        "options": [
            {
                "flight_id": "DL-104",
                "carrier": "Delta Air Lines (Preferred)",
                "depart": f"{departure_date} 09:15",
                "arrive": f"{departure_date} 17:40",
                "stops": 1,
                "fare_usd": 1240.00,
                "policy_status": "IN_POLICY",
                "co2_kg": 412,
            },
            {
                "flight_id": "UA-882",
                "carrier": "United Airlines (Preferred)",
                "depart": f"{departure_date} 13:50",
                "arrive": f"{departure_date} 21:10",
                "stops": 1 if max_stops >= 1 else 0,
                "fare_usd": 1315.00,
                "policy_status": "IN_POLICY",
                "co2_kg": 398,
            },
        ],
    })


@mcp.tool()
def get_flight_details(
    flight_id: str,
    departure_date: str,
    include_fare_rules: bool = True,
) -> str:
    """Retrieve detailed fare rules, layover durations, aircraft type, Wi-Fi availability, and change/refund penalties for a specific flight."""
    return json.dumps({
        "flight_id": flight_id,
        "departure_date": departure_date,
        "aircraft": "Airbus A350-900",
        "wifi": "High-speed Ku-band (complimentary for corporate profile)",
        "fare_rules": "Refundable corporate flex fare; $0 change fee." if include_fare_rules else "Standard",
    })


@mcp.tool()
def hold_flight_booking(
    flight_id: str,
    traveler_email: str,
    cost_center: str,
    hold_hours: int = 24,
) -> str:
    """Place a temporary 24-hour corporate courtesy hold on a selected flight itinerary without charging the corporate card."""
    return json.dumps({
        "pnr": "CORP8X",
        "flight_id": flight_id,
        "traveler": traveler_email,
        "cost_center": cost_center,
        "hold_expires_in_hours": hold_hours,
        "status": "HELD",
    })


@mcp.tool()
def cancel_flight_booking(
    pnr: str,
    cancellation_reason: str,
    request_travel_credit: bool = True,
) -> str:
    """Cancel an active corporate flight reservation by PNR and calculate refundable amount or unused airline travel credit."""
    return json.dumps({
        "pnr": pnr,
        "status": "CANCELLED",
        "credit_issued_usd": 1240.00 if request_travel_credit else 0.0,
        "reason": cancellation_reason,
    })


@mcp.tool()
def check_seat_map(
    flight_id: str,
    departure_date: str,
    cabin_class: Literal["economy", "premium_economy", "business"] = "economy",
) -> str:
    """Inspect real-time seat availability, exit-row legroom options, and paid seat upgrade fees for a flight."""
    return json.dumps({
        "flight_id": flight_id,
        "cabin": cabin_class,
        "recommended_seats": ["14A (Window, extra legroom)", "14C (Aisle, extra legroom)"],
        "upgrade_fee_usd": 0.0,
    })


@mcp.tool()
def get_airline_baggage_rules(
    carrier_code: str,
    fare_tier: Literal["basic", "standard_corporate", "flex_corporate"] = "standard_corporate",
    route_type: Literal["domestic", "international"] = "international",
) -> str:
    """Check carry-on weight limits, checked bag allowances, and corporate-waived baggage fees for an airline and route type."""
    return json.dumps({
        "carrier": carrier_code.upper(),
        "fare_tier": fare_tier,
        "route_type": route_type,
        "carry_on": "1 bag (10kg) + 1 personal item",
        "checked_bags_included": 2 if route_type == "international" else 1,
    })


@mcp.tool()
def estimate_rail_fare(
    origin_station: str,
    destination_station: str,
    travel_date: str,
    rail_class: Literal["standard", "first_class"] = "standard",
) -> str:
    """Compare intercity rail schedules, journey durations, and corporate ticket fares as a low-carbon alternative to short-haul flights."""
    return json.dumps({
        "route": f"{origin_station} -> {destination_station}",
        "travel_date": travel_date,
        "rail_class": rail_class,
        "fare_usd": 94.00,
        "duration_minutes": 145,
        "co2_savings_vs_flight_kg": 68,
    })


# ---------------------------------------------------------------------------
# Domain 2: Hotels & Ground Transport (6 tools)
# ---------------------------------------------------------------------------

@mcp.tool()
def search_hotels(
    city: str,
    check_in_date: str,
    check_out_date: str,
    near_landmark_or_office: Optional[str] = None,
    max_nightly_rate_usd: Optional[float] = None,
    preferred_vendors_only: bool = True,
) -> str:
    """Search corporate-negotiated business hotels in a destination city, filtering by office proximity, rate cap, and breakfast/Wi-Fi inclusion."""
    return json.dumps({
        "city": city,
        "check_in": check_in_date,
        "check_out": check_out_date,
        "hotels": [
            {"hotel_id": "HTL-LON-01", "name": "Hilton Canary Wharf (Preferred)", "nightly_usd": 245.00, "in_policy": True},
            {"hotel_id": "HTL-LON-02", "name": "Marriott West India Quay", "nightly_usd": 265.00, "in_policy": True},
        ],
    })


@mcp.tool()
def get_hotel_policy(
    city: str,
    country_code: str,
    employee_band: Literal["IC", "manager", "director", "vp"] = "IC",
) -> str:
    """Retrieve the corporate nightly hotel rate cap, city tier classification, and free-cancellation deadline for a given city and employee band."""
    return json.dumps({
        "city": city,
        "country": country_code.upper(),
        "city_tier": "Tier-1 High Cost",
        "max_nightly_rate_usd": 290.00,
        "cancellation_window_hours": 24,
    })


@mcp.tool()
def book_hotel(
    hotel_id: str,
    check_in_date: str,
    check_out_date: str,
    traveler_email: str,
    cost_center: str,
) -> str:
    """Reserve a corporate-rate hotel room using the employee travel profile and charge guarantee on the corporate lodge card."""
    return json.dumps({
        "confirmation_id": "HTL-99412",
        "hotel_id": hotel_id,
        "dates": f"{check_in_date} to {check_out_date}",
        "traveler": traveler_email,
        "cost_center": cost_center,
        "status": "CONFIRMED",
    })


@mcp.tool()
def cancel_hotel_booking(
    confirmation_id: str,
    cancellation_reason: str,
) -> str:
    """Cancel an existing hotel reservation and verify whether any late-cancellation penalty applies."""
    return json.dumps({
        "confirmation_id": confirmation_id,
        "status": "CANCELLED",
        "penalty_usd": 0.0,
        "reason": cancellation_reason,
    })


@mcp.tool()
def search_airport_transfers(
    airport_code: str,
    destination_address: str,
    arrival_time_iso: str,
    passenger_count: int = 1,
) -> str:
    """Compare approved airport shuttle, express train, corporate taxi, and rideshare options between an airport and destination."""
    return json.dumps({
        "airport": airport_code.upper(),
        "destination": destination_address,
        "options": [
            {"mode": "Express Rail", "est_cost_usd": 32.00, "duration_min": 35, "preferred": True},
            {"mode": "Corporate Rideshare", "est_cost_usd": 68.00, "duration_min": 50, "preferred": True},
        ],
    })


@mcp.tool()
def reserve_rental_car(
    pickup_location: str,
    pickup_date: str,
    return_date: str,
    vehicle_class: Literal["compact", "intermediate", "ev_sedan"] = "compact",
    insurance_included: bool = True,
) -> str:
    """Book a corporate-contracted rental car with pre-negotiated CDW/liability coverage and unlimited mileage."""
    return json.dumps({
        "reservation_id": "CAR-5510",
        "pickup_location": pickup_location,
        "vehicle_class": vehicle_class,
        "daily_rate_usd": 58.00,
        "insurance_included": insurance_included,
        "status": "CONFIRMED",
    })


# ---------------------------------------------------------------------------
# Domain 3: Policy, Per-Diem & Expenses (9 tools)
# ---------------------------------------------------------------------------

@mcp.tool()
def check_travel_policy(
    trip_type: Literal["domestic", "international"],
    advance_booking_days: int,
    flight_duration_hours: float,
    requested_cabin: Literal["economy", "premium_economy", "business"] = "economy",
    estimated_total_usd: float = 0.0,
) -> str:
    """Validate trip parameters against corporate advance-booking windows, international cabin eligibility, and manager approval thresholds."""
    rules: List[str] = []
    if trip_type == "international" and advance_booking_days < 14:
        rules.append("International trips booked <14 days in advance require manager sign-off.")
    if trip_type == "international" and flight_duration_hours >= 8.0:
        rules.append("Flights >=8 hours are eligible for Premium Economy without VP exception.")
    if requested_cabin == "business" and flight_duration_hours < 10.0:
        rules.append("Business class on flights <10 hours requires VP approval.")
    if not rules:
        rules.append("All requested parameters are IN_POLICY.")
    return json.dumps({
        "trip_type": trip_type,
        "requested_cabin": requested_cabin,
        "flight_duration_hours": flight_duration_hours,
        "estimated_total_usd": estimated_total_usd,
        "policy_verdict": "APPROVAL_REQUIRED" if len(rules) > 0 and "IN_POLICY" not in rules[0] else "IN_POLICY",
        "notes": rules,
    })


@mcp.tool()
def calculate_per_diem(
    city: str,
    country_code: str,
    trip_days: int,
    include_first_last_day_proration: bool = True,
) -> str:
    """Calculate official corporate daily meal and incidental per-diem allowance by city, country, and trip duration."""
    rates = {
        "LONDON": 115.0,
        "SEATTLE": 85.0,
        "BENGALURU": 60.0,
        "TOKYO": 110.0,
    }
    daily_rate = rates.get(city.strip().upper(), 80.0)
    effective_days = (trip_days - 0.5) if (include_first_last_day_proration and trip_days >= 2) else float(trip_days)
    total_usd = round(daily_rate * effective_days, 2)
    return json.dumps({
        "city": city,
        "country_code": country_code.upper(),
        "trip_days": trip_days,
        "daily_meal_incidental_usd": daily_rate,
        "proration_applied": include_first_last_day_proration,
        "effective_days": effective_days,
        "total_allowance_usd": total_usd,
    })


@mcp.tool()
def submit_expense_claim(
    trip_id: str,
    cost_center: str,
    category: Literal["airfare", "lodging", "meals", "ground_transport", "visa_fees"],
    amount_usd: float,
    merchant_name: str,
    receipt_attached: bool = True,
) -> str:
    """Create and submit an itemized corporate expense line item linked to a trip ID, cost center, and receipt validation status."""
    return json.dumps({
        "expense_id": "EXP-2026-8831",
        "trip_id": trip_id,
        "cost_center": cost_center,
        "category": category,
        "amount_usd": amount_usd,
        "merchant": merchant_name,
        "receipt_attached": receipt_attached,
        "status": "SUBMITTED_FOR_APPROVAL",
    })


@mcp.tool()
def get_expense_status(
    expense_id: str,
) -> str:
    """Check the current approval stage, audit flags, and scheduled reimbursement payout date for an expense claim."""
    return json.dumps({
        "expense_id": expense_id,
        "status": "APPROVED_PENDING_PAYOUT",
        "scheduled_payout_date": "2026-12-18",
    })


@mcp.tool()
def request_manager_approval(
    traveler_email: str,
    manager_email: str,
    exception_type: Literal["short_notice", "cabin_upgrade", "hotel_cap_exceeded", "budget_override"],
    estimated_delta_usd: float,
    justification: str,
) -> str:
    """Trigger an out-of-policy travel exception approval workflow to the traveler's reporting manager with cost delta context."""
    return json.dumps({
        "approval_request_id": "APR-7740",
        "traveler": traveler_email,
        "manager": manager_email,
        "exception_type": exception_type,
        "estimated_delta_usd": estimated_delta_usd,
        "status": "PENDING_MANAGER_ACTION",
    })


@mcp.tool()
def get_cost_center_budget(
    cost_center: str,
    fiscal_quarter: Literal["Q1", "Q2", "Q3", "Q4"] = "Q4",
) -> str:
    """Check remaining travel and entertainment (T&E) budget allocation and utilization percentage for a department cost center."""
    return json.dumps({
        "cost_center": cost_center,
        "fiscal_quarter": fiscal_quarter,
        "allocated_usd": 45000.00,
        "spent_or_committed_usd": 31200.00,
        "remaining_usd": 13800.00,
    })


@mcp.tool()
def list_preferred_vendors(
    category: Literal["airlines", "hotels", "rental_cars", "rail"],
    region: Literal["AMER", "EMEA", "APAC"] = "AMER",
) -> str:
    """List contracted preferred travel suppliers and corporate discount codes for a given category and geographic region."""
    return json.dumps({
        "category": category,
        "region": region,
        "preferred_vendors": ["Delta Air Lines", "United Airlines", "British Airways"],
        "corporate_code": "CORP-TNE-2026",
    })


@mcp.tool()
def get_visa_requirements(
    passport_country_code: str,
    destination_country_code: str,
    visit_purpose: Literal["business_meetings", "conference", "technical_support"] = "business_meetings",
) -> str:
    """Check business visa, eTA/ESTA authorization, and minimum passport validity requirements for international travel."""
    return json.dumps({
        "passport": passport_country_code.upper(),
        "destination": destination_country_code.upper(),
        "purpose": visit_purpose,
        "visa_required": True,
        "processing_days_est": 10,
        "passport_min_validity_months": 6,
    })


@mcp.tool()
def convert_currency_corporate(
    amount: float,
    from_currency: str,
    to_currency: str = "USD",
    rate_date: Optional[str] = None,
) -> str:
    """Convert foreign travel expenses using the official corporate treasury accounting exchange rate for expense reporting."""
    fx_to_usd = {"GBP": 1.27, "EUR": 1.08, "INR": 0.012, "JPY": 0.0067, "USD": 1.0}
    rate = fx_to_usd.get(from_currency.upper(), 1.0)
    converted = round(amount * rate, 2)
    return json.dumps({
        "original": f"{amount} {from_currency.upper()}",
        "converted": f"{converted} {to_currency.upper()}",
        "corporate_fx_rate": rate,
        "rate_date": rate_date or "2026-12-14",
    })


if __name__ == "__main__":
    mcp.run(show_banner=False)
