"""Build a static GA4 KPI dashboard from the local BigQuery CSV export.

The script uses only the Python standard library so the GitHub-ready report can
be regenerated without installing Streamlit, pandas, or charting packages.
"""

from __future__ import annotations

import csv
import html
import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CSV_PATH = ROOT / "GA4_Google_merchendisestore_bigquery.csv"
DOCS_DIR = ROOT / "docs"
REPORTS_DIR = ROOT / "reports"
DATA_DIR = DOCS_DIR / "data"
SUMMARY_PATH = DATA_DIR / "kpi_summary.json"
HTML_PATH = DOCS_DIR / "index.html"
REPORT_PATH = REPORTS_DIR / "kpi-report.md"

CREATED_BY = "Created by Hieu Nguyen"

FUNNEL_STAGES = [
    ("session_start", "Sessions"),
    ("view_item", "Viewed item"),
    ("add_to_cart", "Added to cart"),
    ("begin_checkout", "Started checkout"),
    ("add_shipping_info", "Added shipping"),
    ("add_payment_info", "Added payment"),
    ("purchase", "Purchased"),
]

NULL_LABELS = {"", "(not set)", "(data deleted)", "<Other>", "None", "null"}


def clean_label(value: str | None, fallback: str = "Unknown") -> str:
    if value is None:
        return fallback
    cleaned = value.strip()
    return fallback if cleaned in NULL_LABELS else cleaned


def parse_float(value: str | None) -> float:
    if not value:
        return 0.0
    try:
        return float(value)
    except ValueError:
        return 0.0


def safe_percent(numerator: float, denominator: float) -> float:
    return (numerator / denominator * 100.0) if denominator else 0.0


def get(row: list[str], indexes: dict[str, int], column: str) -> str:
    idx = indexes.get(column)
    if idx is None or idx >= len(row):
        return ""
    return row[idx]


def format_date_key(date_key: str) -> str:
    try:
        return datetime.strptime(date_key, "%Y%m%d").strftime("%b %d, %Y")
    except ValueError:
        return date_key


def revenue_from_row(row: list[str], indexes: dict[str, int]) -> float:
    for column in (
        "ecommerce_purchase_revenue_in_usd",
        "ecommerce_purchase_revenue",
        "event_value_in_usd",
    ):
        value = parse_float(get(row, indexes, column))
        if value:
            return value
    return 0.0


def session_key(row: list[str], indexes: dict[str, int]) -> str:
    session_id = get(row, indexes, "ga_session_id")
    user_id = get(row, indexes, "user_pseudo_id") or get(row, indexes, "user_id")
    if session_id and user_id:
        return f"{user_id}|{session_id}"
    return ""


def transaction_key(row: list[str], indexes: dict[str, int]) -> str:
    for column in ("transaction_id", "ecommerce_transaction_id", "event_id"):
        value = get(row, indexes, column)
        if value and value not in NULL_LABELS:
            return value
    key = session_key(row, indexes)
    timestamp = get(row, indexes, "event_timestamp")
    return f"{key}|{timestamp}" if key or timestamp else ""


def source_medium(row: list[str], indexes: dict[str, int]) -> str:
    source = clean_label(
        get(row, indexes, "traffic_source") or get(row, indexes, "SOURCE"), "(direct)"
    )
    medium = clean_label(
        get(row, indexes, "traffic_medium") or get(row, indexes, "medium"), "(none)"
    )
    return f"{source} / {medium}"


def top_items(counter: Counter[str], limit: int = 10) -> list[dict[str, Any]]:
    return [{"name": name, "value": value} for name, value in counter.most_common(limit)]


def format_money(value: float) -> str:
    return f"${value:,.0f}"


def format_count(value: float) -> str:
    return f"{value:,.0f}"


