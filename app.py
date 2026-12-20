"""Gradio application for RE:SOURCE AI's SaveFood workflows."""

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import html
import os
import queue
import time
from typing import Any

import gradio as gr
import pandas as pd

from ai_engine import (
    AIServiceError,
    analyze_network_connections,
    ask_savefood_chatbot,
    check_food_safety,
    explainable_ai_match,
    forecast_surplus_trends,
    get_ai_match,
    optimize_dispatch_route,
)
from database import (
    CATEGORIES,
    HISTORICAL_CONSUMPTION_LOGS,
    STORAGE_CONDITIONS,
    add_surplus,
    claim_surplus,
    complete_surplus,
    filter_inventory,
    get_initial_network_members,
    get_inventory,
)

INVENTORY_HEADERS = [
    "Record ID",
    "Hotel",
    "Food item",
    "Category",
    "Quantity / servings",
    "Estimated meals",
    "Pickup deadline",
    "Storage condition",
    "Status",
]
RECEIVER_HEADERS = [
    "Hotel",
    "Food item",
    "Quantity / servings",
    "Pickup deadline",
    "Status",
]
HOTEL_IMPACT_HEADERS = [
    "Hotel",
    "Active batches",
    "Available meals",
    "Meals delivered",
    "Food diverted (kg)",
    "CO₂ saved (kg)",
]
INVENTORY_DATATYPES = ["str"] * (len(INVENTORY_HEADERS) - 1) + ["html"]
RECEIVER_DATATYPES = ["str"] * (len(RECEIVER_HEADERS) - 1) + ["html"]
WORKSPACE_SECTIONS = [
    "🍲 Find food",
    "＋ Donate",
    "▦ Inventory",
    "◉ Food safety",
    "⌁ Dispatch",
    "↗ Impact",
    "✦ AI Studio",
]


def _quantity_text(record: dict[str, Any]) -> str:
    quantity = record.get("quantity")
    if isinstance(quantity, str) and quantity.strip():
        return quantity.strip()
    return f"{record.get('quantity_kg', 0):g} kg"


def _receiver_rows() -> list[list[str]]:
    return [
        [
            record["hotel"],
            record["food_item"],
            _quantity_text(record),
            record["pickup_deadline"],
            _status_badge(record),
        ]
        for record in filter_inventory(status="AVAILABLE")
    ]


def _receiver_cards() -> str:
    records = filter_inventory(status="AVAILABLE")
    if not records:
        return '<div class="empty-listings">No available surplus is listed right now. Check back soon.</div>'
    icon_by_category = {"Hot Meal": "🍛", "Bakery": "🥖", "Produce": "🍎"}
    art_by_category = {"Hot Meal": "art-meal", "Bakery": "art-bakery", "Produce": "art-produce"}
    cards: list[str] = []
    for record in records:
        category = record.get("category", "Food")
        pickup = record.get("pickup_deadline", "Pickup time to confirm")
        badges = _status_badge(record)
        cards.append(
            '<article class="listing-card">'
            f'<div class="listing-art {art_by_category.get(category, "art-default")}">'
            f'<span class="listing-art-tag">{_safe_text(category)}</span>'
            f'<span class="listing-emoji">{icon_by_category.get(category, "🥗")}</span>'
            '</div><div class="listing-copy">'
            f'<div class="listing-place">{_safe_text(record["hotel"])} · {_safe_text(record.get("location", "Karachi"))}</div>'
            f'<h3>{_safe_text(record["food_item"])}</h3>'
            f'<div class="listing-quantity">{_safe_text(_quantity_text(record))} <span>· {int(record["estimated_meals"]):,} estimated meals</span></div>'
            f'<div class="listing-pickup"><span>Pickup</span><b>{_safe_text(pickup)}</b></div>'
            f'<div class="listing-badges">{badges}</div>'
            '</div></article>'
        )
    return '<div class="listing-grid">' + "".join(cards) + '</div>'


def _inventory_rows(records: list[dict[str, Any]] | None = None) -> list[list[str]]:
    if records is None:
        records = get_inventory()
    return [
        [
            record["record_id"],
            record["hotel"],
            record["food_item"],
            record["category"],
            _quantity_text(record),
            str(record["estimated_meals"]),
            record["pickup_deadline"],
            record["storage_condition"],
            _status_badge(record),
        ]
        for record in records
    ]


def _impact_metrics() -> tuple[int, int, float]:
    records = get_inventory()
    active_batches = sum(
        record["allocation_status"] == "AVAILABLE" for record in records
    )
    estimated_meals = sum(int(record["estimated_meals"]) for record in records)
    estimated_co2 = sum(float(record["co2_saved_kg"]) for record in records)
    return active_batches, estimated_meals, round(estimated_co2, 1)


def _status_badge(record: dict[str, Any]) -> str:
    status = record["allocation_status"]
    status_class = {
        "AVAILABLE": "available",
        "CLAIMED": "claimed",
        "COMPLETED": "delivered",
    }.get(status, "claimed")
    status_label = {
        "AVAILABLE": "Available",
        "CLAIMED": "Claimed",
        "COMPLETED": "Delivered",
    }.get(status, status.title())
    badge = (
        f'<span class="status-badge {status_class}">'
        f"{_safe_text(status_label)}</span>"
    )
    deadline = str(record.get("pickup_deadline", "")).casefold()
    urgent = record.get("ai_priority") == "P1 CRITICAL" or "within 2 hours" in deadline
    if status == "AVAILABLE" and urgent:
        badge += (
            '<span class="status-badge urgent">Urgent / Expiring Soon</span>'
        )
    return badge


