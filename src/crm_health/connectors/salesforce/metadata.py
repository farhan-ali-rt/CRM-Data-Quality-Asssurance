from __future__ import annotations

from crm_health.connectors.salesforce.client import SalesforceClient
from crm_health.domain import FieldMeta, ObjectMeta


def describe_object(client: SalesforceClient, object_api_name: str) -> ObjectMeta:
    path = f"/services/data/v{client.api_version}/sobjects/{object_api_name}/describe"
    data = client.get(path)
    fields: list[FieldMeta] = []
    for f in data.get("fields") or []:
        picklist = [
            str(p.get("value"))
            for p in (f.get("picklistValues") or [])
            if p.get("active", True) and p.get("value") is not None
        ]
        fields.append(
            FieldMeta(
                api_name=f["name"],
                label=f.get("label") or f["name"],
                data_type=f.get("type") or "string",
                length=f.get("length"),
                nillable=bool(f.get("nillable", True)),
                unique=bool(f.get("unique", False)),
                external_id=bool(f.get("externalId", False)),
                custom=bool(f.get("custom", False)),
                description=(f.get("description") or "").strip() or None,
                inline_help_text=(f.get("inlineHelpText") or "").strip() or None,
                reference_to=list(f.get("referenceTo") or []),
                picklist_values=picklist,
                filterable=bool(f.get("filterable", True)),
                sortable=bool(f.get("sortable", True)),
            )
        )
    return ObjectMeta(
        api_name=data.get("name") or object_api_name,
        label=data.get("label") or object_api_name,
        fields=fields,
    )


def list_queryable_objects(client: SalesforceClient) -> list[str]:
    path = f"/services/data/v{client.api_version}/sobjects"
    data = client.get(path)
    names: list[str] = []
    for obj in data.get("sobjects") or []:
        if obj.get("queryable"):
            names.append(obj["name"])
    return sorted(names)
