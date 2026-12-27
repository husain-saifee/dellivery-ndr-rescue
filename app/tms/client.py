from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import random
import time
import weakref
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import PincodeCache, Shipment, TMSAction, TimelineEvent, hash_api_key
from app.tms import adapter
from app.tms.rate_limiter import PerKeyRateLimiter

logger = logging.getLogger(__name__)


class TMSError(Exception):
    """Base error for TMS client operations."""


class TMSNotFoundError(TMSError):
    """Raised when a TMS resource returns HTTP 404."""


class TMSTerminalError(TMSError):
    """Raised on non-retryable 4xx errors or exhausted write retries."""


class TMSOptedOutError(TMSTerminalError):
    """Raised when TMS rejects a write with 409 OPTED_OUT."""


class TMSAmbiguousError(TMSError):
    """Raised when write outcome is ambiguous AND reconcile GET stays unreachable (no blind POST retry)."""


class TMSRateLimitError(TMSError):
    """Raised when 429 rate-limit retries are exhausted."""


@dataclass
class TMSWriteResult:
    ok: bool
    status: str
    idempotency_key: str
    shipment: dict[str, Any]
    payment_link: str | None = None
    attempts: int = 1
    http_status: int | None = None
    latency_ms: int | None = None
    reconciled_from_get: bool = False


def canonical_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_idempotency_key(
    awb: str,
    action_type: str,
    payload: dict[str, Any],
    *,
    tms_api_key_hash: str = "default",
    seq: int = 1,
) -> str:
    raw = f"{tms_api_key_hash}:{awb}:{action_type}:{canonical_json(payload)}"
    if seq > 1:
        raw = f"{raw}:seq={seq}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:40]


def _parse_retry_after(response: httpx.Response, default: float = 2.0) -> float:
    raw = response.headers.get("Retry-After")
    if not raw:
        return default
    try:
        return max(0.0, float(raw.strip()))
    except ValueError:
        return default


def _safe_json(response: httpx.Response) -> dict[str, Any]:
    try:
        data = response.json()
        return dict(data) if isinstance(data, dict) else {}
    except Exception:
        return {}


def _safe_write_metadata(
    action_type: str,
    idempotency_key: str,
    request_body: dict[str, Any],
    shipment_json: dict[str, Any],
    attempts: int,
    *,
    http_status: int | None = None,
    latency_ms: int | None = None,
    reconciled_from_get: bool = False,
) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "action_type": action_type,
        "idempotency_key": idempotency_key,
        "attempts": attempts,
    }
    if http_status is not None:
        meta["http_status"] = http_status
    if latency_ms is not None:
        meta["latency_ms"] = latency_ms
    if reconciled_from_get:
        meta["reconciled_from_get"] = True
    if action_type == "reattempt":
        meta["date"] = request_body.get("date")
        meta["slot"] = request_body.get("slot")
    elif action_type == "address":
        meta["pincode"] = request_body.get("pincode")
        meta["city"] = request_body.get("city")
        meta["address"] = "[NEW_ADDRESS_CAPTURED]"
    elif action_type == "payment_mode":
        meta["payment_mode"] = shipment_json.get("payment_mode", "PREPAID_PENDING")
    elif action_type == "rto":
        meta["status"] = shipment_json.get("status", "RTO_CONFIRMED")
    elif action_type == "opt_out":
        meta["opted_out"] = True
    return meta


_TRANSIENT_HTTPX_ERRORS = (
    httpx.TimeoutException,
    httpx.RemoteProtocolError,
    httpx.ReadError,
    httpx.ConnectError,
    httpx.NetworkError,
    httpx.TransportError,
)

_MAX_PINCODE_CACHE_SIZE = 10_000


