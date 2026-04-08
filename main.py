"""
Парсер каталога Wildberries по поисковому запросу → XLSX + отфильтрованный файл.

Запуск:
  python main.py
  python main.py --query "пальто из натуральной шерсти" --out full.xlsx --filtered filtered.xlsx
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from typing import Any

from export_xlsx import write_xlsx
from wb_client import (
    DEFAULT_DEST,
    WildberriesClient,
    extract_country,
    format_sizes,
    image_urls,
    is_russia_country,
    min_price_rub,
)


def product_url(nm: int) -> str:
    return f"https://www.wildberries.ru/catalog/{nm}/detail.aspx"


def seller_url(supplier_id: int) -> str:
    return f"https://www.wildberries.ru/seller/{supplier_id}"


def build_row(
    client: WildberriesClient,
    product: dict[str, Any],
    card: dict[str, Any] | None,
) -> dict[str, Any]:
    nm = int(product["id"])
    grouped = (card or {}).get("grouped_options") or []
    media = (card or {}).get("media") or {}
    photo_count = int(media.get("photo_count") or product.get("pics") or 0)
    basket = client.resolve_basket(nm)
    imgs = image_urls(nm, photo_count, basket)
    price = min_price_rub(product)
    rating = product.get("reviewRating")
    if rating is None:
        rating = product.get("nmReviewRating")
    if rating is None:
        rating = product.get("rating")

    name = (card or {}).get("imt_name") or product.get("name") or ""
    description = (card or {}).get("description") or ""

    supplier_id = int(product.get("supplierId") or 0)
    supplier_name = str(product.get("supplier") or "")

    characteristics_json = json.dumps(grouped, ensure_ascii=False)

    qty = product.get("totalQuantity")
    try:
        stock = int(qty) if qty is not None else 0
    except (TypeError, ValueError):
        stock = 0

    feedbacks = product.get("nmFeedbacks")
    if feedbacks is None:
        feedbacks = product.get("feedbacks")

    row: dict[str, Any] = {
        "Ссылка на товар": product_url(nm),
        "Артикул": nm,
        "Название": name,
        "Цена": price if price is not None else "",
        "Описание": description,
        "Ссылки на изображения через запятую": ", ".join(imgs),
        "Все характеристики с сохранением их структуры": characteristics_json,
        "Название селлера": supplier_name,
        "Ссылка на селлера": seller_url(supplier_id) if supplier_id else "",
        "Размеры товара через запятую": format_sizes(product),
        "Остатки по товару (число)": stock,
        "Рейтинг": float(rating) if rating is not None else "",
        "Количество отзывов": int(feedbacks) if feedbacks is not None else "",
        "_country": extract_country(grouped),
    }
    return row


def passes_filter(row: dict[str, Any]) -> bool:
    try:
        rating = float(row["Рейтинг"])
    except (TypeError, ValueError):
        return False
    try:
        price = float(row["Цена"])
    except (TypeError, ValueError):
        return False
    if rating < 4.5:
        return False
    if price > 10000:
        return False
    if not is_russia_country(str(row.get("_country", ""))):
        return False
    return True


def strip_internal(row: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if not k.startswith("_")}


def run(
    query: str,
    out_full: str,
    out_filtered: str,
    dest: str,
    max_pages: int | None,
    limit: int | None,
    delay: float,
) -> int:
    rows_out: list[dict[str, Any]] = []
    with WildberriesClient(dest=dest) as client:
        page = 1
        expected_total: int | None = None
        while page <= 100:
            if max_pages is not None and page > max_pages:
                break
            data = None
            search_err: RuntimeError | None = None
            for try_search in range(4):
                try:
                    data = client.search_catalog_page(query, page)
                    search_err = None
                    break
                except RuntimeError as e:
                    search_err = e
                    time.sleep(3.0 * (try_search + 1))
            if data is None:
                assert search_err is not None
                print(
                    f"Ошибка поиска (страница {page}): {search_err}",
                    file=sys.stderr,
                )
                print(
                    "Подсказка: повторите запуск позже или увеличьте паузу между товарами.",
                    file=sys.stderr,
                )
                return 1
            products = data.get("products") or []
            if expected_total is None:
                expected_total = int(data.get("total") or 0)
            if not products:
                break
            short_retry = 0
            while (
                len(products) < 100
                and expected_total > 0
                and page * 100 < expected_total - 100
                and short_retry < 5
            ):
                short_retry += 1
                time.sleep(2.5)
                try:
                    data = client.search_catalog_page(query, page)
                    products = data.get("products") or []
                except RuntimeError:
                    break
            for product in products:
                if limit is not None and len(rows_out) >= limit:
                    break
                nm = int(product["id"])
                card = client.fetch_card_json(nm)
                row = build_row(client, product, card)
                rows_out.append(row)
                if delay > 0:
                    time.sleep(delay)
            if limit is not None and len(rows_out) >= limit:
                break
            if len(products) < 100:
                break
            page += 1

    public_rows = [strip_internal(r) for r in rows_out]
    write_xlsx(out_full, public_rows)

    filtered = [strip_internal(r) for r in rows_out if passes_filter(r)]
    write_xlsx(out_filtered, filtered)

    print(
        f"Готово: {len(public_rows)} позиций → {out_full}; "
        f"по фильтру: {len(filtered)} → {out_filtered}"
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Wildberries: поиск → XLSX")
    parser.add_argument(
        "--query",
        default="пальто из натуральной шерсти",
        help="Поисковый запрос",
    )
    parser.add_argument(
        "--out",
        default="full_catalog.xlsx",
        help="Полный каталог XLSX",
    )
    parser.add_argument(
        "--filtered",
        default="filtered_catalog.xlsx",
        help="Выборка: рейтинг≥4.5, цена≤10000, страна Россия",
    )
    parser.add_argument(
        "--dest",
        default=DEFAULT_DEST,
        help="Параметр региона dest (как в запросах WB)",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=None,
        help="Ограничить число страниц поиска (для отладки)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Максимум товаров (для отладки)",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.06,
        help="Пауза сек после каждого товара (снижает 429)",
    )
    args = parser.parse_args()

    return run(
        query=args.query,
        out_full=args.out,
        out_filtered=args.filtered,
        dest=args.dest,
        max_pages=args.max_pages,
        limit=args.limit,
        delay=args.delay,
    )


if __name__ == "__main__":
    raise SystemExit(main())
