"""Deterministic extraction quality metrics for synthetic and reviewed ground truth."""

import re

from .schemas import ExpectedTable, ExtractedTable, TableAccuracy


def _normalized_cell(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def table_cell_accuracy(extracted: ExtractedTable, expected: ExpectedTable) -> TableAccuracy:
    """Compare headers and cell text by row/column position, penalizing extras."""
    expected_cells = {
        (0, column): _normalized_cell(value) for column, value in enumerate(expected.column_headers)
    }
    actual_cells = {
        (0, column): _normalized_cell(value)
        for column, value in enumerate(extracted.column_headers)
    }
    for row_index, expected_row in enumerate(expected.rows, start=1):
        expected_cells.update(
            {
                (row_index, column): _normalized_cell(value)
                for column, value in enumerate(expected_row)
            }
        )
    for row_index, extracted_row in enumerate(extracted.rows, start=1):
        actual_cells.update(
            {
                (row_index, column): _normalized_cell(cell.text)
                for column, cell in enumerate(extracted_row)
            }
        )

    coordinates = expected_cells.keys() | actual_cells.keys()
    if not coordinates:
        raise ValueError("Ground-truth table must contain at least one cell")
    matched = sum(
        expected_cells.get(coordinate) == actual_cells.get(coordinate) for coordinate in coordinates
    )
    compared = len(coordinates)
    return TableAccuracy(
        matched_cells=matched,
        compared_cells=compared,
        accuracy=matched / compared,
    )
