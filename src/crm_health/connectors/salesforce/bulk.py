from __future__ import annotations

import csv
import io
import logging
import time
from typing import Any

from crm_health.connectors.salesforce.client import SalesforceClient
from crm_health.domain import ObjectMeta, SamplingConfig

logger = logging.getLogger(__name__)

_BULK_TERMINAL = frozenset({"JobComplete", "Failed", "Aborted"})


def _poll_bulk_job(client: SalesforceClient, job_id: str, timeout_seconds: float = 600.0) -> dict[str, Any]:
    path = f"/services/data/v{client.api_version}/jobs/query/{job_id}"
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        job = client.get(path)
        state = str(job.get("state") or "")
        if state in _BULK_TERMINAL:
            return job
        time.sleep(2.0)
    raise TimeoutError(f"Bulk query job {job_id} did not complete within {timeout_seconds}s")


def _download_bulk_results(client: SalesforceClient, job_id: str, max_records: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    locator: str | None = None
    headers: list[str] | None = None

    while len(rows) < max_records:
        path = f"/services/data/v{client.api_version}/jobs/query/{job_id}/results"
        params: dict[str, Any] = {"maxRecords": min(max_records - len(rows), 50000)}
        if locator:
            params["locator"] = locator

        # Bulk results are CSV; request as text via lower-level HTTP
        delay = 1.0
        csv_text = ""
        for attempt in range(1, client.max_retries + 1):
            resp = client._http.get(  # noqa: SLF001 — bulk CSV download
                client._url(path),  # noqa: SLF001
                headers={
                    **client._headers(),  # noqa: SLF001
                    "Accept": "text/csv",
                },
                params=params,
            )
            if resp.status_code >= 400:
                if attempt < client.max_retries:
                    time.sleep(delay)
                    delay = min(delay * 2, 30)
                    continue
                resp.raise_for_status()
            csv_text = resp.text
            locator = resp.headers.get("Sforce-Locator")
            if locator == "null":
                locator = None
            break

        reader = csv.reader(io.StringIO(csv_text))
        for i, record in enumerate(reader):
            if i == 0:
                headers = record
                continue
            if not headers:
                continue
            row = {headers[j]: record[j] if j < len(record) else None for j in range(len(headers))}
            rows.append(row)
            if len(rows) >= max_records:
                break

        if not locator:
            break
    return rows


def bulk_query_sample(
    client: SalesforceClient,
    meta: ObjectMeta,
    fields: list[str],
    sampling: SamplingConfig,
    total_records: int,
) -> list[dict[str, Any]]:
    """
    Bulk API 2.0 query with PK-Chunking for large objects.
    Returns up to sampling.max_records rows; caller must discard after profiling.
    """
    field_list = ", ".join(fields)
    soql = f"SELECT {field_list} FROM {meta.api_name}"
    chunk_size = sampling.pk_chunk_size

    logger.info(
        "Bulk PK-chunked sample for %s: total=%s chunk_size=%s max_records=%s",
        meta.api_name,
        total_records,
        chunk_size,
        sampling.max_records,
    )

    job_path = f"/services/data/v{client.api_version}/jobs/query"
    job = client.post(
        job_path,
        json={
            "operation": "query",
            "query": soql,
            "columnDelimiter": "COMMA",
            "lineEnding": "LF",
        },
        headers={"Sforce-Enable-PKChunking": str(chunk_size)},
    )
    job_id = job.get("id")
    if not job_id:
        raise RuntimeError(f"Bulk query job creation failed: {job}")

    final_job = _poll_bulk_job(client, str(job_id))
    if final_job.get("state") != "JobComplete":
        raise RuntimeError(f"Bulk query job {job_id} ended in state {final_job.get('state')}")

    return _download_bulk_results(client, str(job_id), sampling.max_records)
