"""Клиент к публичным JSON-эндпоинтам Wildberries (поиск + card.json на CDN)."""

from __future__ import annotations

import json
import time
from typing import Any

import httpx

DEFAULT_DEST = "-1257786"
SEARCH_BASE = "https://search.wb.ru/exactmatch/ru/common/v5/search"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
    "Origin": "https://www.wildberries.ru",
    "Referer": "https://www.wildberries.ru/",
}


def _sleep_backoff(attempt: int, base: float = 0.4) -> None:
    time.sleep(base * (2**attempt))


class WildberriesClient:
    """HTTP-клиент с кэшем card.json и номера basket для изображений."""

    def __init__(
        self,
        dest: str = DEFAULT_DEST,
        timeout: float = 30.0,
    ) -> None:
        self.dest = dest
        self._timeout = timeout
        self._client = httpx.Client(timeout=timeout, follow_redirects=True)
        self._basket_for_nm: dict[int, int | None] = {}
        self._card_for_nm: dict[int, dict[str, Any] | None] = {}
        self._vol_basket_hint: dict[int, int] = {}

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> WildberriesClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def search_catalog_page(
        self,
        query: str,
        page: int,
        spp: int = 30,
    ) -> dict[str, Any]:
        params = {
            "appType": "1",
            "curr": "rub",
            "dest": self.dest,
            "page": str(page),
            "query": query,
            "resultset": "catalog",
            "sort": "popular",
            "spp": str(spp),
        }
        last_err: Exception | None = None
        for attempt in range(8):
            try:
                r = self._client.get(SEARCH_BASE, params=params, headers=HEADERS)
                if r.status_code == 429:
                    last_err = RuntimeError(f"HTTP 429 page={page}")
                    _sleep_backoff(attempt, 1.2)
                    continue
                r.raise_for_status()
                return r.json()
            except (httpx.HTTPError, json.JSONDecodeError) as e:
                last_err = e
                _sleep_backoff(attempt)
        raise RuntimeError(f"search failed after retries: {last_err!r}")

    def resolve_basket(self, nm: int) -> int | None:
        if nm in self._basket_for_nm:
            return self._basket_for_nm[nm]
        self.fetch_card_json(nm)
        return self._basket_for_nm.get(nm)

    def fetch_card_json(self, nm: int) -> dict[str, Any] | None:
        if nm in self._card_for_nm:
            return self._card_for_nm[nm]
        vol = nm // 100_000
        part = nm // 1000
        basket_order = list(range(1, 29))
        hint = self._vol_basket_hint.get(vol)
        if hint is not None:
            basket_order = [hint] + [x for x in basket_order if x != hint]
        for b in basket_order:
            url = (
                f"https://basket-{b:02d}.wbbasket.ru/vol{vol}/part{part}/"
                f"{nm}/info/ru/card.json"
            )
            for attempt in range(3):
                try:
                    r = self._client.get(url, headers=HEADERS)
                    if r.status_code == 429:
                        _sleep_backoff(attempt, 0.6)
                        continue
                    if r.status_code == 200:
                        data = r.json()
                        self._basket_for_nm[nm] = b
                        self._card_for_nm[nm] = data
                        self._vol_basket_hint[vol] = b
                        return data
                    break
                except (httpx.HTTPError, json.JSONDecodeError):
                    _sleep_backoff(attempt)
        self._basket_for_nm[nm] = None
        self._card_for_nm[nm] = None
        return None


def min_price_rub(product: dict[str, Any]) -> float | None:
    prices: list[float] = []
    for s in product.get("sizes") or []:
        pr = (s.get("price") or {}).get("product")
        if pr is not None:
            prices.append(float(pr) / 100.0)
    return min(prices) if prices else None


def format_sizes(product: dict[str, Any]) -> str:
    parts: list[str] = []
    for s in product.get("sizes") or []:
        name = (s.get("name") or "").strip()
        orig = (s.get("origName") or "").strip()
        label = name or orig
        if label:
            parts.append(label)
    return ", ".join(parts)


def image_urls(nm: int, photo_count: int, basket_num: int | None) -> list[str]:
    if not basket_num or photo_count <= 0:
        return []
    vol = nm // 100_000
    part = nm // 1000
    base = (
        f"https://basket-{basket_num:02d}.wbbasket.ru/vol{vol}/part{part}/"
        f"{nm}/images/big"
    )
    urls: list[str] = []
    for i in range(1, photo_count + 1):
        urls.append(f"{base}/{i}.webp")
    return urls


def extract_country(grouped_options: list[dict[str, Any]] | None) -> str:
    if not grouped_options:
        return ""
    for g in grouped_options:
        for opt in g.get("options") or []:
            name = (opt.get("name") or "").lower()
            if "страна" in name:
                return str(opt.get("value") or "").strip()
    return ""


def is_russia_country(value: str) -> bool:
    v = (value or "").lower().strip()
    if not v:
        return False
    return any(
        x in v
        for x in (
            "россия",
            "рф",
            "российская федерация",
            "russia",
        )
    )
