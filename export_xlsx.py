"""Запись каталога в XLSX (openpyxl)."""

from __future__ import annotations

from typing import Any

from openpyxl import Workbook

EXPORT_COLUMNS: list[str] = [
    "Ссылка на товар",
    "Артикул",
    "Название",
    "Цена",
    "Описание",
    "Ссылки на изображения через запятую",
    "Все характеристики с сохранением их структуры",
    "Название селлера",
    "Ссылка на селлера",
    "Размеры товара через запятую",
    "Остатки по товару (число)",
    "Рейтинг",
    "Количество отзывов",
]


def write_xlsx(path: str, rows: list[dict[str, Any]]) -> None:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Каталог"
    for col_idx, title in enumerate(EXPORT_COLUMNS, start=1):
        ws.cell(row=1, column=col_idx, value=title)
    for row_idx, row in enumerate(rows, start=2):
        for col_idx, key in enumerate(EXPORT_COLUMNS, start=1):
            val = row.get(key)
            if isinstance(val, float):
                ws.cell(row=row_idx, column=col_idx, value=val)
            elif val is None:
                ws.cell(row=row_idx, column=col_idx, value="")
            else:
                ws.cell(row=row_idx, column=col_idx, value=val)
    wb.save(path)
