"""Regression coverage for year labels in focused tables."""

from app.services.evidence import terms
from app.services.parser import parse
from app.services.selection import focus_table


def test_multiline_header_retains_year_columns():
    table = (
        "Consolidated balance sheets | |\n"
        "Years ended | 2023 | 2022\n"
        + "\n".join(f"Other item {i} | {i * 100} | {i * 90}" for i in range(40))
        + "\nTotal assets | 5000 | 4500"
    )
    result = focus_table(table, terms("total assets"), "total assets")
    assert "Years ended | 2023 | 2022" in result
    assert "Total assets | 5000 | 4500" in result
    assert "Other item 20" not in result


def test_parsed_table_retains_year_context():
    html = (
        "<table><tr><th>Balance sheet</th><th></th><th></th></tr>"
        "<tr><th>Item</th><th>2023</th><th>2022</th></tr>"
        + "".join(f"<tr><td>Expense {i}</td><td>{i * 100}</td><td>{i * 90}</td></tr>"
                  for i in range(40))
        + "<tr><td>Total assets</td><td>5000</td><td>4500</td></tr></table>"
    )
    _, _, blocks, _ = parse(html, tables=True)
    table = next(body for _, kind, body in blocks if kind == "table")
    result = focus_table(table, terms("total assets"), "total assets")
    assert "Item | 2023 | 2022" in result
    assert "Total assets | 5000 | 4500" in result


def test_single_header_remains_intact():
    table = (
        "Item | 2023 | 2022\n"
        + "\n".join(f"Expense {i} | {i * 100} | {i * 90}" for i in range(40))
        + "\nTotal assets | 5000 | 4500"
    )
    result = focus_table(table, terms("total assets"), "total assets")
    assert result.splitlines()[0] == "Item | 2023 | 2022"
    assert "Total assets | 5000 | 4500" in result


def test_small_table_is_preserved():
    table = "Item | 2023 | 2022\nTotal assets | 5000 | 4500"
    assert focus_table(table, terms("total assets"), "total assets") == table


def test_single_year_column_keeps_its_label():
    table = (
        "Balance sheet |\nItem | 2023\n"
        + "\n".join(f"Expense {i} | {i * 100}" for i in range(50))
        + "\nTotal assets | 5000"
    )
    result = focus_table(table, terms("total assets"), "total assets")
    assert "Item | 2023" in result
    assert "Total assets | 5000" in result


def test_units_before_year_columns_are_retained():
    table = (
        "Balance sheet | |\nAmounts in millions | |\nItem | 2023 | 2022\n"
        + "\n".join(f"Expense {i} | {i * 100} | {i * 90}" for i in range(40))
        + "\nTotal assets | 5000 | 4500"
    )
    result = focus_table(table, terms("total assets"), "total assets")
    assert "Amounts in millions | |" in result
    assert "Item | 2023 | 2022" in result
    assert "Total assets | 5000 | 4500" in result


def test_as_of_single_year_header_is_retained():
    table = (
        "Balance sheet |\nAs of December 31 | 2023\n"
        + "\n".join(f"Expense {i} | {i * 100}" for i in range(50))
        + "\nTotal assets | 5000"
    )
    result = focus_table(table, terms("total assets"), "total assets")
    assert "As of December 31 | 2023" in result
    assert "Total assets | 5000" in result


def test_year_header_with_empty_trailing_cell_is_retained():
    table = (
        "Balance sheet |\nItem | 2023 |\n"
        + "\n".join(f"Expense {i} | {i * 100} |" for i in range(50))
        + "\nTotal assets | 5000 |"
    )
    result = focus_table(table, terms("total assets"), "total assets")
    assert "Item | 2023 |" in result
    assert "Total assets | 5000 |" in result


def test_headers_do_not_reduce_data_row_allowance():
    table = (
        "Balance sheet | |\nAmounts in millions | |\nItem | 2023 | 2022\n"
        + "\n".join(f"Assets category {i} | {1000 + i} | {900 + i}" for i in range(20))
    )
    result = focus_table(table, terms("assets"), "assets")
    assert "Amounts in millions | |" in result
    assert "Item | 2023 | 2022" in result
    assert sum(line.startswith("Assets category") for line in result.splitlines()) == 9