class TMSClient:
    """Resilient async TMS client: 28 RPM adaptive limiter, composite tenant locks,
    permanent DB+LRU pincode cache, Zero-TX-across-I/O, delta reconciliation."""

    def __init__(
        self,
        base_url: str | None = None,
        http_client: httpx.AsyncClient | None = None,
        rate_limiter: PerKeyRateLimiter | None = None,
        max_rpm: int | None = None,
        backoff_base: float = 0.5,
        get_deadline_seconds: float | None = None,
        write_deadline_seconds: float | None = None,
    ) -> None:
        settings = get_settings()
        self.base_url = (base_url or settings.tms_base_url).rstrip("/")
        self._external_client = http_client
        self._owned_client: httpx.AsyncClient | None = None
        rpm = max_rpm if max_rpm is not None else settings.tms_rpm_limit
        self.rate_limiter = rate_limiter or PerKeyRateLimiter(
            max_requests=rpm,
            window_seconds=60.0,
        )
        self.backoff_base = float(backoff_base)
        self.get_deadline_seconds = float(
            get_deadline_seconds if get_deadline_seconds is not None else settings.tms_get_deadline_seconds
        )
        self.write_deadline_seconds = float(
            write_deadline_seconds if write_deadline_seconds is not None else settings.tms_write_deadline_seconds
        )
        self._awb_locks: weakref.WeakValueDictionary[tuple[str, str], asyncio.Lock] = (
            weakref.WeakValueDictionary()
        )
        self._pincode_cache: OrderedDict[str, dict[str, Any]] = OrderedDict()

    def _get_http_client(self) -> httpx.AsyncClient:
        if self._external_client is not None:
            return self._external_client
        if self._owned_client is None or self._owned_client.is_closed:
            self._owned_client = httpx.AsyncClient(base_url=self.base_url, timeout=15.0)
        return self._owned_client

    async def aclose(self) -> None:
        if self._owned_client is not None and not self._owned_client.is_closed:
            await self._owned_client.aclose()
            self._owned_client = None

    async def __aenter__(self) -> TMSClient:
        return self

    async def __aexit__(self, *_args: object) -> None:
        await self.aclose()

    def _get_awb_lock(self, api_key_hash: str, awb: str) -> asyncio.Lock:
        lock_key = (api_key_hash, awb)
        lock = self._awb_locks.get(lock_key)
        if lock is None:
            lock = asyncio.Lock()
            self._awb_locks[lock_key] = lock
        return lock

    def _backoff_delay(self, attempt_index: int) -> float:
        base = self.backoff_base * (2**attempt_index)
        jitter = random.uniform(0.0, self.backoff_base * 0.5)
        return base + jitter

    def clear_pincode_memory_cache(self) -> None:
        self._pincode_cache.clear()

    def _cache_pincode_mem(self, pincode: str, data: dict[str, Any]) -> None:
        self._pincode_cache[pincode] = dict(data)
        self._pincode_cache.move_to_end(pincode)
        while len(self._pincode_cache) > _MAX_PINCODE_CACHE_SIZE:
            self._pincode_cache.popitem(last=False)

    def _remaining(self, deadline: float | None) -> float | None:
        if deadline is None:
            return None
        return deadline - time.monotonic()

    async def _sleep_bounded(self, delay: float, deadline: float | None) -> bool:
        """Sleep up to min(delay, remaining budget). Returns False if deadline already expired."""
        rem = self._remaining(deadline)
        if rem is not None:
            if rem <= 0.0:
                return False
            await asyncio.sleep(min(max(0.0, delay), rem))
            return self._remaining(deadline) > 0.0  # type: ignore[operator]
        await asyncio.sleep(max(0.0, delay))
        return True

    async def _send_once(
        self,
        method: str,
        path: str,
        api_key: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        deadline: float | None = None,
    ) -> httpx.Response:
        rem = self._remaining(deadline)
        if rem is not None:
            if rem <= 0.0:
                raise httpx.TimeoutException("TMS wall-clock deadline exceeded")
            try:
                await asyncio.wait_for(self.rate_limiter.acquire(api_key), timeout=rem)
            except asyncio.TimeoutError as exc:
                raise httpx.TimeoutException("TMS deadline exceeded waiting for rate limiter") from exc
        else:
            await self.rate_limiter.acquire(api_key)

        rem_after = self._remaining(deadline)
        if rem_after is not None and rem_after <= 0.0:
            raise httpx.TimeoutException("TMS wall-clock deadline exceeded")
        req_timeout = max(0.1, min(15.0, rem_after)) if rem_after is not None else 15.0

        client = self._get_http_client()
        url = f"{self.base_url}{path}"
        headers = adapter.build_headers(api_key, idempotency_key=idempotency_key)
        return await client.request(
            method,
            url,
            params=params,
            json=json_body,
            headers=headers,
            timeout=req_timeout,
        )

    async def create_sandbox_tenant(self, tenant_name: str) -> dict[str, Any]:
        client = self._get_http_client()
        url = f"{self.base_url}/v1/sandbox/tenants"
        resp = await client.post(url, json={"name": tenant_name})
        resp.raise_for_status()
        return _safe_json(resp)

    async def _get_json_with_retry(
        self,
        path: str,
        api_key: str,
        *,
        params: dict[str, Any] | None = None,
        max_attempts: int = 4,
        max_rate_limit_retries: int = 5,
        deadline: float | None = None,
    ) -> dict[str, Any]:
        op_deadline = deadline if deadline is not None else (time.monotonic() + self.get_deadline_seconds)
        attempt = 0
        rl_retries = 0
        last_error = "unknown error"

        while attempt < max_attempts:
            rem = self._remaining(op_deadline)
            if rem is not None and rem <= 0.0:
                last_error = "deadline exceeded"
                break
            try:
                response = await self._send_once("GET", path, api_key, params=params, deadline=op_deadline)
            except _TRANSIENT_HTTPX_ERRORS as exc:
                last_error = f"{type(exc).__name__}"
                logger.warning("TMS GET %s transient error (attempt %d): %s", path, attempt + 1, last_error)
                attempt += 1
                if attempt < max_attempts:
                    if not await self._sleep_bounded(self._backoff_delay(attempt - 1), op_deadline):
                        break
                continue

            status = response.status_code
            if 200 <= status < 300:
                return _safe_json(response)

            if status == 429:
                rl_retries += 1
                retry_after = _parse_retry_after(response, default=2.0)
                logger.warning("TMS GET %s hit 429, pausing %.2fs", path, retry_after)
                await self.rate_limiter.notify_rate_limit(api_key, retry_after)
                if rl_retries > max_rate_limit_retries:
                    raise TMSRateLimitError(f"TMS GET {path} exceeded 429 retry budget")
                rem_rl = self._remaining(op_deadline)
                if rem_rl is not None and retry_after >= rem_rl:
                    raise TMSRateLimitError(f"TMS GET {path} exceeded wall-clock deadline on 429")
                continue

            if status == 404:
                raise TMSNotFoundError(f"TMS resource not found: {path}")

            if 400 <= status < 500:
                raise TMSTerminalError(f"TMS GET {path} failed with HTTP {status}")

            last_error = f"HTTP {status}"
            logger.warning("TMS GET %s returned HTTP %d (attempt %d)", path, status, attempt + 1)
            attempt += 1
            if attempt < max_attempts:
                if not await self._sleep_bounded(self._backoff_delay(attempt - 1), op_deadline):
                    break

        raise TMSError(f"TMS GET {path} failed after {max_attempts} attempts: {last_error}")

    async def get_ndr_page(
        self,
        api_key: str,
        *,
        status: str | None = "open",
        page: int = 1,
        per_page: int = 50,
        awb: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if awb is not None:
            params["awb"] = awb
            if status is not None:
                params["status"] = status
        else:
            if status is not None:
                params["status"] = status
            params["page"] = page
            params["per_page"] = per_page
        return await self._get_json_with_retry(adapter.NDR_LIST_PATH, api_key, params=params)

    async def get_shipment(self, api_key: str, awb: str, *, deadline: float | None = None) -> dict[str, Any]:
        return await self._get_json_with_retry(adapter.shipment_path(awb), api_key, deadline=deadline)

    async def check_pincode(
        self,
        api_key: str,
        pincode: str,
        *,
        db: Session | None = None,
    ) -> dict[str, Any]:
        """Permanent pincode cache: memory LRU -> DB pincode_cache -> live GET /v1/pincodes/{pin}."""
        pin = str(pincode or "").strip()
        cached = self._pincode_cache.get(pin)
        if cached is not None:
            self._pincode_cache.move_to_end(pin)
            return dict(cached)

        if db is not None:
            row = db.get(PincodeCache, pin)
            if row is not None:
                data = {
                    "pincode": row.pincode,
                    "valid": bool(row.valid),
                    "serviceable": bool(row.serviceable),
                    "cached": True,
                }
                self._cache_pincode_mem(pin, data)
                return data
            db.commit()  # release read transaction before HTTP await

        data = await self._get_json_with_retry(adapter.pincode_path(pin), api_key)
        valid = bool(data.get("valid", True))
        serviceable = bool(data.get("serviceable", False))
        normalized = {"pincode": pin, "valid": valid, "serviceable": serviceable}
        self._cache_pincode_mem(pin, normalized)

        if db is not None:
            try:
                existing = db.get(PincodeCache, pin)
                if existing is None:
                    db.add(PincodeCache(pincode=pin, valid=valid, serviceable=serviceable))
                    db.commit()
            except IntegrityError:
                db.rollback()
        return normalized

    def _update_shipment_from_tms(
        self,
        db: Session,
        key_hash: str,
        awb: str,
        shipment_json: dict[str, Any],
        action_type: str,
        request_body: dict[str, Any],
    ) -> None:
        shipment = db.get(Shipment, (key_hash, awb))
        if shipment is None:
            return
        shipment.tms_snapshot = dict(shipment_json)
        if shipment_json.get("status"):
            shipment.status = str(shipment_json["status"])
        if shipment_json.get("payment_mode"):
            shipment.payment_mode = str(shipment_json["payment_mode"])
        if "opted_out" in shipment_json:
            shipment.opted_out = bool(shipment_json["opted_out"])
        if action_type == "address":
            vault = dict(shipment.pii_vault or {})
            vault["line1"] = request_body.get("line1", vault.get("line1", ""))
            shipment.pii_vault = vault
            if request_body.get("city"):
                shipment.city = str(request_body["city"])

    async def execute_write(
        self,
        db: Session,
        *,
        api_key: str,
        awb: str,
        action_type: str,
        payload: dict[str, Any],
        conversation_id: str | None = None,
    ) -> TMSWriteResult:
        """Multi-tenant, Zero-TX-across-I/O outbox executor with delta reconciliation.
        If reconcile GET stays unreachable, raises TMSAmbiguousError — NEVER blind-retries POST."""
        key_hash = hash_api_key(api_key)
        lock = self._get_awb_lock(key_hash, awb)
        op_deadline = time.monotonic() + self.write_deadline_seconds

        async with lock:
            idempotency_key = compute_idempotency_key(
                awb, action_type, payload, tms_api_key_hash=key_hash, seq=1
            )

            existing = db.scalar(
                select(TMSAction).where(TMSAction.idempotency_key == idempotency_key)
            )
            shipment = db.get(Shipment, (key_hash, awb))
            default_city = shipment.city if shipment is not None else None
            baseline_snapshot = (
                dict(shipment.tms_snapshot)
                if shipment is not None and isinstance(shipment.tms_snapshot, dict)
                else {}
            )

            path, request_body = adapter.build_write_request(
                action_type,
                awb,
                payload,
                default_city=default_city,
            )

            # A -> B -> A guard: only bump seq when a newer CONFIRMED/RECONCILED write
            # of the same action_type superseded existing AND live TMS differs from target.
            if existing is not None and existing.status in ("CONFIRMED", "RECONCILED"):
                superseded = db.scalar(
                    select(TMSAction.id)
                    .where(
                        TMSAction.tms_api_key_hash == key_hash,
                        TMSAction.awb == awb,
                        TMSAction.action_type == action_type,
                        TMSAction.id > existing.id,
                        TMSAction.status.in_(("CONFIRMED", "RECONCILED")),
                    )
                    .limit(1)
                )
                if superseded is not None:
                    db.commit()  # close read TX before live reconcile GET
                    try:
                        live_snap = await self.get_shipment(api_key, awb, deadline=op_deadline)
                    except TMSError as exc:
                        raise TMSAmbiguousError(
                            f"TMS reconcile GET unreachable during A->B->A check for {awb}: {type(exc).__name__}"
                        ) from exc
                    if adapter.is_state_applied(live_snap, action_type, request_body, baseline_snapshot=None):
                        db.commit()
                        return TMSWriteResult(
                            ok=True,
                            status="RECONCILED",
                            idempotency_key=idempotency_key,
                            shipment=live_snap,
                            payment_link=live_snap.get("payment_link"),
                            attempts=existing.attempts,
                            http_status=existing.http_status,
                            latency_ms=existing.latency_ms,
                            reconciled_from_get=True,
                        )
                    baseline_snapshot = dict(live_snap)
                    for seq in range(2, 21):
                        cand_key = compute_idempotency_key(
                            awb, action_type, payload, tms_api_key_hash=key_hash, seq=seq
                        )
                        cand_row = db.scalar(
                            select(TMSAction).where(TMSAction.idempotency_key == cand_key)
                        )
                        if cand_row is None or cand_row.status not in ("CONFIRMED", "RECONCILED"):
                            idempotency_key = cand_key
                            existing = cand_row
                            break

            if existing is not None and existing.status in ("CONFIRMED", "RECONCILED"):
                snap = dict(baseline_snapshot)
                db.commit()
                return TMSWriteResult(
                    ok=True,
                    status=existing.status,
                    idempotency_key=idempotency_key,
                    shipment=snap,
                    payment_link=snap.get("payment_link"),
                    attempts=existing.attempts,
                    http_status=existing.http_status,
                    latency_ms=existing.latency_ms,
                    reconciled_from_get=bool(existing.reconciled_from_get),
                )

            if existing is not None:
                action_id = existing.id
                if existing.baseline_snapshot:
                    baseline_snapshot = dict(existing.baseline_snapshot)
                existing.conversation_id = conversation_id or existing.conversation_id
                existing.payload = dict(request_body)
                existing.baseline_snapshot = dict(baseline_snapshot)
                existing.status = "DISPATCHED"
                existing.attempts = 1
                existing.last_error = None
                db.commit()
            else:
                row = TMSAction(
                    conversation_id=conversation_id,
                    tms_api_key_hash=key_hash,
                    awb=awb,
                    action_type=action_type,
                    idempotency_key=idempotency_key,
                    payload=dict(request_body),
                    baseline_snapshot=dict(baseline_snapshot),
                    status="DISPATCHED",
                    attempts=1,
                )
                db.add(row)
                try:
                    db.commit()
                    action_id = row.id
                except IntegrityError:
                    db.rollback()
                    raced = db.scalar(
                        select(TMSAction).where(TMSAction.idempotency_key == idempotency_key)
                    )
                    if raced is not None and raced.status in ("CONFIRMED", "RECONCILED"):
                        db.commit()
                        return TMSWriteResult(
                            ok=True,
                            status=raced.status,
                            idempotency_key=idempotency_key,
                            shipment=dict(baseline_snapshot),
                            payment_link=baseline_snapshot.get("payment_link"),
                            attempts=raced.attempts,
                            reconciled_from_get=bool(raced.reconciled_from_get),
                        )
                    if raced is None:
                        raise
                    action_id = raced.id
                    if raced.baseline_snapshot:
                        baseline_snapshot = dict(raced.baseline_snapshot)
                    raced.status = "DISPATCHED"
                    db.commit()

            # Transaction is now closed — safe to perform network I/O and sleeps!
            max_attempts = 3
            max_rl_retries = 5
            rl_retries = 0
            attempt = 0

            while attempt < max_attempts:
                attempt_no = attempt + 1
                t0 = time.monotonic()
                ambiguous_reason: str | None = None
                http_status: int | None = None

                try:
                    response = await self._send_once(
                        "POST",
                        path,
                        api_key,
                        json_body=request_body,
                        idempotency_key=idempotency_key,
                        deadline=op_deadline,
                    )
                    latency_ms = int((time.monotonic() - t0) * 1000)
                    http_status = response.status_code
                except _TRANSIENT_HTTPX_ERRORS as exc:
                    latency_ms = int((time.monotonic() - t0) * 1000)
                    ambiguous_reason = type(exc).__name__
                    response = None

                if response is not None:
                    status = response.status_code
                    if 200 <= status < 300:
                        shipment_json = _safe_json(response)
                        action_row = db.get(TMSAction, action_id)
                        if action_row is not None:
                            action_row.status = "CONFIRMED"
                            action_row.attempts = attempt_no
                            action_row.http_status = status
                            action_row.latency_ms = latency_ms
                            action_row.last_error = None
                        self._update_shipment_from_tms(
                            db, key_hash, awb, shipment_json, action_type, request_body
                        )
                        db.add(
                            TimelineEvent(
                                tms_api_key_hash=key_hash,
                                awb=awb,
                                conversation_id=conversation_id,
                                event_type="TMS_WRITE_CONFIRMED",
                                actor="tms",
                                metadata_masked=_safe_write_metadata(
                                    action_type,
                                    idempotency_key,
                                    request_body,
                                    shipment_json,
                                    attempt_no,
                                    http_status=status,
                                    latency_ms=latency_ms,
                                ),
                            )
                        )
                        db.commit()
                        return TMSWriteResult(
                            ok=True,
                            status="CONFIRMED",
                            idempotency_key=idempotency_key,
                            shipment=shipment_json,
                            payment_link=shipment_json.get("payment_link"),
                            attempts=attempt_no,
                            http_status=status,
                            latency_ms=latency_ms,
                        )

                    if status == 429:
                        rl_retries += 1
                        retry_after = _parse_retry_after(response, default=2.0)
                        logger.warning("TMS POST %s hit 429, pausing %.2fs", path, retry_after)
                        await self.rate_limiter.notify_rate_limit(api_key, retry_after)
                        rem_rl = self._remaining(op_deadline)
                        deadline_hit = rem_rl is not None and retry_after >= rem_rl
                        if rl_retries > max_rl_retries or deadline_hit:
                            reason = "Wall-clock deadline exceeded on HTTP 429" if deadline_hit else "HTTP 429 rate-limit retries exhausted"
                            action_row = db.get(TMSAction, action_id)
                            if action_row is not None:
                                action_row.status = "FAILED"
                                action_row.attempts = attempt_no
                                action_row.http_status = 429
                                action_row.last_error = reason
                            db.add(
                                TimelineEvent(
                                    tms_api_key_hash=key_hash,
                                    awb=awb,
                                    conversation_id=conversation_id,
                                    event_type="TMS_WRITE_FAILED",
                                    actor="tms",
                                    metadata_masked={
                                        "action_type": action_type,
                                        "idempotency_key": idempotency_key,
                                        "status_code": 429,
                                        "attempts": attempt_no,
                                    },
                                )
                            )
                            db.commit()
                            raise TMSRateLimitError(
                                f"TMS write {action_type} for {awb}: {reason}"
                            )
                        continue

                    if status == 409:
                        body_json = _safe_json(response)
                        if adapter.is_opted_out_conflict(status, body_json):
                            action_row = db.get(TMSAction, action_id)
                            if action_row is not None:
                                action_row.status = "FAILED"
                                action_row.attempts = attempt_no
                                action_row.http_status = 409
                                action_row.latency_ms = latency_ms
                                action_row.last_error = "OPTED_OUT"
                            ship = db.get(Shipment, (key_hash, awb))
                            if ship is not None:
                                ship.opted_out = True
                            db.add(
                                TimelineEvent(
                                    tms_api_key_hash=key_hash,
                                    awb=awb,
                                    conversation_id=conversation_id,
                                    event_type="TMS_WRITE_OPTED_OUT",
                                    actor="tms",
                                    metadata_masked={
                                        "action_type": action_type,
                                        "idempotency_key": idempotency_key,
                                        "status_code": 409,
                                    },
                                )
                            )
                            db.commit()
                            raise TMSOptedOutError(f"Shipment {awb} is opted out in TMS")

                    if 400 <= status < 500 and status != 409:
                        err_msg = f"TMS write {action_type} rejected with HTTP {status}"
                        action_row = db.get(TMSAction, action_id)
                        if action_row is not None:
                            action_row.status = "FAILED"
                            action_row.attempts = attempt_no
                            action_row.http_status = status
                            action_row.latency_ms = latency_ms
                            action_row.last_error = err_msg
                        db.add(
                            TimelineEvent(
                                tms_api_key_hash=key_hash,
                                awb=awb,
                                conversation_id=conversation_id,
                                event_type="TMS_WRITE_FAILED",
                                actor="tms",
                                metadata_masked={
                                    "action_type": action_type,
                                    "idempotency_key": idempotency_key,
                                    "status_code": status,
                                    "attempts": attempt_no,
                                },
                            )
                        )
                        db.commit()
                        raise TMSTerminalError(err_msg)

                    ambiguous_reason = f"HTTP_{status}"

                # Ambiguous outcome (409 non-OPTED_OUT, 5xx, timeout/drop): reconcile via retryable GET first.
                assert ambiguous_reason is not None
                action_row = db.get(TMSAction, action_id)
                if action_row is not None:
                    action_row.attempts = attempt_no
                    action_row.http_status = http_status
                    action_row.latency_ms = latency_ms
                    action_row.last_error = ambiguous_reason
                db.add(
                    TimelineEvent(
                        tms_api_key_hash=key_hash,
                        awb=awb,
                        conversation_id=conversation_id,
                        event_type="TMS_WRITE_AMBIGUOUS",
                        actor="tms",
                        metadata_masked={
                            "action_type": action_type,
                            "idempotency_key": idempotency_key,
                            "attempt": attempt_no,
                            "reason": ambiguous_reason,
                        },
                    )
                )
                db.commit()

                try:
                    reconciled_shipment = await self.get_shipment(api_key, awb, deadline=op_deadline)
                except TMSError as exc:
                    # NEVER blind-retry POST if reconcile GET stays unreachable!
                    err_msg = (
                        f"TMS reconcile GET unreachable for {awb} after {ambiguous_reason}: "
                        f"{type(exc).__name__} — aborted blind retry to prevent double-booking"
                    )
                    logger.warning(err_msg)
                    action_row = db.get(TMSAction, action_id)
                    if action_row is not None:
                        action_row.status = "AMBIGUOUS_UNRESOLVED"
                        action_row.last_error = err_msg[:400]
                    db.add(
                        TimelineEvent(
                            tms_api_key_hash=key_hash,
                            awb=awb,
                            conversation_id=conversation_id,
                            event_type="TMS_RECONCILE_UNREACHABLE",
                            actor="tms",
                            metadata_masked={
                                "action_type": action_type,
                                "idempotency_key": idempotency_key,
                                "attempt": attempt_no,
                                "error": type(exc).__name__,
                            },
                        )
                    )
                    db.commit()
                    raise TMSAmbiguousError(err_msg) from exc

                if adapter.is_state_applied(
                    reconciled_shipment,
                    action_type,
                    request_body,
                    baseline_snapshot=baseline_snapshot,
                ):
                    action_row = db.get(TMSAction, action_id)
                    if action_row is not None:
                        action_row.status = "RECONCILED"
                        action_row.reconciled_from_get = True
                        action_row.last_error = None
                    self._update_shipment_from_tms(
                        db, key_hash, awb, reconciled_shipment, action_type, request_body
                    )
                    db.add(
                        TimelineEvent(
                            tms_api_key_hash=key_hash,
                            awb=awb,
                            conversation_id=conversation_id,
                            event_type="TMS_WRITE_RECONCILED",
                            actor="tms",
                            metadata_masked=_safe_write_metadata(
                                action_type,
                                idempotency_key,
                                request_body,
                                reconciled_shipment,
                                attempt_no,
                                http_status=http_status,
                                latency_ms=latency_ms,
                                reconciled_from_get=True,
                            ),
                        )
                    )
                    db.commit()
                    return TMSWriteResult(
                        ok=True,
                        status="RECONCILED",
                        idempotency_key=idempotency_key,
                        shipment=reconciled_shipment,
                        payment_link=reconciled_shipment.get("payment_link"),
                        attempts=attempt_no,
                        http_status=http_status,
                        latency_ms=latency_ms,
                        reconciled_from_get=True,
                    )

                # Confirmed NOT applied via GET -> safe to retry POST with identical Idempotency-Key
                attempt += 1
                if attempt < max_attempts:
                    if not await self._sleep_bounded(self._backoff_delay(attempt - 1), op_deadline):
                        break

            action_row = db.get(TMSAction, action_id)
            last_err = action_row.last_error if action_row is not None else "unknown"
            err_msg = (
                f"TMS write {action_type} for {awb} failed after {max_attempts} attempts: {last_err}"
            )
            if action_row is not None:
                action_row.status = "FAILED"
            db.add(
                TimelineEvent(
                    tms_api_key_hash=key_hash,
                    awb=awb,
                    conversation_id=conversation_id,
                    event_type="TMS_WRITE_FAILED",
                    actor="tms",
                    metadata_masked={
                        "action_type": action_type,
                        "idempotency_key": idempotency_key,
                        "attempts": max_attempts,
                        "reason": last_err,
                    },
                )
            )
            db.commit()
            raise TMSTerminalError(err_msg)
