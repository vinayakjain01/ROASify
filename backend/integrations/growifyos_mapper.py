# ╔══════════════════════════════════════════════════════════════════════╗
# ║  growifyos_mapper.py — raw GrowifyOS JSON → data_cleaner DataFrames   ║
# ╚══════════════════════════════════════════════════════════════════════╝
#
# Produces DataFrames with the exact same columns clean_meta()/clean_shopify()
# in data_cleaner.py already produce, so analytics.py needs zero changes to
# consume Live Sync data.

from typing import Dict

import pandas as pd

META_COLUMNS = [
    "Product ID", "Product Title", "Month",
    "Amount spent (INR)", "Landing page views",
    "CTR (all)", "CPM (cost per 1,000 impressions)",
]

SHOPIFY_COLUMNS = [
    "Product ID", "Product Title", "Month",
    "Product variant title", "Net items sold", "Total sales",
]

GOOGLE_COLUMNS = [
    "Product ID", "Google Item ID", "Product Title", "Month", "Cost", "Conversions",
]


def _split_meta_title(meta_product_id) -> str:
    # Meta rows encode title as "<id>, <Title>" — same format the CSV export
    # uses, which data_cleaner.clean_meta() parses with the same convention.
    s = str(meta_product_id or "").strip()
    if ", " in s:
        title = s.split(", ", 1)[1].strip()
        return title or "Unknown Product"
    return s or "Unknown Product"


def _resolve_product_id(row) -> str | None:
    """productId is null when GrowifyOS couldn't match a Meta/Google item to
    any Shopify product — the raw Meta/Google ID is in unmatchedRef instead.
    That's real ad spend that earned zero Shopify revenue (or was spent on
    something Shopify has no record of), not a row to silently merge away —
    `.astype(str)` on a null would turn it into the literal string "None"
    and collapse every unmatched item across the whole account into one
    fake shared row. Prefix with "unmatched:" so it keeps its own identity
    and can never collide with a real numeric Shopify product ID."""
    pid = row.get("productId")
    if pd.notna(pid) and str(pid).strip():
        return str(pid)
    ref = row.get("unmatchedRef")
    if pd.notna(ref) and str(ref).strip():
        return f"unmatched:{ref}"
    return None


def map_meta_products(rows: list) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=META_COLUMNS)

    df = pd.DataFrame(rows)
    # Resolve Product ID (and filter unresolved rows) LAST, against the
    # finished `out` frame — not before building it. Building `out` first
    # with direct column access means a genuinely wrong-shaped response
    # (missing monthLabel/amountSpent entirely, not just a documented null
    # productId) still raises here, same as before, instead of being
    # silently swallowed as "just another unmatched row."
    out = pd.DataFrame({
        "Product ID": df.apply(_resolve_product_id, axis=1),
        "Product Title": df["metaProductId"].apply(_split_meta_title),
        # monthLabel is a "YYYY-MM-DD - YYYY-MM-DD" range string — the exact
        # format analytics.parse_month_start()/make_month_label() already parse.
        "Month": df["monthLabel"],
        "Amount spent (INR)": pd.to_numeric(df["amountSpent"], errors="coerce").fillna(0),
        "Landing page views": pd.to_numeric(df["landingPageViews"], errors="coerce").fillna(0),
        "CTR (all)": pd.to_numeric(df["ctr"], errors="coerce").fillna(0),
        "CPM (cost per 1,000 impressions)": pd.to_numeric(df["cpm"], errors="coerce").fillna(0),
    })
    out = out[out["Product ID"].notna()]
    return out[META_COLUMNS].reset_index(drop=True)


