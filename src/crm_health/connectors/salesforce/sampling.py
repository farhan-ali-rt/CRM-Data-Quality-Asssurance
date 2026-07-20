from __future__ import annotations

import logging
from typing import Any

from crm_health.connectors.salesforce.bulk import bulk_query_sample
from crm_health.connectors.salesforce.client import SalesforceClient
from crm_health.domain import ObjectMeta, SamplingConfig

logger = logging.getLogger(__name__)


def _selectable_fields(meta: ObjectMeta, preferred: list[str] | None = None) -> list[str]:
    available = {f.api_name for f in meta.fields}
    fields = ["Id"]
    if preferred:
        for name in preferred:
            if name in available and name not in fields:
                fields.append(name)
    else:
        for f in meta.fields:
            if f.api_name == "Id":
                continue
            if f.data_type in {"base64", "address", "location", "complexvalue"}:
                continue
            fields.append(f.api_name)
            if len(fields) >= 40:
                break
    return fields


def count_records(client: SalesforceClient, object_api_name: str) -> int:
    soql = f"SELECT COUNT() FROM {object_api_name}"
    path = f"/services/data/v{client.api_version}/query"
    payload = client.get(path, params={"q": soql})
    return int(payload.get("totalSize") or 0)


def sample_records(
    client: SalesforceClient,
    meta: ObjectMeta,
    sampling: SamplingConfig,
    preferred_fields: list[str] | None = None,
) -> tuple[list[dict[str, Any]], str]:
    """
    Load a temporary sample into memory.
    Caller MUST discard the returned rows after profiling (do not persist).
    """
    total = count_records(client, meta.api_name)
    meta.record_count_hint = total
    fields = _selectable_fields(meta, preferred_fields)
    field_list = ", ".join(fields)

    if total <= sampling.small_object_threshold:
        limit = min(total, sampling.max_records) if total else sampling.max_records
        soql = f"SELECT {field_list} FROM {meta.api_name} LIMIT {limit}"
        logger.info(
            "Sampling %s: strategy=full_scan total=%s limit=%s",
            meta.api_name,
            total,
            limit,
        )
        rows = client.query(soql)
        return rows, "full_scan"

    if total >= sampling.pk_chunking_threshold:
        try:
            rows = bulk_query_sample(client, meta, fields, sampling, total)
            limit = min(len(rows), sampling.max_records)
            logger.info(
                "Sampling %s: strategy=bulk_pk_chunk total=%s returned=%s",
                meta.api_name,
                total,
                limit,
            )
            return rows[:limit], "bulk_pk_chunk"
        except Exception as exc:  # noqa: BLE001 — fall back to REST sample
            logger.warning(
                "Bulk PK-chunk sample failed for %s (%s); falling back to REST",
                meta.api_name,
                exc,
            )

    limit = min(sampling.max_records, total)
    soql = f"SELECT {field_list} FROM {meta.api_name} ORDER BY Id LIMIT {limit}"
    logger.info(
        "Sampling %s: strategy=random total=%s limit=%s",
        meta.api_name,
        total,
        limit,
    )
    rows = client.query(soql)
    return rows, "random"
