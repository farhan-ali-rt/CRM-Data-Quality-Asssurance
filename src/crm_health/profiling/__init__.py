from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from crm_health.domain import FieldProfile, ObjectMeta, ObjectProfile

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^[\d\s\-\+\(\)\.]{7,}$")
URL_RE = re.compile(r"^(https?://|www\.)", re.IGNORECASE)

# Common country synonyms → canonical (consistency checks)
COUNTRY_CANONICAL = {
    "usa": "US",
    "u.s.": "US",
    "u.s.a.": "US",
    "united states": "US",
    "united states of america": "US",
    "us": "US",
    "uk": "GB",
    "u.k.": "GB",
    "united kingdom": "GB",
    "great britain": "GB",
}


def _is_blank(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str) and value.strip() == "":
        return True
    return False


def _parse_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value).strip()
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        # Salesforce often returns +0000 instead of +00:00
        if len(text) >= 5 and (text[-5] in "+-") and text[-3] != ":":
            text = text[:-2] + ":" + text[-2:]
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def profile_object(
    meta: ObjectMeta,
    rows: list[dict[str, Any]],
    strategy: str,
    *,
    stale_days: int = 365,
    duplicate_key_fields: list[str] | None = None,
    lookup_fields: list[str] | None = None,
    parent_id_sets: dict[str, set[str]] | None = None,
) -> ObjectProfile:
    """Build aggregate profile from an in-memory sample. Does not retain rows."""
    sample_size = len(rows)
    field_profiles: dict[str, FieldProfile] = {
        f.api_name: FieldProfile(api_name=f.api_name) for f in meta.fields if f.api_name in (rows[0] if rows else {})
    }
    # Ensure we profile any columns present in rows even if describe missed them
    if rows:
        for key in rows[0]:
            field_profiles.setdefault(key, FieldProfile(api_name=key))

    field_map = meta.field_map()
    value_sets: dict[str, set[str]] = {name: set() for name in field_profiles}
    top_counters: dict[str, Counter[str]] = {name: Counter() for name in field_profiles}

    stale_count = 0
    now = datetime.now(timezone.utc)
    dup_keys = duplicate_key_fields or []
    dup_counter: Counter[str] = Counter()

    for row in rows:
        # Timeliness
        lmd = _parse_dt(row.get("LastModifiedDate"))
        if lmd is not None:
            age_days = (now - lmd).days
            if age_days > stale_days:
                stale_count += 1

        # Duplicate key
        if dup_keys:
            parts = []
            skip = False
            for k in dup_keys:
                v = row.get(k)
                if _is_blank(v):
                    skip = True
                    break
                parts.append(str(v).strip().lower())
            if not skip:
                dup_counter["|".join(parts)] += 1

        for name, fp in field_profiles.items():
            value = row.get(name)
            if value is None:
                fp.null_count += 1
                continue
            if isinstance(value, str) and value.strip() == "":
                fp.blank_count += 1
                continue
            fp.present_count += 1
            text = str(value).strip()
            value_sets[name].add(text.lower())
            top_counters[name][text] += 1

            fmeta = field_map.get(name)
            dtype = (fmeta.data_type if fmeta else "").lower()
            if dtype == "email" or name.lower() == "email":
                if not EMAIL_RE.match(text):
                    fp.invalid_format_count += 1
            elif dtype == "phone" or name.lower() in {"phone", "mobilephone", "fax"}:
                if not PHONE_RE.match(text):
                    fp.invalid_format_count += 1
            elif dtype == "url" or name.lower() in {"website", "url"}:
                if not URL_RE.match(text):
                    fp.invalid_format_count += 1

            if fmeta and fmeta.picklist_values:
                allowed = set(fmeta.picklist_values)
                if text not in allowed:
                    fp.invalid_picklist_count += 1

    for name, fp in field_profiles.items():
        fp.distinct_count = len(value_sets[name])
        fp.top_values = dict(top_counters[name].most_common(10))

    duplicate_groups = {k: c for k, c in dup_counter.items() if c > 1}

    orphan_counts: dict[str, int] = {}
    parent_id_sets = parent_id_sets or {}
    for lookup in lookup_fields or []:
        parents = parent_id_sets.get(lookup)
        if parents is None:
            continue
        orphans = 0
        for row in rows:
            ref = row.get(lookup)
            if _is_blank(ref):
                continue
            if str(ref) not in parents:
                orphans += 1
        orphan_counts[lookup] = orphans

    # Consistency: country vocabulary variance (if BillingCountry / Country present)
    country_variants: dict[str, set[str]] = {}
    for country_field in ("BillingCountry", "ShippingCountry", "MailingCountry", "Country"):
        if country_field not in field_profiles:
            continue
        variants: set[str] = set()
        for row in rows:
            raw = row.get(country_field)
            if _is_blank(raw):
                continue
            raw_s = str(raw).strip()
            canon = COUNTRY_CANONICAL.get(raw_s.lower(), raw_s.upper())
            variants.add(f"{raw_s}->{canon}")
        if variants:
            country_variants[country_field] = variants

    profile = ObjectProfile(
        object_api_name=meta.api_name,
        sample_size=sample_size,
        strategy=strategy,
        fields=field_profiles,
        duplicate_groups={k: v for k, v in list(duplicate_groups.items())[:100]},
        stale_count=stale_count,
        orphan_lookup_counts=orphan_counts,
        extras={
            "stale_days_threshold": stale_days,
            "country_variants": {k: sorted(v) for k, v in country_variants.items()},
            "duplicate_group_count": len(duplicate_groups),
        },
    )
    return profile


def discard_rows(rows: list[dict[str, Any]]) -> None:
    """Explicitly clear the ephemeral sample from memory."""
    rows.clear()