def map_shopify_variants(rows: list) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=SHOPIFY_COLUMNS)

    df = pd.DataFrame(rows)

    # Rows come back per-variant now (no groupBy=product). Custom order lines
    # (alterations, gift wrap, etc.) are non-product charges — customLine is
    # true and productId/variantTitle are null on these. Drop them the same
    # way data_cleaner.clean_shopify() drops a blank Product ID, rather than
    # letting them through as unjoinable "nan" product rows.
    if "customLine" in df.columns:
        is_custom_line = df["customLine"].fillna(False).astype(bool)
    else:
        is_custom_line = pd.Series(False, index=df.index)
    has_product_id = df["productId"].notna() & (df["productId"].astype(str).str.strip() != "")
    df = df[has_product_id & ~is_custom_line]
    if df.empty:
        return pd.DataFrame(columns=SHOPIFY_COLUMNS)

    # variantTitle can legitimately be blank (single-variant products, which
    # Shopify doesn't name) — that's a valid empty value, not an error.
    # Product Variant ID / SKU are intentionally not carried into this
    # DataFrame: Meta's productId only ever matches Shopify's product-level
    # productId (verified against real data — Meta has no per-variant spend
    # for this account), so there's no join or display use for them here.
    variant_title = df["variantTitle"] if "variantTitle" in df.columns else pd.Series([""] * len(df), index=df.index)

    out = pd.DataFrame({
        "Product ID": df["productId"].astype(str),
        "Product Title": df["productTitle"].fillna("Unknown Product"),
        "Month": df["monthLabel"],
        "Product variant title": variant_title.fillna(""),
        # Sales/items are already net of returns (netSales/netItemsSold),
        # matching the "Total sales"/"Net items sold" contract exactly.
        # analytics.py sums these by Product ID before merging with Meta, so
        # multiple variant rows per product collapse to the same
        # product-level totals it already produced under groupBy=product.
        "Net items sold": pd.to_numeric(df["netItemsSold"], errors="coerce").fillna(0),
        "Total sales": pd.to_numeric(df["netSales"], errors="coerce").fillna(0),
    })
    return out[SHOPIFY_COLUMNS].reset_index(drop=True)


def map_google_products(rows: list) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=GOOGLE_COLUMNS)

    df = pd.DataFrame(rows)
    # Same ordering reasoning as map_meta_products(): resolve/filter Product
    # ID against the finished `out` frame, not before building it, so a
    # wrong-shaped response (missing monthLabel entirely) still raises here
    # instead of being silently treated as "just another unmatched row."
    out = pd.DataFrame({
        "Product ID": df.apply(_resolve_product_id, axis=1),
        # run_overall_view() requires this column on the Google df whenever one
        # is passed in (it's aggregated with .agg({..., "Google Item ID": "first"})) —
        # always carry it, unlike the CSV path's regex-parsed version, the API
        # already resolves productId itself so there's no extraction to get wrong.
        "Google Item ID": df["googleItemId"].astype(str) if "googleItemId" in df.columns else "",
        "Product Title": df["productTitle"].fillna("Unknown Product") if "productTitle" in df.columns else "Unknown Product",
        "Month": df["monthLabel"],
        "Cost": pd.to_numeric(df["amountSpent"], errors="coerce").fillna(0),
        "Conversions": pd.to_numeric(df["conversions"], errors="coerce").fillna(0) if "conversions" in df.columns else 0,
    })
    out = out[out["Product ID"].notna()]
    return out[GOOGLE_COLUMNS].reset_index(drop=True)


def _summarize_ads_totals(payload: dict) -> dict:
    """Shared by summarize_google_totals()/summarize_meta_totals() — both
    /google-totals and /meta-totals return the same one-row-per-month shape,
    just backed by a different ad platform."""
    rows = payload.get("rows") or []

    total_spend = 0.0
    total_conversion_value = 0.0
    product_level_spend = 0.0
    by_campaign_type: Dict[str, float] = {}

    for r in rows:
        total_spend            += float(r.get("amountSpent") or 0)
        total_conversion_value += float(r.get("conversionValue") or 0)
        product_level_spend    += float(r.get("productLevelSpend") or 0)
        for campaign_type, amount in (r.get("byCampaignType") or {}).items():
            by_campaign_type[campaign_type] = by_campaign_type.get(campaign_type, 0) + float(amount or 0)

    # Weighted by actual spend across the range, not an average of the
    # per-month percentages (a month with tiny spend shouldn't count as much
    # as one with huge spend).
    product_level_share_pct = (product_level_spend / total_spend * 100) if total_spend else 0.0

    return {
        "totalSpend": round(total_spend, 2),
        "totalConversionValue": round(total_conversion_value, 2),
        "productLevelSpend": round(product_level_spend, 2),
        "productLevelSharePct": round(product_level_share_pct, 2),
        "byCampaignType": {k: round(v, 2) for k, v in by_campaign_type.items()},
    }


def summarize_google_totals(payload: dict) -> dict:
    """Collapses /google-totals' one-row-per-month response into a single
    account-level summary for the requested range. Not fed into analytics.py —
    this is a separate, account-wide figure (total Google spend including
    non-product campaigns), not a per-product row, so it never merges with
    Meta/Shopify data the way map_google_products() does."""
    return _summarize_ads_totals(payload)


def summarize_meta_totals(payload: dict) -> dict:
    """Same as summarize_google_totals(), for /meta-totals — a separate,
    account-wide figure (total Meta spend including non-catalog campaigns),
    never merged with the per-product data from map_meta_products()."""
    return _summarize_ads_totals(payload)