def md_cell(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def month_label(month_key: str) -> str:
    return datetime.strptime(month_key, "%Y%m").strftime("%b %Y")


def funnel_stage(summary: dict[str, Any], event_name: str) -> dict[str, Any]:
    return next(
        (item for item in summary["funnel"] if item["event"] == event_name),
        {"sessions": 0, "overall_rate": 0.0, "step_rate": 0.0, "label": event_name},
    )


def build_business_insights(summary: dict[str, Any]) -> list[dict[str, str]]:
    kpis = summary["kpis"]
    daily = summary["daily"]
    session_starts = funnel_stage(summary, "session_start")["sessions"] or kpis["total_sessions"]

    monthly: defaultdict[str, dict[str, float]] = defaultdict(
        lambda: {"revenue": 0.0, "sessions": 0.0, "purchases": 0.0}
    )
    for day in daily:
        month_key = day["date"][:6]
        monthly[month_key]["revenue"] += day["revenue"]
        monthly[month_key]["sessions"] += day["sessions"]
        monthly[month_key]["purchases"] += day["purchases"]

    best_day = max(daily, key=lambda day: day["revenue"]) if daily else {}
    best_month_key = max(monthly, key=lambda key: monthly[key]["revenue"]) if monthly else ""
    best_month = monthly[best_month_key] if best_month_key else {}

    top_channel = summary["top_channels"][0] if summary["top_channels"] else {"name": "Unknown", "value": 0}
    second_channel = (
        summary["top_channels"][1]
        if len(summary["top_channels"]) > 1
        else {"name": "Unknown", "value": 0}
    )
    top_country = summary["top_countries"][0] if summary["top_countries"] else {"name": "Unknown", "value": 0}
    top_country_3_sessions = sum(item["value"] for item in summary["top_countries"][:3])
    top_device = summary["top_devices"][0] if summary["top_devices"] else {"name": "Unknown", "value": 0}
    device_total = sum(item["value"] for item in summary["top_devices"]) or session_starts
    top_page = summary["top_pages"][0] if summary["top_pages"] else {"name": "Unknown", "value": 0}
    total_page_views = next(
        (item["value"] for item in summary["top_events"] if item["name"] == "page_view"),
        sum(item["value"] for item in summary["top_pages"]),
    )

    biggest_drop = {"from": "Unknown", "to": "Unknown", "lost": 0, "drop_rate": 0.0}
    for previous, current in zip(summary["funnel"], summary["funnel"][1:]):
        lost = previous["sessions"] - current["sessions"]
        drop_rate = 100.0 - current["step_rate"]
        if lost > biggest_drop["lost"]:
            biggest_drop = {
                "from": previous["label"],
                "to": current["label"],
                "lost": lost,
                "drop_rate": drop_rate,
            }

    begin_checkout = funnel_stage(summary, "begin_checkout")
    purchase = funnel_stage(summary, "purchase")
    checkout_to_purchase = safe_percent(purchase["sessions"], begin_checkout["sessions"])

    insights = [
        {
            "category": "Revenue",
            "title": "Holiday period carried ecommerce performance",
            "insight": (
                f"The strongest revenue day was {best_day.get('label', 'N/A')} at "
                f"{format_money(best_day.get('revenue', 0.0))}. "
                f"{month_label(best_month_key) if best_month_key else 'The top month'} "
                f"was the top month with {format_money(best_month.get('revenue', 0.0))} "
                f"from {format_count(best_month.get('purchases', 0.0))} purchases."
            ),
            "recommended_action": (
                "Use the winning holiday product mix and promotion calendar as the baseline "
                "for future seasonal campaigns."
            ),
        },
        {
            "category": "Funnel",
            "title": "Product discovery is the largest conversion constraint",
            "insight": (
                f"The biggest funnel loss is from {biggest_drop['from']} to "
                f"{biggest_drop['to']}: {format_count(biggest_drop['lost'])} sessions drop "
                f"off, a {biggest_drop['drop_rate']:.1f}% step loss."
            ),
            "recommended_action": (
                "Improve landing-page paths into category and product pages with clearer "
                "merchandising, search, and above-the-fold product entry points."
            ),
        },
        {
            "category": "Checkout",
            "title": "Checkout intent is valuable but still leaks revenue",
            "insight": (
                f"{format_count(begin_checkout['sessions'])} sessions started checkout and "
                f"{format_count(purchase['sessions'])} reached purchase, a "
                f"{checkout_to_purchase:.1f}% checkout-to-purchase completion rate."
            ),
            "recommended_action": (
                "Prioritize checkout friction checks around shipping clarity, payment errors, "
                "promo-code handling, and trust signals."
            ),
        },
        {
            "category": "Acquisition",
            "title": "Direct and organic traffic dominate demand",
            "insight": (
                f"{top_channel['name']} contributes {format_count(top_channel['value'])} "
                f"sessions ({safe_percent(top_channel['value'], session_starts):.1f}% of "
                f"session starts), followed by {second_channel['name']} at "
                f"{format_count(second_channel['value'])} sessions."
            ),
            "recommended_action": (
                "Protect organic visibility and tighten campaign tagging so high-intent "
                "traffic is not over-attributed to direct."
            ),
        },
        {
            "category": "Market",
            "title": "Demand is concentrated in a few core countries",
            "insight": (
                f"{top_country['name']} is the largest market with "
                f"{format_count(top_country['value'])} sessions "
                f"({safe_percent(top_country['value'], session_starts):.1f}%). "
                f"The top three countries combine for "
                f"{safe_percent(top_country_3_sessions, session_starts):.1f}% of session starts."
            ),
            "recommended_action": (
                "Keep the United States experience fully optimized while testing localized "
                "shipping, currency, and messaging for India and Canada."
            ),
        },
        {
            "category": "Experience",
            "title": "Desktop leads, but mobile is too large to treat as secondary",
            "insight": (
                f"{top_device['name'].title()} accounts for "
                f"{safe_percent(top_device['value'], device_total):.1f}% of tracked device "
                f"sessions. Mobile and tablet still represent the remaining "
                f"{safe_percent(device_total - top_device['value'], device_total):.1f}%."
            ),
            "recommended_action": (
                "Audit mobile product discovery and checkout usability before the next "
                "campaign period."
            ),
        },
        {
            "category": "Content",
            "title": "The home page is the primary merchandising gateway",
            "insight": (
                f"{top_page['name']} generated {format_count(top_page['value'])} views, "
                f"{safe_percent(top_page['value'], total_page_views):.1f}% of all page_view "
                "events."
            ),
            "recommended_action": (
                "Use the home page to route shoppers into the highest-margin categories and "
                "make campaign landing paths measurable."
            ),
        },
    ]
    return insights


def build_summary() -> dict[str, Any]:
    if not CSV_PATH.exists():
        raise FileNotFoundError(f"Expected raw export at {CSV_PATH}")

    csv.field_size_limit(2**31 - 1)

    event_counts: Counter[str] = Counter()
    device_sessions: Counter[str] = Counter()
    country_sessions: Counter[str] = Counter()
    channel_sessions: Counter[str] = Counter()
    page_views: Counter[str] = Counter()
    daily_events: Counter[str] = Counter()
    daily_engagement_ms: Counter[str] = Counter()

    users: set[str] = set()
    sessions: set[str] = set()
    engaged_sessions: set[str] = set()
    daily_users: defaultdict[str, set[str]] = defaultdict(set)
    daily_sessions: defaultdict[str, set[str]] = defaultdict(set)
    funnel_sessions: dict[str, set[str]] = {stage: set() for stage, _ in FUNNEL_STAGES}

    transaction_revenue: dict[str, float] = {}
    transaction_date: dict[str, str] = {}

    total_events = 0
    min_date = ""
    max_date = ""

    with CSV_PATH.open("r", encoding="utf-8-sig", newline="") as file:
        reader = csv.reader(file)
        header = next(reader)
        indexes = {column: idx for idx, column in enumerate(header)}

        for row in reader:
            total_events += 1
            date_key = get(row, indexes, "event_date")
            event_name = get(row, indexes, "event_name")
            user = get(row, indexes, "user_pseudo_id") or get(row, indexes, "user_id")
            key = session_key(row, indexes)

            if date_key:
                min_date = date_key if not min_date else min(min_date, date_key)
                max_date = date_key if not max_date else max(max_date, date_key)
                daily_events[date_key] += 1

            if event_name:
                event_counts[event_name] += 1

            if user:
                users.add(user)
                if date_key:
                    daily_users[date_key].add(user)

            if key:
                sessions.add(key)
                if date_key:
                    daily_sessions[date_key].add(key)

            engagement_ms = parse_float(get(row, indexes, "engagement_time_msec"))
            if date_key and engagement_ms:
                daily_engagement_ms[date_key] += engagement_ms

            if get(row, indexes, "session_engaged") in {"1", "1.0", "true", "True"}:
                if key:
                    engaged_sessions.add(key)

            if event_name in funnel_sessions and key:
                funnel_sessions[event_name].add(key)

            if event_name == "session_start":
                device_sessions[clean_label(get(row, indexes, "device_category"))] += 1
                country_sessions[clean_label(get(row, indexes, "geo_country"))] += 1
                channel_sessions[source_medium(row, indexes)] += 1

            if event_name == "page_view":
                page_title = clean_label(get(row, indexes, "page_title"), "")
                page_location = clean_label(get(row, indexes, "page_location"), "")
                page_views[page_title or page_location or "Untitled page"] += 1

            if event_name == "purchase":
                tx_key = transaction_key(row, indexes)
                if tx_key:
                    revenue = revenue_from_row(row, indexes)
                    if tx_key not in transaction_revenue or revenue > transaction_revenue[tx_key]:
                        transaction_revenue[tx_key] = revenue
                        transaction_date[tx_key] = date_key

    daily_purchases: Counter[str] = Counter()
    daily_revenue: Counter[str] = Counter()
    for tx_key, revenue in transaction_revenue.items():
        date_key = transaction_date.get(tx_key, "")
        if not date_key:
            continue
        daily_purchases[date_key] += 1
        daily_revenue[date_key] += revenue

    sorted_dates = sorted(daily_events)
    daily = []
    for date_key in sorted_dates:
        day_sessions = len(daily_sessions[date_key])
        day_purchases = daily_purchases[date_key]
        daily.append(
            {
                "date": date_key,
                "label": datetime.strptime(date_key, "%Y%m%d").strftime("%b %d"),
                "events": daily_events[date_key],
                "users": len(daily_users[date_key]),
                "sessions": day_sessions,
                "revenue": round(daily_revenue[date_key], 2),
                "purchases": day_purchases,
                "conversion_rate": round(safe_percent(day_purchases, day_sessions), 2),
                "avg_engagement_seconds": round(
                    daily_engagement_ms[date_key] / 1000.0 / day_sessions, 1
                )
                if day_sessions
                else 0.0,
            }
        )

    total_sessions = len(sessions)
    total_users = len(users)
    total_purchases = len(transaction_revenue)
    total_revenue = round(sum(transaction_revenue.values()), 2)
    total_engagement_seconds = sum(daily_engagement_ms.values()) / 1000.0

    funnel = []
    starting_sessions = len(funnel_sessions["session_start"]) or total_sessions
    previous_count = starting_sessions
    for event_name, label in FUNNEL_STAGES:
        count = len(funnel_sessions[event_name])
        funnel.append(
            {
                "event": event_name,
                "label": label,
                "sessions": count,
                "overall_rate": round(safe_percent(count, starting_sessions), 2),
                "step_rate": round(safe_percent(count, previous_count), 2)
                if previous_count
                else 0.0,
            }
        )
        previous_count = count or previous_count

    summary = {
        "metadata": {
            "title": "Google Merchandise Store GA4 KPI Dashboard",
            "created_by": CREATED_BY,
            "source_file": CSV_PATH.name,
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "date_range": {
                "start": format_date_key(min_date),
                "end": format_date_key(max_date),
                "start_key": min_date,
                "end_key": max_date,
            },
            "raw_rows": total_events,
        },
        "kpis": {
            "total_revenue": total_revenue,
            "total_purchases": total_purchases,
            "total_events": total_events,
            "total_users": total_users,
            "total_sessions": total_sessions,
            "engaged_sessions": len(engaged_sessions),
            "engagement_rate": round(safe_percent(len(engaged_sessions), total_sessions), 2),
            "conversion_rate": round(safe_percent(total_purchases, total_sessions), 2),
            "average_order_value": round(total_revenue / total_purchases, 2)
            if total_purchases
            else 0.0,
            "events_per_session": round(total_events / total_sessions, 2)
            if total_sessions
            else 0.0,
            "average_engagement_seconds": round(
                total_engagement_seconds / total_sessions, 1
            )
            if total_sessions
            else 0.0,
        },
        "daily": daily,
        "funnel": funnel,
        "top_events": top_items(event_counts, 12),
        "top_devices": top_items(device_sessions, 8),
        "top_countries": top_items(country_sessions, 12),
        "top_channels": top_items(channel_sessions, 12),
        "top_pages": top_items(page_views, 12),
    }
    summary["business_insights"] = build_business_insights(summary)
    return summary


def metric_card(label: str, value: str, detail: str) -> str:
    return f"""
          <article class="metric-card">
            <p>{html.escape(label)}</p>
            <strong>{html.escape(value)}</strong>
            <span>{html.escape(detail)}</span>
          </article>"""


def write_html(summary: dict[str, Any]) -> None:
    kpis = summary["kpis"]
    meta = summary["metadata"]
    summary_json = json.dumps(summary, separators=(",", ":")).replace("</", "<\\/")

    cards = "\n".join(
        [
            metric_card(
                "Revenue",
                f"${kpis['total_revenue']:,.0f}",
                f"AOV ${kpis['average_order_value']:,.2f}",
            ),
            metric_card(
                "Purchases",
                f"{kpis['total_purchases']:,}",
                f"{kpis['conversion_rate']:.2f}% conversion",
            ),
            metric_card(
                "Sessions",
                f"{kpis['total_sessions']:,}",
                f"{kpis['engagement_rate']:.1f}% engaged",
            ),
            metric_card(
                "Users",
                f"{kpis['total_users']:,}",
                f"{kpis['events_per_session']:.1f} events/session",
            ),
            metric_card(
                "Events",
                f"{kpis['total_events']:,}",
                f"{kpis['average_engagement_seconds']:.1f}s avg engagement",
            ),
        ]
    )

    html_doc = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(meta['title'])}</title>
  <style>
    :root {{
      color-scheme: light;
      --ink: #18212f;
      --muted: #5c6678;
      --line: #d8dee8;
      --panel: #ffffff;
      --wash: #f4f7fb;
      --green: #0f9f6e;
      --blue: #2f6fed;
      --amber: #d58a18;
      --red: #c94a4a;
      --teal: #168c96;
      --shadow: 0 18px 50px rgba(24, 33, 47, 0.10);
    }}

    * {{ box-sizing: border-box; }}

    body {{
      margin: 0;
      font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      color: var(--ink);
      background:
        linear-gradient(180deg, #edf3f9 0, #f8fafc 360px, #ffffff 100%);
    }}

    .dashboard {{
      width: min(1380px, calc(100vw - 32px));
      margin: 0 auto;
      padding: 28px 0 40px;
    }}

    .hero {{
      min-height: 260px;
      display: grid;
      grid-template-columns: minmax(0, 1.4fr) minmax(280px, 0.6fr);
      gap: 20px;
      align-items: end;
      padding: 30px 0 24px;
      border-bottom: 1px solid rgba(24, 33, 47, 0.12);
    }}

    .eyebrow {{
      margin: 0 0 12px;
      color: var(--teal);
      font-size: 0.78rem;
      font-weight: 800;
      letter-spacing: 0;
      text-transform: uppercase;
    }}

    h1 {{
      max-width: 920px;
      margin: 0;
      font-size: clamp(2rem, 4vw, 4.2rem);
      line-height: 1;
      letter-spacing: 0;
    }}

    .subtitle {{
      max-width: 780px;
      margin: 18px 0 0;
      color: var(--muted);
      font-size: 1.03rem;
      line-height: 1.65;
    }}

    .report-meta {{
      display: grid;
      gap: 10px;
      justify-self: end;
      width: min(100%, 360px);
      padding: 18px;
      background: rgba(255, 255, 255, 0.72);
      border: 1px solid rgba(24, 33, 47, 0.14);
      border-radius: 8px;
      box-shadow: var(--shadow);
      backdrop-filter: blur(10px);
    }}

    .report-meta div {{
      display: flex;
      justify-content: space-between;
      gap: 16px;
      color: var(--muted);
      font-size: 0.88rem;
    }}

    .report-meta strong {{
      color: var(--ink);
      text-align: right;
    }}

    .metric-grid {{
      display: grid;
      grid-template-columns: repeat(5, minmax(170px, 1fr));
      gap: 14px;
      margin: 24px 0;
    }}

    .metric-card,
    .panel {{
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 8px;
      box-shadow: 0 12px 34px rgba(24, 33, 47, 0.08);
    }}

    .metric-card {{
      min-height: 142px;
      padding: 18px;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      overflow: hidden;
    }}

    .metric-card p {{
      margin: 0;
      color: var(--muted);
      font-weight: 700;
      font-size: 0.82rem;
      text-transform: uppercase;
      letter-spacing: 0;
    }}

    .metric-card strong {{
      display: block;
      margin-top: 16px;
      font-size: clamp(1.65rem, 2.5vw, 2.65rem);
      line-height: 1.05;
    }}

    .metric-card span {{
      color: var(--muted);
      font-size: 0.92rem;
    }}

    .layout {{
      display: grid;
      grid-template-columns: minmax(0, 1.65fr) minmax(340px, 0.75fr);
      gap: 16px;
      align-items: start;
    }}

    .section-grid {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 16px;
      margin-top: 16px;
      align-items: start;
    }}

    .panel {{
      padding: 18px;
      overflow: hidden;
    }}

    .chart-panel {{ min-height: 390px; }}
    .viz-panel {{ min-height: 0; }}
    .table-panel {{ min-height: 0; }}

    .panel-wide {{ grid-column: 1 / -1; }}

    .sidebar-stack {{
      display: grid;
      gap: 16px;
      align-content: start;
    }}

    .panel-header {{
      display: flex;
      align-items: start;
      justify-content: space-between;
      gap: 16px;
      margin-bottom: 16px;
    }}

    h2 {{
      margin: 0;
      font-size: 1rem;
      line-height: 1.25;
      letter-spacing: 0;
    }}

    .panel-header p {{
      margin: 6px 0 0;
      color: var(--muted);
      font-size: 0.88rem;
      line-height: 1.45;
    }}

    .chart {{
      width: 100%;
      height: 318px;
      min-height: 318px;
    }}

    .chart svg {{
      display: block;
      width: 100%;
      height: 100%;
    }}

    .bars {{
      display: grid;
      gap: 11px;
    }}

    .bar-row {{
      display: grid;
      grid-template-columns: minmax(110px, 0.8fr) minmax(120px, 1.4fr) 74px;
      gap: 10px;
      align-items: center;
      font-size: 0.88rem;
    }}

    .bar-label {{
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      color: var(--ink);
      font-weight: 650;
    }}

    .bar-track {{
      height: 10px;
      background: #edf1f6;
      border-radius: 999px;
      overflow: hidden;
    }}

    .bar-fill {{
      height: 100%;
      min-width: 2px;
      border-radius: 999px;
      background: linear-gradient(90deg, var(--blue), var(--green));
    }}

    .bar-value {{
      color: var(--muted);
      text-align: right;
      font-variant-numeric: tabular-nums;
    }}

    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 0.88rem;
    }}

    th, td {{
      padding: 10px 8px;
      border-bottom: 1px solid #eef2f6;
      text-align: left;
      vertical-align: top;
    }}

    th {{
      color: var(--muted);
      font-size: 0.75rem;
      text-transform: uppercase;
      letter-spacing: 0;
    }}

    td:last-child,
    th:last-child {{
      text-align: right;
      font-variant-numeric: tabular-nums;
    }}

    .funnel {{
      display: grid;
      gap: 10px;
    }}

    .funnel-step {{
      display: grid;
      grid-template-columns: minmax(120px, 0.8fr) minmax(130px, 1.4fr) 84px;
      align-items: center;
      gap: 12px;
    }}

    .funnel-step strong {{
      font-size: 0.9rem;
    }}

    .funnel-bar {{
      height: 30px;
      background: #edf1f6;
      border-radius: 6px;
      overflow: hidden;
    }}

    .funnel-bar span {{
      display: block;
      height: 100%;
      min-width: 2px;
      background: linear-gradient(90deg, var(--teal), var(--amber));
    }}

    .insight-list {{
      margin: 0;
      padding: 0;
      list-style: none;
      display: grid;
      gap: 12px;
    }}

    .insight-list li {{
      padding-left: 14px;
      border-left: 4px solid var(--green);
      color: var(--muted);
      line-height: 1.45;
    }}

    .insight-tag {{
      display: inline-flex;
      margin-bottom: 7px;
      color: var(--teal);
      font-size: 0.72rem;
      font-weight: 800;
      text-transform: uppercase;
      letter-spacing: 0;
    }}

    .insight-list strong {{
      display: block;
      color: var(--ink);
      font-size: 0.94rem;
      line-height: 1.3;
    }}

    .insight-list p {{
      margin: 7px 0;
      color: var(--muted);
    }}

    .insight-list small {{
      display: block;
      color: var(--ink);
      font-size: 0.82rem;
      line-height: 1.45;
    }}

    footer {{
      margin-top: 24px;
      padding-top: 16px;
      border-top: 1px solid var(--line);
      color: var(--muted);
      display: flex;
      justify-content: space-between;
      gap: 16px;
      flex-wrap: wrap;
      font-size: 0.9rem;
    }}

    @media (max-width: 1100px) {{
      .metric-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
      .layout {{ grid-template-columns: 1fr; }}
    }}

    @media (max-width: 760px) {{
      .dashboard {{ width: min(100vw - 20px, 700px); padding-top: 12px; }}
      .hero {{ grid-template-columns: 1fr; min-height: auto; }}
      .report-meta {{ justify-self: stretch; width: 100%; }}
      .metric-grid,
      .section-grid {{ grid-template-columns: 1fr; }}
      .panel-wide {{ grid-column: auto; }}
      .chart-panel,
      .viz-panel {{ min-height: 0; }}
      .chart {{ height: 300px; min-height: 300px; }}
      .bar-row,
      .funnel-step {{
        grid-template-columns: 1fr;
        gap: 6px;
      }}
      .bar-value,
      td:last-child,
      th:last-child {{ text-align: left; }}
    }}
  </style>