def _analytics() -> tuple[pd.DataFrame, list[list[Any]], str, str]:
    records = get_inventory()
    totals: dict[str, dict[str, float]] = defaultdict(
        lambda: {
            "active_batches": 0,
            "available_meals": 0,
            "delivered_meals": 0,
            "delivered_kg": 0,
            "co2_saved": 0,
        }
    )
    for record in records:
        hotel = record["hotel"]
        if record["allocation_status"] == "AVAILABLE":
            totals[hotel]["active_batches"] += 1
            totals[hotel]["available_meals"] += int(record["estimated_meals"])
        elif record["allocation_status"] == "COMPLETED":
            totals[hotel]["delivered_meals"] += int(record["estimated_meals"])
            totals[hotel]["delivered_kg"] += float(record.get("quantity_kg", 0))
            totals[hotel]["co2_saved"] += float(record["co2_saved_kg"])

    hotels = sorted(
        totals,
        key=lambda name: (
            totals[name]["delivered_meals"],
            totals[name]["available_meals"],
        ),
        reverse=True,
    )
    hotel_rows = [
        [
            hotel,
            int(totals[hotel]["active_batches"]),
            int(totals[hotel]["available_meals"]),
            int(totals[hotel]["delivered_meals"]),
            round(totals[hotel]["delivered_kg"], 1),
            round(totals[hotel]["co2_saved"], 1),
        ]
        for hotel in hotels
    ]
    rescued_by_hotel = pd.DataFrame(
        {
            "Hotel": hotels,
            "Meals Rescued": [
                int(totals[hotel]["delivered_meals"]) for hotel in hotels
            ],
        }
    )
    meals_saved = sum(
        int(record["estimated_meals"])
        for record in records
        if record["allocation_status"] == "COMPLETED"
    )
    available_meals = sum(
        int(record["estimated_meals"])
        for record in records
        if record["allocation_status"] == "AVAILABLE"
    )
    co2_saved = sum(
        float(record["co2_saved_kg"])
        for record in records
        if record["allocation_status"] == "COMPLETED"
    )
    weight_diverted = sum(
        float(record.get("quantity_kg", 0))
        for record in records
        if record["allocation_status"] == "COMPLETED"
    )
    active_donors = sum(
        any(
            record["hotel"] == hotel
            and record["allocation_status"] == "AVAILABLE"
            for record in records
        )
        for hotel in {record["hotel"] for record in records}
    )
    summary = (
        f"**Delivered:** {meals_saved:,} estimated meals · "
        f"{weight_diverted:,.1f} kg diverted · "
        f"{co2_saved:,.1f} kg CO₂e prevented  \n"
        f"**Still available:** {available_meals:,} estimated meals"
    )
    kpi_cards = (
        '<div class="kpi-grid">'
        f'<div class="kpi-card"><span>Total Meals Rescued</span><strong>{meals_saved:,}</strong></div>'
        f'<div class="kpi-card"><span>Food Weight Saved (kg)</span><strong>{weight_diverted:,.1f}</strong></div>'
        f'<div class="kpi-card"><span>CO₂ Emissions Prevented (kg)</span><strong>{co2_saved:,.1f}</strong></div>'
        f'<div class="kpi-card"><span>Active Donor Hotels</span><strong>{active_donors:,}</strong></div>'
        "</div>"
    )
    return rescued_by_hotel, hotel_rows, summary, kpi_cards


def _refresh_all() -> tuple[Any, ...]:
    records = get_inventory()
    active_batches, meals_saved, co2_prevented = _impact_metrics()
    analytics_plot, hotel_rows, analytics_summary, analytics_kpis = _analytics()
    hotel_options = sorted({record["hotel"] for record in records})
    record_options = [record["record_id"] for record in records]
    return (
        _receiver_cards(),
        _inventory_rows(records),
        _inventory_rows(records),
        gr.update(
            choices=record_options,
            value=record_options[0] if record_options else None,
        ),
        gr.update(
            choices=hotel_options,
            value=hotel_options[0] if hotel_options else None,
        ),
        active_batches,
        meals_saved,
        co2_prevented,
        analytics_plot,
        hotel_rows,
        analytics_summary,
        analytics_kpis,
    )


def _safe_text(value: Any) -> str:
    return html.escape(str(value), quote=True).replace("\n", "<br>")


