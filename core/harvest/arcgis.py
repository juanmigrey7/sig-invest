"""Generic, polite ArcGIS REST harvester (market-agnostic).

Features:
- layer catalogue (``/layers?f=json``) and per-layer metadata;
- paginated ``/query`` with ``resultOffset``, ``outSR=4326``, ``f=geojson`` and a
  fallback to ``f=json`` + Esri-to-GeoJSON conversion;
- an explicit ``outFields`` allow-list (``*`` is refused, so personal fields are never
  requested by accident);
- at least ``min_interval`` seconds between live requests, retries with backoff,
  an on-disk cache (``data/raw/arcgis/...``) and an honest User-Agent;
- a hard stop on 403/429 (:class:`HarvestBlockedError`).

TLS uses the operating-system trust store (``truststore``): on machines where an
antivirus re-signs HTTPS traffic, the bundled certifi store would reject every request.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import logging
import ssl
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx

logger = logging.getLogger(__name__)

DEFAULT_USER_AGENT = "sig-invest/0.1 (private research tool; low rate; contact via owner)"
STOP_STATUSES = frozenset({403, 429})


class HarvestError(RuntimeError):
    """The server answered with an ArcGIS error payload or an unusable response."""


class HarvestBlockedError(HarvestError):
    """The server refused us (403/429): stop the run, do not retry."""


def ssl_context() -> ssl.SSLContext | bool:
    """Return an SSL context backed by the OS trust store, or ``True`` (certifi) as fallback."""
    try:
        import truststore

        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except ImportError:  # pragma: no cover - truststore is a declared dependency
        logger.warning("truststore not installed; falling back to certifi CA bundle")
        return True


@dataclass
class FetchRecord:
    """Trace of one HTTP response used by a harvest (for RawDocument bookkeeping)."""

    url: str
    cache_path: Path
    content_hash: str
    from_cache: bool


@dataclass
class ArcGISClient:
    """Small synchronous client for one ArcGIS Server ``rest/services`` root."""

    services_root: str
    cache_dir: Path = Path("data/raw/arcgis")
    min_interval: float = 1.0
    max_retries: int = 3
    backoff: float = 2.0
    timeout: float = 60.0
    user_agent: str = DEFAULT_USER_AGENT
    transport: httpx.BaseTransport | None = None
    sleep: Callable[[float], None] = time.sleep
    fetched: list[FetchRecord] = field(default_factory=list)
    _last_request: float = field(default=0.0, init=False, repr=False)
    _client: httpx.Client | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        self.services_root = self.services_root.rstrip("/")
        if self.min_interval < 1.0:
            raise ValueError("min_interval below 1 s is not allowed (be polite to public servers)")

    # -- HTTP ---------------------------------------------------------------------------------
    def _http(self) -> httpx.Client:
        if self._client is None:
            kwargs: dict[str, Any] = {
                "timeout": self.timeout,
                "headers": {"User-Agent": self.user_agent},
                "follow_redirects": True,
            }
            if self.transport is not None:
                kwargs["transport"] = self.transport
            else:
                kwargs["verify"] = ssl_context()
            self._client = httpx.Client(**kwargs)
        return self._client

    def close(self) -> None:
        """Close the underlying HTTP client."""
        if self._client is not None:
            self._client.close()
            self._client = None

    def _cache_path(self, url: str) -> Path:
        host = urlsplit(url).netloc.replace(":", "_") or "local"
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:40]
        return self.cache_dir / host / f"{digest}.json"

    def _throttle(self) -> None:
        wait = self.min_interval - (time.monotonic() - self._last_request)
        if wait > 0:
            self.sleep(wait)
        self._last_request = time.monotonic()

    def get_json(self, path: str, params: dict[str, Any], *, use_cache: bool = True) -> Any:
        """GET ``services_root/path`` with ``params``; cached, throttled, retried."""
        query = urlencode(sorted((k, str(v)) for k, v in params.items()))
        url = f"{self.services_root}/{path.lstrip('/')}?{query}"
        cache = self._cache_path(url)
        if use_cache and cache.exists():
            text = cache.read_text(encoding="utf-8")
            self.fetched.append(FetchRecord(url, cache, _sha(text), from_cache=True))
            return _parse(text, url)
        text = self._fetch_live(url)
        payload = _parse(text, url)  # validate before caching: never cache error payloads
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(text, encoding="utf-8")
        self.fetched.append(FetchRecord(url, cache, _sha(text), from_cache=False))
        return payload

    def _fetch_live(self, url: str) -> str:
        last_exc: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            self._throttle()
            try:
                resp = self._http().get(url)
            except httpx.TransportError as exc:
                last_exc = exc
                logger.warning("transport error attempt=%d url=%s err=%s", attempt, url, exc)
            else:
                if resp.status_code in STOP_STATUSES:
                    raise HarvestBlockedError(f"HTTP {resp.status_code} from {url}: stopping")
                if resp.status_code < 400:
                    return resp.text
                last_exc = HarvestError(f"HTTP {resp.status_code} from {url}")
                logger.warning("http error attempt=%d status=%d", attempt, resp.status_code)
            if attempt < self.max_retries:
                self.sleep(self.backoff**attempt)
        raise HarvestError(f"giving up after {self.max_retries} attempts: {url}") from last_exc

    # -- Catalogue ----------------------------------------------------------------------------
    def layers(self, service: str) -> dict[str, Any]:
        """Return ``/layers?f=json`` of a MapServer service (layers + tables, with fields)."""
        return self.get_json(f"{service}/MapServer/layers", {"f": "json"})

    def layer_info(
        self, service: str, layer_id: int, *, server: str = "MapServer"
    ) -> dict[str, Any]:
        """Return the metadata of one layer (``server`` = MapServer or FeatureServer)."""
        return self.get_json(f"{service}/{_server(server)}/{layer_id}", {"f": "json"})

    def count(
        self, service: str, layer_id: int, where: str = "1=1", *, server: str = "MapServer"
    ) -> int:
        """Return the number of records matching ``where``."""
        data = self.get_json(
            f"{service}/{_server(server)}/{layer_id}/query",
            {"where": where, "returnCountOnly": "true", "f": "json"},
        )
        return int(data["count"])

    # -- Features -----------------------------------------------------------------------------
    def iter_features(
        self,
        service: str,
        layer_id: int,
        out_fields: list[str],
        *,
        where: str = "1=1",
        order_by: str | None = None,
        page_size: int = 1000,
        return_geometry: bool = True,
        max_pages: int = 10_000,
        server: str = "MapServer",
    ) -> Iterator[dict[str, Any]]:
        """Yield GeoJSON features (EPSG:4326) page by page.

        ``out_fields`` is an explicit allow-list; ``*`` is refused on purpose. Pages are
        ordered by the layer's object-id field (looked up when ``order_by`` is None) so that
        offsets are stable.
        """
        check_out_fields(out_fields)
        if order_by is None:
            order_by = object_id_field(self.layer_info(service, layer_id, server=server))
        fmt = "geojson"
        offset = 0
        for _ in range(max_pages):
            params: dict[str, Any] = {
                "where": where,
                "outFields": ",".join(out_fields),
                "orderByFields": order_by,
                "resultOffset": offset,
                "resultRecordCount": page_size,
                "returnGeometry": "true" if return_geometry else "false",
                "outSR": 4326,
                "f": fmt,
            }
            path = f"{service}/{_server(server)}/{layer_id}/query"
            try:
                data = self.get_json(path, params)
            except HarvestError as exc:
                if fmt == "geojson" and not isinstance(exc, HarvestBlockedError):
                    logger.info("geojson query failed, falling back to f=json: %s", exc)
                    fmt = "json"
                    continue
                raise
            features = (
                data.get("features", []) if fmt == "geojson" else esri_to_geojson(data)["features"]
            )
            yield from features
            exceeded = data.get("exceededTransferLimit") or (data.get("properties", {}) or {}).get(
                "exceededTransferLimit"
            )
            if not features or (len(features) < page_size and not exceeded):
                return
            offset += len(features)
        raise HarvestError(f"max_pages={max_pages} reached for {service}/{layer_id}")

    def iter_table_rows(
        self,
        service: str,
        table_id: int,
        out_fields: list[str],
        *,
        where: str = "1=1",
        order_by: str = "OBJECTID",
        page_size: int = 2000,
    ) -> Iterator[dict[str, Any]]:
        """Yield attribute dicts from a non-spatial table (``f=json``)."""
        check_out_fields(out_fields)
        offset = 0
        while True:
            data = self.get_json(
                f"{service}/MapServer/{table_id}/query",
                {
                    "where": where,
                    "outFields": ",".join(out_fields),
                    "orderByFields": order_by,
                    "resultOffset": offset,
                    "resultRecordCount": page_size,
                    "returnGeometry": "false",
                    "f": "json",
                },
            )
            rows = [f.get("attributes", {}) for f in data.get("features", [])]
            yield from rows
            if not rows or (len(rows) < page_size and not data.get("exceededTransferLimit")):
                return
            offset += len(rows)


def _server(server: str) -> str:
    """Validate the ArcGIS service type used in a URL path."""
    if server not in ("MapServer", "FeatureServer"):
        raise ValueError(f"unsupported ArcGIS service type {server!r}")
    return server


def object_id_field(layer: dict[str, Any]) -> str:
    """Name of the object-id field of a layer description (``OBJECTID`` if not declared)."""
    if layer.get("objectIdField"):
        return str(layer["objectIdField"])
    for f in layer.get("fields") or []:
        if f.get("type") == "esriFieldTypeOID":
            return str(f["name"])
    return "OBJECTID"


def check_out_fields(out_fields: list[str]) -> None:
    """Refuse wildcard or empty field lists."""
    if not out_fields or any(f.strip() in {"*", ""} for f in out_fields):
        raise ValueError("outFields must be an explicit, non-empty allow-list (no '*')")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _parse(text: str, url: str) -> Any:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise HarvestError(f"non-JSON response from {url}") from exc
    if isinstance(data, dict) and "error" in data:
        err = data["error"]
        code = err.get("code") if isinstance(err, dict) else None
        if code in STOP_STATUSES:
            raise HarvestBlockedError(f"ArcGIS error {code} from {url}")
        raise HarvestError(f"ArcGIS error from {url}: {err}")
    return data


# -- Esri JSON -> GeoJSON ---------------------------------------------------------------------
def _ring_area(ring: list[list[float]]) -> float:
    """Signed area (shoelace); Esri outer rings are clockwise, i.e. negative here."""
    return sum(x1 * y2 - x2 * y1 for (x1, y1, *_), (x2, y2, *_) in itertools.pairwise(ring)) / 2.0


def _point_in_ring(pt: list[float], ring: list[list[float]]) -> bool:
    x, y = pt[0], pt[1]
    inside = False
    for (x1, y1, *_), (x2, y2, *_) in itertools.pairwise(ring):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-300) + x1:
            inside = not inside
    return inside


def esri_geometry_to_geojson(geom: dict[str, Any] | None) -> dict[str, Any] | None:
    """Convert one Esri JSON geometry to a GeoJSON geometry."""
    if not geom:
        return None
    if "x" in geom and "y" in geom:
        if geom["x"] is None:
            return None
        return {"type": "Point", "coordinates": [geom["x"], geom["y"]]}
    if "points" in geom:
        return {"type": "MultiPoint", "coordinates": geom["points"]}
    if "paths" in geom:
        return {"type": "MultiLineString", "coordinates": geom["paths"]}
    if "rings" in geom:
        outers: list[list[list[list[float]]]] = []
        holes: list[list[list[float]]] = []
        for ring in geom["rings"]:
            if len(ring) < 4:
                continue
            (outers.append([ring]) if _ring_area(ring) <= 0 else holes.append(ring))
        for hole in holes:
            owner = next((p for p in outers if _point_in_ring(hole[0], p[0])), None)
            if owner is not None:
                owner.append(hole)
            else:  # orphan counter-clockwise ring: treat as its own polygon
                outers.append([hole])
        return {"type": "MultiPolygon", "coordinates": outers}
    raise HarvestError(f"unsupported Esri geometry keys: {sorted(geom)}")


def esri_to_geojson(data: dict[str, Any]) -> dict[str, Any]:
    """Convert an Esri ``FeatureSet`` (``f=json``) to a GeoJSON ``FeatureCollection``."""
    feats = []
    for f in data.get("features", []):
        feats.append(
            {
                "type": "Feature",
                "properties": f.get("attributes", {}),
                "geometry": esri_geometry_to_geojson(f.get("geometry")),
            }
        )
    return {"type": "FeatureCollection", "features": feats}