</head>
<body>
  <main class="dashboard">
    <section class="hero">
      <div>
        <p class="eyebrow">GA4 BigQuery KPI Report</p>
        <h1>Google Merchandise Store performance dashboard</h1>
        <p class="subtitle">A static, GitHub Pages-ready executive dashboard built from the local GA4 export. It summarizes revenue, acquisition quality, engagement, ecommerce conversion, and high-value content without requiring a Streamlit app.</p>
      </div>
      <aside class="report-meta" aria-label="Report metadata">
        <div><span>Period</span><strong>{html.escape(meta['date_range']['start'])} - {html.escape(meta['date_range']['end'])}</strong></div>
        <div><span>Generated</span><strong>{html.escape(meta['generated_at'])}</strong></div>
        <div><span>Rows analyzed</span><strong>{meta['raw_rows']:,}</strong></div>
        <div><span>Owner</span><strong>{html.escape(CREATED_BY)}</strong></div>
      </aside>
    </section>

    <section class="metric-grid" aria-label="KPI summary">
{cards}
    </section>

    <section class="layout">
      <div>
        <article class="panel panel-wide chart-panel">
          <div class="panel-header">
            <div>
              <h2>Daily performance trend</h2>
              <p>Sessions, purchases, and revenue by event date.</p>
            </div>
          </div>
          <div id="trendChart" class="chart" role="img" aria-label="Daily sessions and revenue line chart"></div>
        </article>

        <div class="section-grid">
          <article class="panel viz-panel">
            <div class="panel-header">
              <div>
                <h2>Conversion funnel</h2>
                <p>Unique sessions reaching each ecommerce event.</p>
              </div>
            </div>
            <div id="funnel" class="funnel"></div>
          </article>

          <article class="panel viz-panel">
            <div class="panel-header">
              <div>
                <h2>Traffic channels</h2>
                <p>Session starts by source and medium.</p>
              </div>
            </div>
            <div id="channels" class="bars"></div>
          </article>
        </div>

        <div class="section-grid">
          <article class="panel viz-panel">
            <div class="panel-header">
              <div>
                <h2>Top countries</h2>
                <p>Session demand by visitor geography.</p>
              </div>
            </div>
            <div id="countries" class="bars"></div>
          </article>

          <article class="panel viz-panel">
            <div class="panel-header">
              <div>
                <h2>Device mix</h2>
                <p>Session starts by device category.</p>
              </div>
            </div>
            <div id="devices" class="bars"></div>
          </article>
        </div>
      </div>

      <aside class="sidebar-stack">
        <article class="panel insights-panel">
          <div class="panel-header">
            <div>
              <h2>Business insights</h2>
              <p>Implications and recommended actions for stakeholders.</p>
            </div>
          </div>
          <ul class="insight-list" id="insights"></ul>
        </article>

        <article class="panel viz-panel">
          <div class="panel-header">
            <div>
              <h2>Top events</h2>
              <p>Largest GA4 event categories.</p>
            </div>
          </div>
          <div id="events" class="bars"></div>
        </article>
      </aside>
    </section>

    <section class="section-grid">
      <article class="panel table-panel">
        <div class="panel-header">
          <div>
            <h2>Top pages</h2>
            <p>Most viewed page titles.</p>
          </div>
        </div>
        <div id="pages"></div>
      </article>

      <article class="panel table-panel">
        <div class="panel-header">
          <div>
            <h2>Daily ecommerce table</h2>
            <p>Recent rows from the reporting period.</p>
          </div>
        </div>
        <div id="dailyTable"></div>
      </article>
    </section>

    <footer>
      <span>{html.escape(CREATED_BY)}</span>
      <span>Static dashboard: GitHub Pages compatible, no Streamlit required.</span>
    </footer>
  </main>

  <script id="summary-data" type="application/json">{summary_json}</script>
  <script>
    const summary = JSON.parse(document.getElementById('summary-data').textContent);
    const fmt = new Intl.NumberFormat('en-US');
    const money = new Intl.NumberFormat('en-US', {{ style: 'currency', currency: 'USD', maximumFractionDigits: 0 }});
    const colors = {{ blue: '#2f6fed', green: '#0f9f6e', amber: '#d58a18', red: '#c94a4a', teal: '#168c96', ink: '#18212f', muted: '#5c6678', line: '#d8dee8' }};

    function escapeText(value) {{
      return String(value).replace(/[&<>"']/g, (char) => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[char]));
    }}

    function renderBars(id, items, formatter = fmt.format) {{
      const el = document.getElementById(id);
      const max = Math.max(...items.map((item) => item.value), 1);
      el.innerHTML = items.map((item) => `
        <div class="bar-row" title="${{escapeText(item.name)}}">
          <div class="bar-label">${{escapeText(item.name)}}</div>
          <div class="bar-track"><div class="bar-fill" style="width:${{Math.max((item.value / max) * 100, 1)}}%"></div></div>
          <div class="bar-value">${{formatter(item.value)}}</div>
        </div>
      `).join('');
    }}

    function renderFunnel() {{
      const el = document.getElementById('funnel');
      const max = Math.max(...summary.funnel.map((item) => item.sessions), 1);
      el.innerHTML = summary.funnel.map((item) => `
        <div class="funnel-step">
          <strong>${{escapeText(item.label)}}</strong>
          <div class="funnel-bar"><span style="width:${{Math.max((item.sessions / max) * 100, 1)}}%"></span></div>
          <div class="bar-value">${{fmt.format(item.sessions)}}<br>${{item.overall_rate.toFixed(1)}}%</div>
        </div>
      `).join('');
    }}

    function renderTrend() {{
      const data = summary.daily;
      const el = document.getElementById('trendChart');
      const width = 980;
      const height = 320;
      const pad = {{ top: 28, right: 70, bottom: 66, left: 64 }};
      const plotW = width - pad.left - pad.right;
      const plotH = height - pad.top - pad.bottom;
      const maxSessions = Math.max(...data.map((d) => d.sessions), 1);
      const maxRevenue = Math.max(...data.map((d) => d.revenue), 1);
      const x = (i) => pad.left + (data.length === 1 ? plotW / 2 : (i / (data.length - 1)) * plotW);
      const ySessions = (v) => pad.top + plotH - (v / maxSessions) * plotH;
      const yRevenue = (v) => pad.top + plotH - (v / maxRevenue) * plotH;
      const line = (accessor, yScale) => data.map((d, i) => `${{i === 0 ? 'M' : 'L'}} ${{x(i).toFixed(1)}} ${{yScale(accessor(d)).toFixed(1)}}`).join(' ');
      const area = `${{line((d) => d.sessions, ySessions)}} L ${{x(data.length - 1)}} ${{pad.top + plotH}} L ${{pad.left}} ${{pad.top + plotH}} Z`;
      const ticks = [0, 0.25, 0.5, 0.75, 1];
      const axisTickIndexes = [];
      data.forEach((day, i) => {{
        if (i === 0 || day.date.endsWith('01')) axisTickIndexes.push(i);
      }});
      if (!axisTickIndexes.includes(data.length - 1)) axisTickIndexes.push(data.length - 1);
      const axisTicks = [...new Set(axisTickIndexes)].sort((a, b) => a - b).map((idx) => {{
        const parts = data[idx].label.split(' ');
        return {{
          idx,
          month: parts[0],
          dayNumber: parts[1],
          anchor: idx === 0 ? 'start' : idx === data.length - 1 ? 'end' : 'middle',
          offset: idx === 0 ? 4 : idx === data.length - 1 ? -4 : 0
        }};
      }});

      el.innerHTML = `
        <svg viewBox="0 0 ${{width}} ${{height}}" width="100%" height="100%" preserveAspectRatio="none">
          ${{ticks.map((t) => `<line x1="${{pad.left}}" x2="${{width - pad.right}}" y1="${{pad.top + plotH - plotH * t}}" y2="${{pad.top + plotH - plotH * t}}" stroke="${{colors.line}}" stroke-width="1"/>`).join('')}}
          <line x1="${{pad.left}}" x2="${{width - pad.right}}" y1="${{pad.top + plotH}}" y2="${{pad.top + plotH}}" stroke="${{colors.ink}}" stroke-opacity="0.28" stroke-width="1.2"/>
          ${{axisTicks.map((tick) => `<line x1="${{x(tick.idx)}}" x2="${{x(tick.idx)}}" y1="${{pad.top}}" y2="${{pad.top + plotH}}" stroke="${{colors.line}}" stroke-width="1" stroke-dasharray="4 8"/>`).join('')}}
          <path d="${{area}}" fill="${{colors.blue}}" opacity="0.10"></path>
          <path d="${{line((d) => d.sessions, ySessions)}}" fill="none" stroke="${{colors.blue}}" stroke-width="4" stroke-linecap="round"></path>
          <path d="${{line((d) => d.revenue, yRevenue)}}" fill="none" stroke="${{colors.green}}" stroke-width="4" stroke-linecap="round"></path>
          ${{data.map((d, i) => `<circle cx="${{x(i)}}" cy="${{yRevenue(d.revenue)}}" r="3" fill="${{colors.green}}"><title>${{escapeText(d.label)}} revenue: ${{money.format(d.revenue)}}</title></circle>`).join('')}}
          ${{axisTicks.map((tick) => `
            <text x="${{x(tick.idx) + tick.offset}}" y="${{height - 36}}" text-anchor="${{tick.anchor}}" fill="${{colors.ink}}" font-size="13" font-weight="700">${{escapeText(tick.month)}}</text>
            <text x="${{x(tick.idx) + tick.offset}}" y="${{height - 18}}" text-anchor="${{tick.anchor}}" fill="${{colors.muted}}" font-size="12">${{escapeText(tick.dayNumber)}}</text>
          `).join('')}}
          <text x="${{pad.left}}" y="16" fill="${{colors.blue}}" font-size="13" font-weight="700">Sessions</text>
          <text x="${{width - pad.right}}" y="16" fill="${{colors.green}}" font-size="13" font-weight="700" text-anchor="end">Revenue</text>
        </svg>
      `;
    }}

    function renderTables() {{
      const pageRows = summary.top_pages.map((item, i) => `
        <tr><td>${{i + 1}}</td><td>${{escapeText(item.name)}}</td><td>${{fmt.format(item.value)}}</td></tr>
      `).join('');
      document.getElementById('pages').innerHTML = `
        <table><thead><tr><th>#</th><th>Page</th><th>Views</th></tr></thead><tbody>${{pageRows}}</tbody></table>
      `;

      const recent = [...summary.daily].slice(-12).reverse();
      const rows = recent.map((day) => `
        <tr>
          <td>${{escapeText(day.label)}}</td>
          <td>${{fmt.format(day.sessions)}}</td>
          <td>${{fmt.format(day.purchases)}}</td>
          <td>${{money.format(day.revenue)}}</td>
        </tr>
      `).join('');
      document.getElementById('dailyTable').innerHTML = `
        <table><thead><tr><th>Date</th><th>Sessions</th><th>Purchases</th><th>Revenue</th></tr></thead><tbody>${{rows}}</tbody></table>
      `;
    }}

    function renderInsights() {{
      const insights = summary.business_insights || [];
      document.getElementById('insights').innerHTML = insights.map((item) => `
        <li>
          <span class="insight-tag">${{escapeText(item.category)}}</span>
          <strong>${{escapeText(item.title)}}</strong>
          <p>${{escapeText(item.insight)}}</p>
          <small><strong>Action:</strong> ${{escapeText(item.recommended_action)}}</small>
        </li>
      `).join('');
    }}

    renderTrend();
    renderFunnel();
    renderBars('channels', summary.top_channels);
    renderBars('countries', summary.top_countries);
    renderBars('devices', summary.top_devices);
    renderBars('events', summary.top_events);
    renderTables();
    renderInsights();
  </script>
</body>
</html>
"""
    HTML_PATH.write_text(html_doc, encoding="utf-8")


def write_markdown(summary: dict[str, Any]) -> None:
    kpis = summary["kpis"]
    meta = summary["metadata"]
    funnel_rows = "\n".join(
        f"| {item['label']} | {item['sessions']:,} | {item['overall_rate']:.2f}% | {item['step_rate']:.2f}% |"
        for item in summary["funnel"]
    )
    channel_rows = "\n".join(
        f"| {item['name']} | {item['value']:,} |" for item in summary["top_channels"][:8]
    )
    country_rows = "\n".join(
        f"| {item['name']} | {item['value']:,} |" for item in summary["top_countries"][:8]
    )
    insight_rows = "\n".join(
        "| "
        f"{md_cell(item['category'])} | "
        f"{md_cell(item['title'])} | "
        f"{md_cell(item['insight'])} | "
        f"{md_cell(item['recommended_action'])} |"
        for item in summary["business_insights"]
    )

    report = f"""# Google Merchandise Store GA4 KPI Report

{CREATED_BY}

Reporting period: **{meta['date_range']['start']} - {meta['date_range']['end']}**  
Generated: **{meta['generated_at']}**  
Rows analyzed: **{meta['raw_rows']:,}**

## Executive KPI Summary

| KPI | Value |
| --- | ---: |
| Revenue | ${kpis['total_revenue']:,.2f} |
| Purchases | {kpis['total_purchases']:,} |
| Average order value | ${kpis['average_order_value']:,.2f} |
| Sessions | {kpis['total_sessions']:,} |
| Users | {kpis['total_users']:,} |
| Events | {kpis['total_events']:,} |
| Ecommerce conversion rate | {kpis['conversion_rate']:.2f}% |
| Engagement rate | {kpis['engagement_rate']:.2f}% |
| Events per session | {kpis['events_per_session']:.2f} |
| Average engagement time per session | {kpis['average_engagement_seconds']:.1f}s |

## Business Insights

| Area | Insight | Evidence | Recommended action |
| --- | --- | --- | --- |
{insight_rows}

## Conversion Funnel

| Stage | Sessions | Overall rate | Step rate |
| --- | ---: | ---: | ---: |
{funnel_rows}

## Top Traffic Channels

| Source / medium | Sessions |
| --- | ---: |
{channel_rows}

## Top Countries

| Country | Sessions |
| --- | ---: |
{country_rows}

## Dashboard

Open `docs/index.html` or enable GitHub Pages from the `docs/` folder to view the interactive dashboard.
"""
    REPORT_PATH.write_text(report, encoding="utf-8")


def main() -> None:
    DOCS_DIR.mkdir(exist_ok=True)
    REPORTS_DIR.mkdir(exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    summary = build_summary()
    SUMMARY_PATH.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    write_html(summary)
    write_markdown(summary)

    print(f"Wrote {SUMMARY_PATH.relative_to(ROOT)}")
    print(f"Wrote {HTML_PATH.relative_to(ROOT)}")
    print(f"Wrote {REPORT_PATH.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
