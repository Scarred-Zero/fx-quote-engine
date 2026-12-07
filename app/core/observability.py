from collections import defaultdict
from datetime import datetime, timezone
import json
import logging
import threading
import time
import uuid

from fastapi import FastAPI, Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

logger = logging.getLogger("fx_quote_engine")


def configure_logging(level: int = logging.INFO) -> None:
    root = logging.getLogger("fx_quote_engine")
    if root.handlers:
        root.setLevel(level)
        return
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    root.setLevel(level)
    root.addHandler(handler)
    root.propagate = False


def log_event(event: str, **fields: object) -> None:
    payload = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "event": event,
        **fields,
    }
    logger.info(json.dumps(payload, default=str))


class MetricsRegistry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._requests_total: dict[tuple[str, str, int], int] = defaultdict(int)
        self._latency_sum_ms: dict[tuple[str, str], float] = defaultdict(float)
        self._latency_count: dict[tuple[str, str], int] = defaultdict(int)

    def record(
        self, method: str, path: str, status_code: int, duration_ms: float
    ) -> None:
        with self._lock:
            self._requests_total[(method, path, status_code)] += 1
            self._latency_sum_ms[(method, path)] += duration_ms
            self._latency_count[(method, path)] += 1

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            by_route: list[dict[str, object]] = []
            for (method, path), count in sorted(self._latency_count.items()):
                total_ms = self._latency_sum_ms[(method, path)]
                avg_ms = round(total_ms / count, 3) if count else 0.0
                statuses = {
                    str(code): total
                    for (m, p, code), total in self._requests_total.items()
                    if m == method and p == path
                }
                by_route.append(
                    {
                        "method": method,
                        "path": path,
                        "count": count,
                        "avg_duration_ms": avg_ms,
                        "total_duration_ms": round(total_ms, 3),
                        "statuses": statuses,
                    }
                )
            return {
                "total_requests": sum(self._latency_count.values()),
                "routes": by_route,
            }


class ObservabilityAndSecurityMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: FastAPI, metrics: MetricsRegistry) -> None:
        super().__init__(app)
        self._metrics = metrics

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        incoming_id = request.headers.get("X-Request-ID")
        request_id = (
            incoming_id.strip()
            if incoming_id and incoming_id.strip()
            else str(uuid.uuid4())
        )
        request.state.request_id = request_id

        start = time.perf_counter()
        response: Response | None = None
        try:
            response = await call_next(request)
            return response
        finally:
            duration_ms = round((time.perf_counter() - start) * 1000, 3)
            status_code = response.status_code if response is not None else 500
            route = request.scope.get("route")
            route_path = getattr(route, "path", request.url.path)

            self._metrics.record(
                method=request.method,
                path=route_path,
                status_code=status_code,
                duration_ms=duration_ms,
            )
            log_event(
                "http_request",
                request_id=request_id,
                method=request.method,
                path=request.url.path,
                route=route_path,
                status_code=status_code,
                duration_ms=duration_ms,
                has_idempotency_key=bool(request.headers.get("Idempotency-Key")),
            )

            if response is not None:
                response.headers["X-Request-ID"] = request_id
                response.headers["X-Content-Type-Options"] = "nosniff"
                response.headers["X-Frame-Options"] = "DENY"
                response.headers["Referrer-Policy"] = "no-referrer"
                if request.url.path.startswith("/api/"):
                    response.headers["Cache-Control"] = "no-store"