def _safe_markdown_text(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _match_card(result: dict[str, Any], error: bool = False) -> str:
    if error:
        return (
            '<div class="summary-card error"><h3>AI matcher unavailable</h3>'
            f"<p>{_safe_text(result['reasoning'])}</p></div>"
        )
    if not result["match_found"]:
        return (
            '<div class="summary-card"><h3>No verified match found</h3>'
            f"<p>{_safe_text(result['reasoning'])}</p></div>"
        )
    return (
        '<div class="summary-card success"><h3>Potential match found</h3>'
        f"<p><b>Hotel:</b> {_safe_text(result['hotel'])}</p>"
        f"<p><b>Food:</b> {_safe_text(result['item'])}</p>"
        f"<p><b>Quantity:</b> {_safe_text(result['quantity'])}</p>"
        f"<p>{_safe_text(result['reasoning'])}</p>"
        "<p><b>Confirm availability and pickup directly with the hotel.</b></p></div>"
    )


def _run_streamed_operation(operation: Any, label: str, output_count: int):
    progress_events: queue.Queue[int] = queue.Queue()
    report_progress = progress_events.put
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(operation, report_progress)
        yield (f"⏳ {label}: preparing a grounded request…",) + tuple(
            gr.update() for _ in range(output_count - 1)
        )
        latest_chars = 0
        while not future.done() or not progress_events.empty():
            try:
                latest_chars = progress_events.get(timeout=0.15)
            except queue.Empty:
                continue
            yield (
                f"⏳ {label}: receiving structured output "
                f"({latest_chars} characters); validating before display…",
            ) + tuple(gr.update() for _ in range(output_count - 1))
        return future.result()


def _stream_verified_words(text: str, prefix: str):
    words = text.split()
    streamed = []
    for word in words:
        streamed.append(word)
        yield f"{prefix}{' '.join(streamed)} ▍"
    if words:
        yield f"{prefix}{' '.join(words)}"


def stream_shelter_request(request: str):
    if not isinstance(request, str) or not request.strip():
        result = {
            "match_found": False,
            "hotel": "",
            "item": "",
            "quantity": "",
            "reasoning": "Enter a shelter request before searching.",
        }
        yield (
            "Enter a shelter request to begin.",
            _match_card(result),
            result,
            _receiver_cards(),
        )
        return
    yield (
        "⏳ Checking available inventory and requesting a JSON-grounded match…",
        gr.update(),
        gr.update(),
        gr.update(),
    )
    try:
        result = yield from _run_streamed_operation(
            lambda progress: get_ai_match(
                get_inventory(),
                request.strip(),
                on_progress=progress,
            ),
            "Inventory match",
            4,
        )
    except (AIServiceError, ValueError) as exc:
        result = {
            "match_found": False,
            "hotel": "",
            "item": "",
            "quantity": "",
            "reasoning": str(exc),
        }
        yield (
            f"⚠️ {_safe_text(exc)}",
            _match_card(result, error=True),
            result,
            _receiver_cards(),
        )
        return
    yield from (
        (
            f"✓ Verified response. Evidence summary: {_safe_markdown_text(message)}",
            gr.update(),
            gr.update(),
            gr.update(),
        )
        for message in _stream_verified_words(result["reasoning"], "")
    )
    yield (
        "✓ Match validation complete.",
        _match_card(result),
        result,
        _receiver_cards(),
    )


def _render_json_summary(title: str, payload: dict[str, Any]) -> str:
    return (
        '<div class="summary-card"><h3>'
        f"{_safe_text(title)}</h3><p>{_safe_text(payload.get('summary', payload.get('reasoning', '')))}"
        "</p></div>"
    )


def stream_food_safety(
    food_item: str,
    prep_time: str,
    storage_temp: str,
):
    yield "⏳ Assessing the supplied handling details…", gr.update(), gr.update()
    try:
        result = yield from _run_streamed_operation(
            lambda progress: check_food_safety(
                food_item,
                prep_time,
                storage_temp,
                on_progress=progress,
            ),
            "Food-safety advisory",
            3,
        )
    except (AIServiceError, ValueError) as exc:
        result = {
            "risk_level": "UNKNOWN",
            "safe_handling_window": "Cannot be established.",
            "transport_advice": "Ask trained staff to verify handling conditions.",
            "reasoning": str(exc),
            "approved_for_donation": False,
        }
        yield (
            f"⚠️ {_safe_text(exc)}",
            _render_json_summary("Food-safety check unavailable", result),
            result,
        )
        return
    summary = (
        f"Risk: **{_safe_markdown_text(result['risk_level'])}** · "
        f"Handling window: {_safe_markdown_text(result['safe_handling_window'])}  \n"
        f"Transport: {_safe_markdown_text(result['transport_advice'])}  \n"
        "**This tool does not approve food for donation.**"
    )
    yield from (
        (
            f"✓ Verified advisory: {_safe_markdown_text(message)}",
            gr.update(),
            gr.update(),
        )
        for message in _stream_verified_words(
            result["reasoning"],
            "",
        )
    )
    yield "✓ Food-safety advisory complete.", summary, result


def stream_dispatch_plan(
    hotel: str,
    shelter: str,
    urgency: str,
):
    yield "⏳ Preparing a coordination-only dispatch plan…", gr.update(), gr.update()
    try:
        result = yield from _run_streamed_operation(
            lambda progress: optimize_dispatch_route(
                hotel,
                shelter,
                urgency,
                on_progress=progress,
            ),
            "Dispatch plan",
            3,
        )
    except (AIServiceError, ValueError) as exc:
        result = {
            "priority_level": "UNSET",
            "vehicle_type": "To be confirmed",
            "delivery_schedule": "Coordinate directly with the donor and shelter.",
            "packaging_tips": [],
            "reasoning": str(exc),
            "manual_confirmation_required": True,
        }
        yield (
            f"⚠️ {_safe_text(exc)}",
            _render_json_summary("Dispatch plan unavailable", result),
            result,
        )
        return
    summary = (
        f"Priority: **{_safe_markdown_text(result['priority_level'])}** · "
        f"Suggested vehicle: **{_safe_markdown_text(result['vehicle_type'])}**  \n"
        f"Schedule: {_safe_markdown_text(result['delivery_schedule'])}  \n"
        f"Packaging: {_safe_markdown_text('; '.join(result['packaging_tips']) or 'Confirm with the donor.')}  \n"
        "**Confirm the schedule, vehicle, and handling conditions manually.**"
    )
    yield from (
        (
            f"✓ Verified advisory: {_safe_markdown_text(message)}",
            gr.update(),
            gr.update(),
        )
        for message in _stream_verified_words(result["reasoning"], "")
    )
    yield "✓ Dispatch advisory complete.", summary, result


def stream_trend_forecast():
    yield (
        "⏳ Reviewing supplied historical data for supported patterns…",
        gr.update(),
        gr.update(),
    )
    try:
        result = yield from _run_streamed_operation(
            lambda progress: forecast_surplus_trends(
                HISTORICAL_CONSUMPTION_LOGS,
                on_progress=progress,
            ),
            "Surplus trend analysis",
            3,
        )
    except (AIServiceError, ValueError) as exc:
        result = {
            "summary": f"Forecast unavailable: {exc}",
            "upcoming_patterns": [],
            "waste_reduction_opportunities": [],
            "forecast_horizon": "Unavailable",
        }
        yield (
            f"⚠️ {_safe_text(exc)}",
            _render_json_summary("Trend forecast unavailable", result),
            result,
        )
        return
    summary = (
        f"**Forecast horizon:** {_safe_markdown_text(result['forecast_horizon'])}  \n"
        f"{_safe_markdown_text(result['summary'])}  \n\n"
        "**Upcoming patterns**\n"
        + (
            "\n".join(
                f"- {_safe_markdown_text(item)}"
                for item in result["upcoming_patterns"]
            )
            or "- No supported pattern identified."
        )
        + "\n\n**Waste-reduction opportunities**\n"
        + (
            "\n".join(
                f"- {_safe_markdown_text(item)}"
                for item in result["waste_reduction_opportunities"]
            )
            or "- No supported opportunity identified."
        )
    )
    yield from (
        (
            f"✓ Verified forecast: {_safe_markdown_text(message)}",
            gr.update(),
            gr.update(),
        )
        for message in _stream_verified_words(result["summary"], "")
    )
    yield "✓ Trend forecast complete.", summary, result


def add_donor_surplus(
    hotel: str,
    item: str,
    category: str,
    quantity: str,
    storage_condition: str,
    pickup_deadline: str,
) -> tuple[Any, ...]:
    try:
        record = add_surplus(
            hotel=hotel,
            item=item,
            category=category,
            quantity=quantity,
            storage_condition=storage_condition,
            pickup_deadline=pickup_deadline,
        )
    except (TypeError, ValueError) as exc:
        return (
            f"⚠️ **Entry not added:** {_safe_text(exc)}",
            *_refresh_all(),
            hotel,
            item,
            category,
            quantity,
            storage_condition,
            pickup_deadline,
        )
    return (
        f"✅ Added **{_safe_text(record['food_item'])}** from "
        f"**{_safe_text(record['hotel'])}** as {record['record_id']}.",
        *_refresh_all(),
        "",
        "",
        "Hot Meal",
        "",
        "Room Temp",
        "",
    )


def claim_batch(record_id: str, shelter_name: str) -> tuple[Any, ...]:
    try:
        record = claim_surplus(record_id, shelter_name)
    except (TypeError, ValueError) as exc:
        message = f"⚠️ **Claim not recorded:** {_safe_text(exc)}"
    else:
        message = (
            f"✅ {record['record_id']} claimed by "
            f"{_safe_text(record.get('claimed_by', shelter_name))}."
        )
    return (message, *_refresh_all())


def mark_batch_delivered(record_id: str) -> tuple[Any, ...]:
    try:
        record = complete_surplus(record_id)
    except (TypeError, ValueError) as exc:
        message = f"⚠️ **Delivery not recorded:** {_safe_text(exc)}"
    else:
        message = f"✅ {record['record_id']} marked delivered."
    return (message, *_refresh_all())


def filter_master_table(
    status: str,
    category: str,
    hotel_query: str,
) -> list[list[str]]:
    return _inventory_rows(
        filter_inventory(
            status=status,
            category=category,
            hotel=hotel_query or "",
        )
    )


def role_guidance(role: str) -> str:
    guidance = {
        "All Modules": "All workflows are available in the tabs.",
        "Hotel Donor": "Focus: Donor Portal, Live Inventory, Food Safety, and Impact Analytics.",
        "Shelter Receiver": "Focus: Receiver Matcher, Live Inventory, Dispatch Planner, and Impact Analytics.",
        "Evaluator / Admin": "Focus: all AI JSON panels, claim-state transitions, analytics, and the Responsible AI guide.",
    }
    return f"**Recommended workflows**\n\n{guidance.get(role, guidance['All Modules'])}"


def density_stylesheet(density: str) -> str:
    spacing = ".55rem" if density == "Compact" else "1.1rem"
    padding = ".65rem" if density == "Compact" else "1.2rem"
    return (
        "<style>"
        f":root{{--layout-gap:{spacing};--card-padding:{padding};}}"
        "#app-main{gap:var(--layout-gap)!important;}"
        ".density-card{padding:var(--card-padding)!important;}"
        "</style>"
    )


def toggle_json_visibility(visible: bool) -> list[Any]:
    return [gr.update(visible=visible) for _ in range(4)]


def select_workspace_section(section: str) -> list[Any]:
    return [gr.update(visible=(section == label)) for label in WORKSPACE_SECTIONS]


def run_explainable_match(request: str) -> tuple[str, dict[str, Any]]:
    result = explainable_ai_match(get_inventory(), request)
    allocations = result.get("allocations", [])
    if allocations:
        rows = "".join(
            '<div class="allocation-row">'
            f'<div><b>{_safe_text(item["hotel"])}</b><span>{_safe_text(item["item"])}</span></div>'
            f'<strong>{_safe_text(item["allocated_qty"])}</strong>'
            f'<small>{_safe_text(item["pickup_time"])}</small></div>'
            for item in allocations
        )
        headline = f"{len(allocations)} inventory-backed allocation(s) found"
        tone = "success"
    else:
        rows = '<p>No inventory allocation could be verified for this request.</p>'
        headline = "No verified plan yet"
        tone = ""
    audit = "".join(
        f'<li>{_safe_text(step)}</li>' for step in result.get("reasoning_steps", [])
    )
    card = (
        f'<div class="summary-card {tone} ai-result-card">'
        f'<div class="eyebrow">{"GROUNDED PLAN" if allocations else "MATCH STATUS"}</div>'
        f'<h3>{_safe_text(headline)}</h3>{rows}'
        f'<p>{_safe_text(result.get("counterfactual_tip", ""))}</p>'
        f'<details><summary>View four-step audit</summary><ol>{audit}</ol></details>'
        '<p class="result-footnote">Suggestions only. Confirm food safety, availability, '
        'and pickup with each donor.</p></div>'
    )
    return card, result


def run_network_analysis() -> tuple[str, dict[str, Any]]:
    donors, shelters = get_initial_network_members()
    result = analyze_network_connections(donors, shelters, get_inventory())
    links = result.get("recommended_links", [])
    link_cards = "".join(
        '<div class="network-link">'
        f'<div class="network-score">{int(link["affinity_score"])}<small>fit</small></div>'
        '<div class="network-copy">'
        f'<b>{_safe_text(link["donor_name"])}</b><span>to</span>'
        f'<b>{_safe_text(link["shelter_name"])}</b>'
        f'<small>{_safe_text(link["route_zone"])}</small>'
        f'<p>{_safe_text(link["connection_reason"])}</p>'
        f'<p><b>Next step:</b> {_safe_text(link["recommended_action"])}</p>'
        '</div></div>'
        for link in links
    )
    if not link_cards:
        link_cards = (
            '<div class="notice-card">No verified donor-to-shelter links were returned. '
            f'{_safe_text(result.get("coverage_gap_alert", ""))}</div>'
        )
    card = (
        '<div class="summary-card ai-result-card">'
        '<div class="eyebrow">VERIFIED NETWORK</div>'
        f'<h3>Network health estimate · {int(result.get("network_health_score", 0))}/100</h3>'
        f'<p>{_safe_text(result.get("xai_network_summary", ""))}</p>'
        f'{link_cards}'
        f'<p><b>Coverage watch:</b> {_safe_text(result.get("coverage_gap_alert", ""))}</p>'
        '<p class="result-footnote">Coordination suggestions only. No pickup is reserved '
        'or scheduled by this analysis.</p></div>'
    )
    return card, result


def send_copilot_message(
    message: str,
    history: list[dict[str, Any]] | None,
) -> tuple[list[dict[str, str]], str]:
    conversation = list(history or [])
    if not isinstance(message, str) or not message.strip():
        return conversation, ""
    reply = ask_savefood_chatbot(message.strip(), conversation, get_inventory())
    conversation.extend(
        [
            {"role": "user", "content": message.strip()},
            {"role": "assistant", "content": reply["reply"]},
        ]
    )
    citations = reply.get("cited_record_ids", [])
    if citations:
        conversation[-1]["content"] += "\n\nInventory records: " + ", ".join(citations)
    return conversation, ""


def _theme_css() -> str:
    return """
    .gradio-container { max-width: 1600px !important; background: #fff; }
    #app-main { gap: var(--layout-gap, 1.1rem); padding: .4rem 0 2rem; }
    .gradio-container h1, .gradio-container h2, .gradio-container h3 {
      color: #10251c; letter-spacing: -.025em;
    }
    .gradio-container button:focus-visible,
    .gradio-container input:focus-visible,
    .gradio-container textarea:focus-visible {
      outline: 3px solid #10b981 !important; outline-offset: 2px;
    }
    .hero-banner {
      padding: 1.25rem 0 1.5rem; color: #222; background:#fff;
      border-bottom:1px solid #ebebeb; margin-bottom:1.25rem;
    }
    .hero-kicker, .eyebrow { font-size: .72rem; font-weight: 800; letter-spacing: .14em; }
    .hero-kicker { color: #777; }
    .hero-banner h1 { color: #222 !important; font-size: clamp(2rem, 3.3vw, 3rem); margin: .45rem 0; }
    .hero-banner p { max-width: 720px; margin: 0; color: #626262; font-size: 1.02rem; line-height: 1.6; }
    .hero-pills { display:flex; flex-wrap:wrap; gap:.55rem; margin-top:1rem; }
    .hero-pills span { color:#555; padding:.4rem .72rem; border-radius:999px; border:1px solid #e7e7e7; background:#fff; font-size:.8rem; }
    /* Airbnb-inspired category tabs, with native accessible selection. */
    #workspace-nav { margin:.65rem 0 1.2rem; padding:0 0 .25rem; border-bottom:1px solid #ebebeb; }
    #workspace-nav > div { display:flex!important; flex-direction:row!important; flex-wrap:nowrap!important; gap:clamp(.8rem,2.4vw,2.25rem); overflow-x:auto; scrollbar-width:thin; }
    #workspace-nav label { flex:0 0 auto; min-width:max-content; padding:.75rem .15rem .85rem; border-radius:0; border-bottom:2px solid transparent; color:#717171; transition:color .15s ease,border-color .15s ease; }
    #workspace-nav label:has(input:checked) { background:transparent; border-bottom-color:#222; color:#222; font-weight:750; }
    #workspace-nav label:hover { background:transparent; color:#222; }
    #workspace-nav input { position:absolute; opacity:0; width:1px; height:1px; }
    #workspace-nav label > span { white-space:nowrap; }
    #workspace-sections > div { animation:section-in .2s ease-out; }
    @keyframes section-in { from { opacity:.65; transform:translateY(5px); } to { opacity:1; transform:translateY(0); } }
    .gradio-container button.primary { background:linear-gradient(115deg,#e34f50,#ef6255)!important; border:0!important; border-radius:999px!important; }
    .gradio-container button.primary:hover { filter:brightness(.96); transform:translateY(-1px); }
    #find-search { align-items:center; gap:.3rem; padding:.45rem .55rem .45rem 1rem; margin:1.25rem 0 1.5rem; border:1px solid #dedede; border-radius:999px; background:#fff; box-shadow:0 3px 16px rgba(0,0,0,.08); }
    #find-search > div:first-child { border:0!important; box-shadow:none!important; }
    #find-search textarea { min-height:3.1rem!important; border:0!important; box-shadow:none!important; resize:none; background:transparent!important; }
    #find-search label { color:#555!important; font-size:.78rem!important; font-weight:750!important; }
    #find-search button { min-width:142px; min-height:50px; }
    .listings-heading { margin:1.2rem 0 .75rem; }
    #food-listings .listing-grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(235px,1fr)); gap:1.2rem; }
    .listing-card { overflow:hidden; border-radius:16px; background:#fff; }
    .listing-art { position:relative; min-height:175px; display:grid; place-items:center; overflow:hidden; border-radius:16px; }
    .listing-art:after { content:""; position:absolute; width:170px; height:170px; right:-25px; bottom:-100px; border:1px solid rgba(255,255,255,.6); border-radius:50%; box-shadow:0 0 0 20px rgba(255,255,255,.16),0 0 0 40px rgba(255,255,255,.12); }
    .art-meal { background:linear-gradient(145deg,#f5d6c5,#edb8a0); }
    .art-bakery { background:linear-gradient(145deg,#f5e9c7,#e8d29f); }
    .art-produce { background:linear-gradient(145deg,#dcebd8,#aeca9e); }
    .art-default { background:linear-gradient(145deg,#e6ece9,#c8d6d0); }
    .listing-emoji { font-size:4.4rem; filter:drop-shadow(0 8px 12px rgba(70,45,20,.14)); }
    .listing-art-tag { position:absolute; top:12px; left:12px; z-index:1; padding:.36rem .58rem; border-radius:999px; background:rgba(255,255,255,.84); color:#333; font-size:.68rem; font-weight:800; letter-spacing:.08em; }
    .listing-copy { padding:.8rem .15rem; }
    .listing-place { color:#676767; font-size:.82rem; }
    .listing-copy h3 { margin:.25rem 0 .5rem; color:#222; font-size:1.02rem; }
    .listing-quantity { color:#222; font-weight:750; }
    .listing-quantity span { color:#666; font-size:.83rem; font-weight:450; }
    .listing-pickup { display:flex; justify-content:space-between; gap:.5rem; margin:.65rem 0; padding-top:.55rem; border-top:1px solid #eee; font-size:.82rem; }
    .listing-pickup span { color:#6a6a6a; }
    .listing-pickup b { text-align:right; font-weight:650; }
    .listing-badges { min-height:1.5rem; }
    .empty-listings { padding:1.2rem; border:1px solid #eee; border-radius:14px; color:#666; }
    .summary-card {
      padding: 1.1rem 1.3rem; border: 1px solid #d5e4dc; border-radius: 16px;
      background: linear-gradient(145deg, #ffffff, #f3faf6);
      box-shadow: 0 8px 24px rgba(15, 44, 31, .07); line-height: 1.6;
    }
    .summary-card h3 { margin: 0 0 .6rem; }
    .summary-card p { margin: .35rem 0; }
    .summary-card.success { border-left: 5px solid #059669; }
    .summary-card.error { border-left: 5px solid #d97706; background: #fffaf0; }
    .status-badge {
      display: inline-flex; align-items: center; margin: 2px 4px 2px 0;
      padding: 3px 9px; border-radius: 999px; font-size: .78rem;
      font-weight: 700; white-space: nowrap;
    }
    .status-badge.available { color: #065f46; background: #d1fae5; }
    .status-badge.urgent { color: #92400e; background: #fef3c7; }
    .status-badge.claimed, .status-badge.delivered {
      color: #334155; background: #e2e8f0;
    }
    .kpi-grid {
      display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
      gap: 14px; margin: 8px 0 18px;
    }
    .kpi-card {
      display: flex; flex-direction: column; gap: 10px; min-height: 112px;
      justify-content: center; padding: 18px 20px; border: 1px solid #dce9e2;
      border-radius: 16px; background: linear-gradient(145deg, #fff, #f4faf6);
      box-shadow: 0 8px 24px rgba(15, 44, 31, .07);
    }
    .kpi-card span { color: #475569; font-size: .88rem; font-weight: 650; }
    .kpi-card strong { color: #065f46; font-size: 1.8rem; line-height: 1; }
    .stream-status {
      min-height: 1.6rem; padding: .3rem .1rem; color: #334155;
      font-size: .92rem; font-weight: 600;
    }
    .notice-card {
      padding: 1rem 1.2rem; border-radius: 14px;
      border: 1px solid #e6b968; background: #fff9eb; color: #713f12;
      box-shadow: 0 6px 18px rgba(120, 78, 20, .06);
    }
    .section-intro { color:#52645a; max-width:850px; margin:.1rem 0 1rem; line-height:1.65; }
    .studio-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(290px,1fr)); gap:1rem; }
    .studio-panel { padding:1.15rem; background:#fff; border:1px solid #dfebe4; border-radius:18px; box-shadow:0 8px 24px rgba(15,44,31,.05); }
    .studio-panel h3 { margin:.15rem 0 .4rem; }
    .studio-panel > p { color:#52645a; font-size:.92rem; min-height:3rem; }
    .eyebrow { color:#07805f; }
    .ai-result-card { margin-top:.75rem; }
    .allocation-row { display:grid; grid-template-columns:1.5fr auto 1fr; align-items:center; gap:.8rem; padding:.8rem 0; border-bottom:1px solid #e8efeb; }
    .allocation-row div, .allocation-row span, .allocation-row small { display:block; }
    .allocation-row span, .allocation-row small, .network-copy span, .network-copy small { color:#64756b; font-size:.83rem; }
    .allocation-row strong { color:#087e61; white-space:nowrap; }
    .result-footnote { margin-top:1rem!important; padding-top:.7rem; border-top:1px solid #e8efeb; color:#64756b; font-size:.82rem; }
    .network-link { display:flex; gap:1rem; padding:1rem 0; border-bottom:1px solid #e8efeb; }
    .network-score { flex:0 0 56px; height:56px; display:grid; place-content:center; text-align:center; border-radius:16px; background:#e5f5ed; color:#087e61; font-weight:800; font-size:1.15rem; }
    .network-score small { display:block; font-size:.65rem; font-weight:600; }
    .network-copy { display:grid; gap:.25rem; }
    .network-copy p { margin:.25rem 0; }
    .gradio-container .chatbot { border:1px solid #dfebe4; border-radius:16px; }
    @media (max-width: 640px) {
      #workspace-nav { margin:.35rem 0 1rem; }
      #workspace-nav > div { gap:1.15rem; }
      #workspace-nav label { padding:.65rem .05rem .75rem; font-size:.84rem; }
      #find-search { border-radius:22px; align-items:stretch; flex-direction:column; padding:.75rem; }
      #find-search button { width:100%; }
      .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 9px; }
      .kpi-card { min-height: 96px; padding: 14px; }
      .kpi-card strong { font-size: 1.45rem; }
      .allocation-row { grid-template-columns:1fr auto; }
      .allocation-row small { grid-column:1/-1; }
    }
    """


INITIAL_INVENTORY = get_inventory()
INITIAL_METRICS = _impact_metrics()
INITIAL_ANALYTICS = _analytics()
INITIAL_HOTELS = sorted({record["hotel"] for record in INITIAL_INVENTORY})
INITIAL_RECORD_IDS = [record["record_id"] for record in INITIAL_INVENTORY]


with gr.Blocks(
    title="RE:SOURCE AI | SaveFood",
    fill_width=True,
) as demo:
    with gr.Sidebar(label="SaveFood menu", open=False, width=285):
        gr.Markdown("## RE:SOURCE AI")
        gr.Markdown("### Workspace controls")
        layout_density = gr.Radio(
            ["Comfortable", "Compact"],
            value="Comfortable",
            label="Interface density",
        )
        density_style = gr.HTML(
            value=density_stylesheet("Comfortable"),
            elem_id="density-style",
            show_label=False,
        )
        role_filter = gr.Dropdown(
            [
                "All Modules",
                "Hotel Donor",
                "Shelter Receiver",
                "Evaluator / Admin",
            ],
            value="All Modules",
            label="Quick role / view filter",
        )
        role_hint = gr.Markdown(role_guidance("All Modules"))
        raw_json_toggle = gr.Checkbox(
            value=False,
            label="Show raw AI JSON panels",
        )
        gr.Markdown("### Live impact tracker")
        active_batches = gr.Number(
            value=INITIAL_METRICS[0],
            label="Active surplus batches",
            interactive=False,
            precision=0,
        )
        meals_saved = gr.Number(
            value=INITIAL_METRICS[1],
            label="Estimated meals saved",
            interactive=False,
            precision=0,
        )
        co2_prevented = gr.Number(
            value=INITIAL_METRICS[2],
            label="CO₂ prevented (kg)",
            interactive=False,
            precision=1,
        )
        gr.Markdown(
            "Sidebar figures are estimated potential from logged batches; analytics count "
            "realized impact only after delivery."
        )

    with gr.Column(elem_id="app-main"):
        gr.HTML(
            '<section class="hero-banner">'
            '<div class="hero-kicker">RE:SOURCE · KARACHI FOOD RESCUE</div>'
            '<h1>Find good food near you.</h1>'
            '<p>Discover surplus shared by local kitchens and hotels, then coordinate a pickup '
            'with a verified donor.</p>'
            '<div class="hero-pills"><span>✦ Inventory-grounded matching</span>'
            '<span>↗ Local surplus</span><span>♡ Human confirmed</span></div></section>'
        )

        workspace_nav = gr.Radio(
            WORKSPACE_SECTIONS,
            value=WORKSPACE_SECTIONS[0],
            label="Explore resource tools",
            show_label=False,
            container=False,
            elem_id="workspace-nav",
        )

        with gr.Column(elem_id="workspace-sections"):
            with gr.Column(visible=True, elem_id="section-find-food") as find_food_section:
                gr.Markdown(
                    "### Search available surplus\nDescribe what your shelter needs and when you need it."
                )
                with gr.Row(elem_id="find-search"):
                    shelter_request = gr.Textbox(
                        label="Food, servings, dietary needs, pickup time",
                        placeholder="50 halal meals for tonight, vegetarian if possible",
                        lines=2,
                        scale=7,
                    )
                    match_button = gr.Button("Search", variant="primary", scale=1)
                match_progress = gr.Markdown(elem_classes=["stream-status"])
                match_summary = gr.HTML(
                    '<div class="summary-card">Submit a shelter request to search available stock.</div>'
                )
                match_json = gr.JSON(
                    value={
                        "match_found": False,
                        "hotel": "",
                        "item": "",
                        "quantity": "",
                        "reasoning": "No request has been submitted.",
                    },
                    label="Verified match JSON",
                    visible=False,
                )
                gr.Markdown("### Available surplus nearby", elem_classes=["listings-heading"])
                receiver_table = gr.HTML(value=_receiver_cards(), elem_id="food-listings")

            with gr.Column(visible=False, elem_id="section-donate") as donate_section:
                gr.Markdown("### Share a surplus batch\nLog food so nearby shelters can find it.", elem_classes=["section-intro"])
                with gr.Row():
                    donor_hotel = gr.Textbox(label="Hotel name")
                    donor_item = gr.Textbox(label="Food item")
                with gr.Row():
                    donor_category = gr.Dropdown(
                        sorted(CATEGORIES),
                        value="Hot Meal",
                        label="Category",
                    )
                    donor_quantity = gr.Textbox(
                        label="Quantity / servings",
                        placeholder="20 kg, 80 meals, or 80 servings",
                    )
                with gr.Row():
                    donor_storage = gr.Dropdown(
                        sorted(STORAGE_CONDITIONS),
                        value="Room Temp",
                        label="Storage condition",
                    )
                    donor_pickup = gr.Textbox(
                        label="Pickup deadline",
                        placeholder="Today, 8:00 PM",
                    )
                donor_submit = gr.Button("Add surplus batch", variant="primary")
                donor_status = gr.Markdown()
                donor_table = gr.Dataframe(
                    value=_inventory_rows(INITIAL_INVENTORY),
                    headers=INVENTORY_HEADERS,
                    datatype=INVENTORY_DATATYPES,
                    type="array",
                    interactive=False,
                    label="Shared inventory",
                    show_search="search",
                )

            with gr.Column(visible=False, elem_id="section-inventory") as inventory_section:
                gr.Markdown(
                    "Filter current batches, then claim an available batch or mark a "
                    "claimed batch delivered."
                )
                with gr.Row():
                    status_filter = gr.Dropdown(
                        ["All", "AVAILABLE", "CLAIMED", "COMPLETED"],
                        value="All",
                        label="Status",
                    )
                    category_filter = gr.Dropdown(
                        ["All", *sorted(CATEGORIES)],
                        value="All",
                        label="Category",
                    )
                    hotel_filter = gr.Textbox(
                        label="Hotel contains",
                        placeholder="Optional",
                    )
                filter_button = gr.Button("Apply filters")
                master_table = gr.Dataframe(
                    value=_inventory_rows(INITIAL_INVENTORY),
                    headers=INVENTORY_HEADERS,
                    datatype=INVENTORY_DATATYPES,
                    type="array",
                    interactive=False,
                    label="Master inventory",
                    show_search="search",
                )
                with gr.Row():
                    record_selector = gr.Dropdown(
                        choices=INITIAL_RECORD_IDS,
                        value=INITIAL_RECORD_IDS[0] if INITIAL_RECORD_IDS else None,
                        label="Inventory record",
                    )
                    shelter_claimant = gr.Textbox(
                        label="Claiming shelter",
                        placeholder="Shelter name",
                    )
                with gr.Row():
                    claim_button = gr.Button("Mark Claimed")
                    delivered_button = gr.Button(
                        "Mark Delivered",
                        variant="primary",
                    )
                inventory_action_status = gr.Markdown()

            with gr.Column(visible=False, elem_id="section-food-safety") as food_safety_section:
                gr.Markdown(
                    "Advisory only. Missing preparation or measured-temperature details "
                    "cannot be inferred."
                )
                safety_food = gr.Textbox(label="Food item")
                safety_prep_time = gr.Textbox(
                    label="Preparation time",
                    placeholder="For example: prepared today at 2:00 PM",
                )
                safety_storage_temp = gr.Textbox(
                    label="Storage condition / measured temperature",
                    placeholder="For example: refrigerated, 4 °C measured",
                )
                safety_button = gr.Button("Check food handling", variant="primary")
                safety_progress = gr.Markdown(elem_classes=["stream-status"])
                safety_summary = gr.Markdown()
                safety_json = gr.JSON(
                    label="Food-safety JSON",
                    visible=False,
                )

            with gr.Column(visible=False, elem_id="section-dispatch") as dispatch_section:
                gr.Markdown(
                    "Suggestions are planning aids only. This demo has no live map, "
                    "traffic, or vehicle-availability data."
                )
                with gr.Row():
                    dispatch_hotel = gr.Dropdown(
                        choices=INITIAL_HOTELS,
                        value=INITIAL_HOTELS[0] if INITIAL_HOTELS else None,
                        label="Hotel / donor",
                    )
                    dispatch_shelter = gr.Textbox(
                        label="Shelter / receiver",
                        placeholder="Community Kitchen",
                    )
                dispatch_urgency = gr.Dropdown(
                    ["Urgent", "Today", "Flexible"],
                    value="Today",
                    label="Urgency",
                )
                dispatch_button = gr.Button(
                    "Plan dispatch",
                    variant="primary",
                )
                dispatch_progress = gr.Markdown(elem_classes=["stream-status"])
                dispatch_summary = gr.Markdown()
                dispatch_json = gr.JSON(
                    label="Dispatch plan JSON",
                    visible=False,
                )

            with gr.Column(visible=False, elem_id="section-impact") as impact_section:
                analytics_kpis = gr.HTML(value=INITIAL_ANALYTICS[3])
                analytics_summary = gr.Markdown(INITIAL_ANALYTICS[2])
                analytics_plot = gr.BarPlot(
                    value=INITIAL_ANALYTICS[0],
                    x="Hotel",
                    y="Meals Rescued",
                    sort="-y",
                    color_map={"Meals Rescued": "#059669"},
                    height=360,
                    label="Surplus and delivered meals by hotel",
                )
                hotel_impact_table = gr.Dataframe(
                    value=INITIAL_ANALYTICS[1],
                    headers=HOTEL_IMPACT_HEADERS,
                    datatype=["str", "number", "number", "number", "number", "number"],
                    type="array",
                    interactive=False,
                    label="Hotel contribution summary",
                )
                forecast_button = gr.Button(
                    "Analyze surplus trends with AI",
                    variant="primary",
                )
                forecast_progress = gr.Markdown(elem_classes=["stream-status"])
                forecast_summary = gr.Markdown()
                forecast_json = gr.JSON(
                    label="Surplus forecast JSON",
                    visible=False,
                )

            with gr.Column(visible=False, elem_id="section-ai-studio") as ai_studio_section:
                gr.Markdown(
                    "### Advanced decision support\n"
                    "Run auditable multi-donor planning, map verified member gaps, or ask the live-inventory copilot.",
                    elem_classes=["section-intro"],
                )
                with gr.Row(equal_height=False):
                    with gr.Column(elem_classes=["studio-panel"]):
                        gr.HTML("<div class='eyebrow'>01 · EXPLAINABLE ALLOCATION</div><h3>Multi-donor match</h3><p>Match a shelter request against whole, available inventory records. Every suggested record is checked by the backend.</p>")
                        xai_request = gr.Textbox(
                            label="Shelter request",
                            placeholder="For example: 100 halal meals for tonight; vegetarian options preferred.",
                            lines=3,
                        )
                        xai_button = gr.Button("Build verified plan", variant="primary")
                        xai_result = gr.HTML('<div class="summary-card">Add a request to see a grounded allocation plan and evidence audit.</div>')
                        xai_json = gr.JSON(label="Full explainability record", visible=False)
                    with gr.Column(elem_classes=["studio-panel"]):
                        gr.HTML("<div class='eyebrow'>02 · NETWORK INTELLIGENCE</div><h3>Donor ↔ shelter links</h3><p>Find coordination opportunities from verified donor and shelter profiles, zones, and current stock.</p>")
                        gr.Markdown("The model only sees verified members and available inventory. Scores are estimates, and suggestions never reserve a pickup.")
                        network_button = gr.Button("Analyze the network", variant="primary")
                        network_result = gr.HTML('<div class="summary-card">Run the network analysis to see proposed links and coverage notes.</div>')
                        network_json = gr.JSON(label="Network analysis record", visible=False)
                with gr.Row():
                    with gr.Column(elem_classes=["studio-panel"]):
                        gr.HTML("<div class='eyebrow'>03 · INVENTORY COPILOT</div><h3>Ask RE:SOURCE AI</h3><p>Ask about available food, app workflows, matching, or responsible handling. Inventory answers cite their source records.</p>")
                        copilot_chat = gr.Chatbot(label="RE:SOURCE AI Copilot", height=330)
                        with gr.Row():
                            copilot_input = gr.Textbox(label="Your question", placeholder="What urgent food is available?", scale=5)
                            copilot_send = gr.Button("Ask", variant="primary", scale=1)
                        gr.Markdown("The copilot is advisory. Confirm inventory, food safety, and pickup directly with the people involved.")

                with gr.Accordion("Responsible AI and how it works", open=False):
                    gr.Markdown(
                    """
### How the system works

**Hotel donation → validated in-memory inventory → OpenAI JSON-object analysis → backend
record verification → shelter review and donor confirmation.**

### Grounding and limitations

- Resource matching receives only records marked **AVAILABLE**. The backend verifies the
  selected record ID and exact quantity before presenting a match.
- JSON formatting constrains output shape; it does not prove that AI reasoning is true.
- Safety, dispatch, and trend results are advisory. The app does not certify food safety,
  calculate a real road route, or reserve stock.
- A batch counts as meals saved and CO₂ prevented only after a user marks it delivered.

### Responsible AI & food safety

AI-generated matches require manual confirmation with the hotel. Food safety, accurate
preparation-time and temperature records, packaging, and safe handling remain the donor's
responsibility. Trained staff must make the final decision before food is distributed.
"""
                    )

        gr.HTML(
            '<div class="notice-card"><b>Responsible AI notice:</b> AI matches require '
            "manual confirmation with the donor. Food safety and safe handling remain "
            "the donor's responsibility.</div>"
        )

    refresh_outputs = [
        receiver_table,
        donor_table,
        master_table,
        record_selector,
        dispatch_hotel,
        active_batches,
        meals_saved,
        co2_prevented,
        analytics_plot,
        hotel_impact_table,
        analytics_summary,
        analytics_kpis,
    ]

    workspace_nav.change(
        fn=select_workspace_section,
        inputs=workspace_nav,
        outputs=[
            find_food_section,
            donate_section,
            inventory_section,
            food_safety_section,
            dispatch_section,
            impact_section,
            ai_studio_section,
        ],
    )

    match_button.click(
        fn=stream_shelter_request,
        inputs=shelter_request,
        outputs=[match_progress, match_summary, match_json, receiver_table],
    )
    donor_submit.click(
        fn=add_donor_surplus,
        inputs=[
            donor_hotel,
            donor_item,
            donor_category,
            donor_quantity,
            donor_storage,
            donor_pickup,
        ],
        outputs=[
            donor_status,
            *refresh_outputs,
            donor_hotel,
            donor_item,
            donor_category,
            donor_quantity,
            donor_storage,
            donor_pickup,
        ],
    )
    filter_button.click(
        fn=filter_master_table,
        inputs=[status_filter, category_filter, hotel_filter],
        outputs=master_table,
    )
    claim_button.click(
        fn=claim_batch,
        inputs=[record_selector, shelter_claimant],
        outputs=[inventory_action_status, *refresh_outputs],
    )
    delivered_button.click(
        fn=mark_batch_delivered,
        inputs=record_selector,
        outputs=[inventory_action_status, *refresh_outputs],
    )
    safety_button.click(
        fn=stream_food_safety,
        inputs=[safety_food, safety_prep_time, safety_storage_temp],
        outputs=[safety_progress, safety_summary, safety_json],
    )
    dispatch_button.click(
        fn=stream_dispatch_plan,
        inputs=[dispatch_hotel, dispatch_shelter, dispatch_urgency],
        outputs=[dispatch_progress, dispatch_summary, dispatch_json],
    )
    forecast_button.click(
        fn=stream_trend_forecast,
        outputs=[forecast_progress, forecast_summary, forecast_json],
    )
    xai_button.click(
        fn=run_explainable_match,
        inputs=xai_request,
        outputs=[xai_result, xai_json],
    )
    network_button.click(
        fn=run_network_analysis,
        outputs=[network_result, network_json],
    )
    copilot_send.click(
        fn=send_copilot_message,
        inputs=[copilot_input, copilot_chat],
        outputs=[copilot_chat, copilot_input],
    )
    copilot_input.submit(
        fn=send_copilot_message,
        inputs=[copilot_input, copilot_chat],
        outputs=[copilot_chat, copilot_input],
    )
    layout_density.change(
        fn=density_stylesheet,
        inputs=layout_density,
        outputs=density_style,
    )
    role_filter.change(
        fn=role_guidance,
        inputs=role_filter,
        outputs=role_hint,
    )
    raw_json_toggle.change(
        fn=toggle_json_visibility,
        inputs=raw_json_toggle,
        outputs=[
            match_json,
            safety_json,
            dispatch_json,
            forecast_json,
            xai_json,
            network_json,
        ],
    )


if __name__ == "__main__":
    demo.queue()
    demo.launch(
        server_name="127.0.0.1",
        server_port=(
            int(os.environ["GRADIO_SERVER_PORT"])
            if os.environ.get("GRADIO_SERVER_PORT")
            else None
        ),
        prevent_thread_lock=True,
        show_error=True,
        theme=gr.themes.Soft(primary_hue="emerald", neutral_hue="slate"),
        css=_theme_css(),
    )
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
