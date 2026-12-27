from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Shipment, TimelineEvent, hash_api_key, slugify_brand
from app.tms import adapter
from app.tms.client import TMSClient


def _upsert_extracted_shipment(
    db: Session,
    extracted: dict[str, Any],
    api_key: str,
    *,
    source_event: str = "NDR_INGESTED",
) -> Shipment:
    awb = extracted["awb"]
    api_key_hash = hash_api_key(api_key)
    brand_name = extracted["brand_name"]
    brand_id = slugify_brand(brand_name)

    existing = db.get(Shipment, (api_key_hash, awb))
    if existing is None:
        shipment = Shipment(
            tms_api_key_hash=api_key_hash,
            awb=awb,
            ndr_id=extracted.get("ndr_id"),
            brand_id=brand_id,
            brand_name=brand_name,
            reason_code=extracted["reason_code"],
            courier_remark=extracted.get("courier_remark"),
            attempt_no=extracted["attempt_no"],
            cod_amount=extracted["cod_amount"],
            payment_mode=extracted["payment_mode"],
            city=extracted.get("city"),
            original_pincode=extracted.get("original_pincode"),
            preferred_language=extracted.get("preferred_language"),
            pii_vault=dict(extracted.get("pii_vault") or {}),
            tms_snapshot=dict(extracted.get("tms_snapshot") or {}),
            status=extracted["status"],
            opted_out=bool(extracted.get("opted_out", False)),
        )
        db.add(shipment)
        db.flush()
        db.add(
            TimelineEvent(
                tms_api_key_hash=api_key_hash,
                awb=awb,
                conversation_id=None,
                event_type=source_event,
                actor="system",
                metadata_masked={
                    "ndr_id": extracted.get("ndr_id"),
                    "reason_code": extracted["reason_code"],
                    "attempt_no": extracted["attempt_no"],
                    "brand": brand_name,
                    "city": extracted.get("city"),
                    "pincode": extracted.get("original_pincode"),
                },
            )
        )
        db.commit()
        return shipment

    ndr_changed = (
        (extracted.get("ndr_id") is not None and existing.ndr_id != extracted.get("ndr_id"))
        or existing.reason_code != extracted["reason_code"]
        or existing.attempt_no != extracted["attempt_no"]
    )

    if extracted.get("ndr_id") is not None:
        existing.ndr_id = extracted.get("ndr_id")
    existing.brand_id = brand_id
    existing.brand_name = brand_name
    existing.reason_code = extracted["reason_code"]
    existing.courier_remark = extracted.get("courier_remark")
    existing.attempt_no = extracted["attempt_no"]
    existing.cod_amount = extracted["cod_amount"]
    if extracted.get("payment_mode"):
        existing.payment_mode = extracted["payment_mode"]
    if extracted.get("city"):
        existing.city = extracted.get("city")
    if extracted.get("original_pincode"):
        existing.original_pincode = extracted.get("original_pincode")
    if extracted.get("preferred_language") is not None:
        existing.preferred_language = extracted.get("preferred_language")

    new_vault = dict(extracted.get("pii_vault") or {})
    merged_vault = dict(existing.pii_vault or {})
    for key, val in new_vault.items():
        if val:
            merged_vault[key] = val
        elif key not in merged_vault:
            merged_vault[key] = val
    existing.pii_vault = merged_vault

    # Do not overwrite resolved/RTO snapshot backwards when re-polling an open NDR record
    if existing.status not in {"REATTEMPT_SCHEDULED", "RTO_CONFIRMED"} or ndr_changed:
        existing.tms_snapshot = dict(extracted.get("tms_snapshot") or {})
        if extracted["status"] != "NDR" or ndr_changed:
            existing.status = extracted["status"]
    if extracted.get("opted_out"):
        existing.opted_out = True

    if ndr_changed:
        db.add(
            TimelineEvent(
                tms_api_key_hash=api_key_hash,
                awb=awb,
                conversation_id=None,
                event_type=source_event,
                actor="system",
                metadata_masked={
                    "ndr_id": extracted.get("ndr_id"),
                    "reason_code": extracted["reason_code"],
                    "attempt_no": extracted["attempt_no"],
                    "brand": brand_name,
                    "city": existing.city,
                    "pincode": existing.original_pincode,
                },
            )
        )

    db.commit()
    return existing


def upsert_shipment_from_ndr(
    db: Session,
    ndr_item: dict[str, Any],
    api_key: str,
    *,
    source_event: str = "NDR_INGESTED",
) -> Shipment:
    extracted = adapter.extract_shipment_from_ndr(ndr_item)
    return _upsert_extracted_shipment(db, extracted, api_key, source_event=source_event)


async def fetch_open_ndrs(
    db: Session,
    tms_client: TMSClient,
    api_key: str,
    *,
    max_pages: int | None = None,
) -> dict[str, int]:
    page = 1
    pages_fetched = 0
    events_seen = 0
    shipments_upserted = 0
    seen_ndr_keys: set[str] = set()

    while True:
        if max_pages is not None and pages_fetched >= max_pages:
            break

        resp = await tms_client.get_ndr_page(
            api_key,
            status="open",
            page=page,
            per_page=50,
        )
        pages_fetched += 1
        items = resp.get("data") or []

        for item in items:
            events_seen += 1
            ndr_id = item.get("ndr_id")
            awb = item.get("awb")
            dedup_key = f"ndr:{ndr_id}" if ndr_id else f"awb:{awb}"
            if dedup_key in seen_ndr_keys:
                continue
            seen_ndr_keys.add(dedup_key)
            upsert_shipment_from_ndr(db, item, api_key, source_event="NDR_INGESTED")
            shipments_upserted += 1

        next_page = resp.get("next_page")
        if next_page is None or int(next_page) <= page or not items:
            break
        page = int(next_page)

    return {
        "pages_fetched": pages_fetched,
        "events_seen": events_seen,
        "shipments_upserted": shipments_upserted,
    }


def _ndr_sort_key(item: dict[str, Any]) -> tuple[str, int]:
    return (
        str(item.get("attempted_at") or ""),
        int(item.get("attempt_no") or 0),
    )


async def lookup_shipment_for_eval(
    db: Session,
    tms_client: TMSClient,
    api_key: str,
    awb: str,
) -> Shipment:
    """Strictly 1 GET (GET /v1/ndr?awb=) in the normal path; falls back to GET /v1/shipments/{awb} only if empty."""
    resp = await tms_client.get_ndr_page(api_key, status=None, awb=awb)
    items = resp.get("data") or []

    if items:
        open_items = [item for item in items if item.get("status") == "open"]
        candidates = open_items if open_items else items
        chosen = max(candidates, key=_ndr_sort_key)
        return upsert_shipment_from_ndr(db, chosen, api_key, source_event="NDR_INGESTED")

    shipment_json = await tms_client.get_shipment(api_key, awb)
    extracted = adapter.extract_shipment_fallback(shipment_json)
    return _upsert_extracted_shipment(db, extracted, api_key, source_event="NDR_INGESTED")
