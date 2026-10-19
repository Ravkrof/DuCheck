"""
DuCheck duplicate-detection core.

This module preserves the original detection logic from the legacy
Streamlit app so the rule behaviour is identical across the 6 named
rules (Rule_1 .. Rule_6).

Public functions:
    - read_csv_file(path_or_buffer)
    - read_csv_file_with_source(path_or_buffer, src_name)
    - aggregate_csv_files(list_of_(path, src))
    - apply_all_rules(df, rules, progress_callback=None)
    - add_group_ids(violations_df)
    - add_counterpart_source_details(violations_df, source_lookup_df=...)

Rule definitions (6 rules; canonical columns referenced by position):
    Rule_1: [4, 5, 6, 7]    - Invoice Date, Invoice Amount, Vendor Number, Invoice Number (full match)
    Rule_2: [12, 5, 6, 7]   - GIN_Num, Invoice Amount, Vendor Number, Invoice Number (alt full match)
    Rule_3: [4, 5, 6]       - Invoice Date, Invoice Amount, Vendor Number
    Rule_4: [4, 6, 7]       - Invoice Date, Vendor Number, Invoice Number
    Rule_5: [4, 5, 7]       - Invoice Date, Invoice Amount, Invoice Number
    Rule_6: [5, 6, 7]       - Invoice Amount, Vendor Number, Invoice Number
"""
from __future__ import annotations

import os
import re
from typing import Callable, Iterable, List, Optional, Tuple

import pandas as pd


# ---------------------------------------------------------------------
# Vendor exclusion configuration
# ---------------------------------------------------------------------
_DEFAULT_EXCLUSIONS = {"1000107202", "1000128074"}
_VENDOR_EXCL_FILE = os.environ.get(
    "DUCHECK_VENDOR_EXCL_FILE",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "global_vendor_exclusions.csv"),
)

try:
    _exclusions_df = pd.read_csv(_VENDOR_EXCL_FILE)
    EXCLUDE_ALL_RULES_VENDORS = set(
        _exclusions_df["Vendor_Number"]
        .astype(str)
        .str.replace(r"[^0-9]", "", regex=True)
        .str.lstrip("0")
    )
    if not EXCLUDE_ALL_RULES_VENDORS:
        EXCLUDE_ALL_RULES_VENDORS = set(_DEFAULT_EXCLUSIONS)
except Exception:
    EXCLUDE_ALL_RULES_VENDORS = set(_DEFAULT_EXCLUSIONS)

EXCLUDE_SPECIFIC_RULES: dict = {}


# ---------------------------------------------------------------------
# Rule configuration (canonical)
# ---------------------------------------------------------------------
DEFAULT_RULES: List[dict] = [
    {"name": "Rule_1", "description": "Full Match (Invoice Date + Amount + Vendor + Invoice No)", "column_positions": [4, 5, 6, 7]},
    {"name": "Rule_2", "description": "Alt Full Match (GIN_Num + Amount + Vendor + Invoice No)",  "column_positions": [12, 5, 6, 7]},
    {"name": "Rule_3", "description": "Partial Match A (Invoice Date + Amount + Vendor)",          "column_positions": [4, 5, 6]},
    {"name": "Rule_4", "description": "Partial Match B (Invoice Date + Vendor + Invoice No)",      "column_positions": [4, 6, 7]},
    {"name": "Rule_5", "description": "Partial Match C (Invoice Date + Amount + Invoice No)",      "column_positions": [4, 5, 7]},
    {"name": "Rule_6", "description": "Partial Match D (Amount + Vendor + Invoice No)",            "column_positions": [5, 6, 7]},
]

RULE6_NAME = "Rule_6"
RULE6_THRESHOLD = 10000.0


# ---------------------------------------------------------------------
# Helper primitives
# ---------------------------------------------------------------------
def _normalize_vendor_series(vendor_series: pd.Series) -> pd.Series:
    return (
        vendor_series.astype("string")
        .fillna("")
        .str.replace(r"[^0-9]", "", regex=True)
        .str.lstrip("0")
    )


def _ers_exclusion_mask(df: pd.DataFrame) -> pd.Series:
    inv = df["Invoice Number"].astype("string").fillna("")
    return inv.str.strip().str.upper().str.startswith("ERS")


def read_csv_file(path_or_buffer, as_text: bool = False) -> pd.DataFrame:
    """Read an invoice CSV. `as_text=True` keeps every column as the raw
    text from the file (no float conversion of IDs, no lost leading zeros),
    which is what the shared dataset stores."""
    df = pd.read_csv(
        path_or_buffer,
        dtype=str if as_text else {
            "Invoice Number": "string",
            "Vendor Number": "string",
        },
        encoding="cp1252",
        skip_blank_lines=True,
        on_bad_lines="skip",
    )
    df.columns = (
        df.columns
        .str.replace(r"[\r\n]+", " ", regex=True)
        .str.replace(r"\s+", " ", regex=True)
        .str.strip()
    )
    df = df.rename(columns={"Invoice Dat e": "Invoice Date"})
    df = df.dropna(how="all")
    return df


def read_csv_file_with_source(path_or_buffer, src: str) -> pd.DataFrame:
    df = read_csv_file(path_or_buffer).copy()
    df["Source_file_name"] = src
    invoice_col = "Invoice Number"
    df["GIN_Num"] = (
        df[invoice_col].astype(str).str.replace(r"[^0-9]", "", regex=True)
    )
    return df


def aggregate_csv_files(files: Iterable[Tuple[str, str]]) -> pd.DataFrame:
    frames = [read_csv_file_with_source(path, src) for path, src in files]
    combined = pd.concat(frames, ignore_index=True)
    combined["Row_Index"] = range(len(combined))
    return combined


def aggregate_dataframes(dfs_with_source: Iterable[Tuple[pd.DataFrame, str]]) -> pd.DataFrame:
    """Alternative aggregator for dataframes already loaded in memory."""
    frames = []
    for df, src in dfs_with_source:
        df = df.copy()
        df["Source_file_name"] = src
        if "Invoice Number" in df.columns:
            df["GIN_Num"] = (
                df["Invoice Number"].astype(str).str.replace(r"[^0-9]", "", regex=True)
            )
        else:
            df["GIN_Num"] = ""
        frames.append(df)
    combined = pd.concat(frames, ignore_index=True)
    combined["Row_Index"] = range(len(combined))
    return combined


# ---------------------------------------------------------------------
# Column mapping
# ---------------------------------------------------------------------
def get_columns_by_position(df: pd.DataFrame, positions: List[int]) -> List[str]:
    sn_candidates = ["\ufeffS No", "ï»¿S No", "S No", "S.No"]
    sn_col = next((col for col in sn_candidates if col in df.columns), None)

    canonical_cols = [
        "Currency",
        "Business Unit",
        "Unique Invoice ID/Reference",
        "Invoice Number",
        "Invoice Date",
        "Invoice Amount",
        "Vendor Number",
        "Payment ID/Reference",
        "Payment Date",
        "Payment Amount",
        "Source_file_name",
        "GIN_Num",
    ]
    if sn_col is not None:
        canonical_cols = [sn_col] + canonical_cols

    if all(col in df.columns for col in canonical_cols):
        try:
            return [canonical_cols[pos] for pos in positions]
        except IndexError:
            pass

    return [df.columns[pos] for pos in positions]


# ---------------------------------------------------------------------
# Rule application
# ---------------------------------------------------------------------
def _counterpart_ids_for_rule(
    df: pd.DataFrame,
    key_columns: List[str],
    row_id_col: str = "Row_Index",
    eligible_mask: Optional[pd.Series] = None,
) -> pd.Series:
    if eligible_mask is None:
        eligible_mask = pd.Series(True, index=df.index)

    work_df = df.loc[eligible_mask, list(key_columns) + [row_id_col]].copy()
    if work_df.empty:
        return pd.Series("", index=df.index)

    is_duplicate = work_df.duplicated(subset=key_columns, keep=False)
    if not is_duplicate.any():
        return pd.Series("", index=df.index)

    dups_df = work_df.loc[is_duplicate].copy()
    dups_df[row_id_col] = dups_df[row_id_col].astype(str)

    grouped_ids = (
        dups_df.groupby(key_columns)[row_id_col]
        .transform(lambda x: ",".join(x.astype(str)))
    )
    g_str = grouped_ids.fillna("").astype(str)
    s_str = dups_df[row_id_col].fillna("").astype(str)

    def remove_self_ids(group_ids, self_id):
        if pd.isna(group_ids):
            return ""
        group_list = [x for x in str(group_ids).split(",") if x]
        self_id_str = "" if pd.isna(self_id) else str(self_id)
        return ",".join([x for x in group_list if x != self_id_str])

    others = g_str.combine(s_str, remove_self_ids)

    results = pd.Series("", index=df.index)
    results.loc[dups_df.index] = others
    return results


def apply_all_rules(
    df: pd.DataFrame,
    rules: List[dict],
    row_id_col: str = "Row_Index",
    progress_callback: Optional[Callable[[int, int, str], None]] = None,
) -> pd.DataFrame:
    if "Vendor Number" not in df.columns:
        raise KeyError("Expected column 'Vendor Number' not found in DataFrame.")
    if "Invoice Number" not in df.columns:
        raise KeyError("Expected column 'Invoice Number' not found in DataFrame.")

    broken = pd.Series("", index=df.index)
    vendor_norm = _normalize_vendor_series(df["Vendor Number"])
    ers_mask = _ers_exclusion_mask(df)

    total_rules = len(rules)
    for idx, rule in enumerate(rules):
        rule_name = rule["name"]
        key_columns = get_columns_by_position(df, rule["column_positions"])

        if progress_callback:
            progress_callback(idx + 1, total_rules, rule_name)

        excl_for_rule = set(EXCLUDE_ALL_RULES_VENDORS)
        excl_for_rule_norm = {str(x).lstrip("0") for x in excl_for_rule}
        vendor_allowed_mask = ~vendor_norm.isin(excl_for_rule_norm)
        eligible_mask = vendor_allowed_mask & (~ers_mask)

        counterparts = _counterpart_ids_for_rule(df, key_columns, row_id_col=row_id_col, eligible_mask=eligible_mask)
        has_violation = counterparts != ""
        entry = rule_name + ":" + counterparts

        empty_mask = has_violation & (broken == "")
        nonempty_mask = has_violation & (broken != "")
        broken.loc[empty_mask] = entry.loc[empty_mask]
        broken.loc[nonempty_mask] = broken.loc[nonempty_mask] + ";" + entry.loc[nonempty_mask]

    out = df.copy()
    out["broken_rules"] = broken
    return out[out["broken_rules"] != ""].copy()


# ---------------------------------------------------------------------
# Group ID assignment (connected components)
# ---------------------------------------------------------------------
def _to_int_id(value):
    if pd.isna(value):
        return None
    value_str = str(value).strip()
    if value_str == "":
        return None
    try:
        return int(float(value_str))
    except (TypeError, ValueError):
        return None


def add_group_ids(
    violations_df: pd.DataFrame,
    row_id_col: Optional[str] = None,
    broken_rules_col: str = "broken_rules",
    group_col: str = "Group_ID",
) -> pd.DataFrame:
    out = violations_df.copy()
    if out.empty:
        out[group_col] = pd.Series(dtype="Int64")
        return out

    if row_id_col is None:
        if "Row_Index" in out.columns:
            row_id_col = "Row_Index"
        elif "Row_index" in out.columns:
            row_id_col = "Row_index"

    if row_id_col is None or row_id_col not in out.columns or broken_rules_col not in out.columns:
        out[group_col] = pd.Series([pd.NA] * len(out), dtype="Int64")
        return out

    parent: dict = {}

    def make(node):
        if node not in parent:
            parent[node] = node

    def find(node):
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    def union(a, b):
        root_a = find(a)
        root_b = find(b)
        if root_a != root_b:
            parent[root_b] = root_a

    # zip() over the two columns instead of iterrows(): same result, far
    # faster on the full historical dataset.
    for row_id_value, broken_rules_value in zip(out[row_id_col], out[broken_rules_col]):
        current_row_id = _to_int_id(row_id_value)
        if current_row_id is None:
            continue
        make(current_row_id)
        for rule_entry in str(broken_rules_value).split(";"):
            if ":" not in rule_entry:
                continue
            _, counterparts = rule_entry.split(":", 1)
            for token in str(counterparts).split(","):
                match_row_id = _to_int_id(token)
                if match_row_id is None:
                    continue
                make(match_row_id)
                union(current_row_id, match_row_id)

    present_row_ids = []
    for value in out[row_id_col]:
        rid = _to_int_id(value)
        if rid is not None:
            present_row_ids.append(rid)

    unique_present_ids = sorted(set(present_row_ids))
    root_to_members: dict = {}
    for rid in unique_present_ids:
        root = find(rid) if rid in parent else rid
        root_to_members.setdefault(root, []).append(rid)

    ordered_roots = sorted(root_to_members.keys(), key=lambda root: min(root_to_members[root]))
    row_to_group: dict = {}
    for group_number, root in enumerate(ordered_roots, start=1):
        for rid in root_to_members[root]:
            row_to_group[rid] = group_number

    out[group_col] = out[row_id_col].map(lambda v: row_to_group.get(_to_int_id(v), pd.NA)).astype("Int64")
    return out


def add_counterpart_source_details(
    violations_df: pd.DataFrame,
    source_lookup_df: Optional[pd.DataFrame] = None,
    row_id_col: str = "Row_Index",
    lookup_row_id_col: Optional[str] = None,
    broken_rules_col: str = "broken_rules",
    source_col: str = "Source_file_name",
    output_col: str = "broken_rules_with_source",
) -> pd.DataFrame:
    out = violations_df.copy()
    if out.empty:
        out[output_col] = pd.Series(dtype="string")
        return out

    if lookup_row_id_col is None:
        lookup_row_id_col = row_id_col
    if source_lookup_df is None:
        source_lookup_df = out

    required_out_cols = {broken_rules_col}
    required_lookup_cols = {lookup_row_id_col, source_col}
    if not required_out_cols.issubset(out.columns) or not required_lookup_cols.issubset(source_lookup_df.columns):
        out[output_col] = ""
        return out

    row_to_source: dict = {}
    for lookup_value, source_value in zip(source_lookup_df[lookup_row_id_col], source_lookup_df[source_col]):
        lookup_row_id = _to_int_id(lookup_value)
        if lookup_row_id is None:
            continue
        row_to_source[lookup_row_id] = str(source_value)

    def _format_rule_details(value):
        if pd.isna(value):
            return ""
        rules_str = str(value).strip()
        if rules_str == "":
            return ""
        rendered = []
        for rule_entry in rules_str.split(";"):
            if ":" not in rule_entry:
                continue
            rule_name, counterparts = rule_entry.split(":", 1)
            decorated = []
            for token in str(counterparts).split(","):
                cid = _to_int_id(token)
                if cid is None:
                    continue
                source = row_to_source.get(cid, "Unknown")
                decorated.append(f"{cid}@{source}")
            if decorated:
                rendered.append(f"{rule_name}:{','.join(decorated)}")
        return ";".join(rendered)

    out[output_col] = out[broken_rules_col].map(_format_rule_details)
    return out


# ---------------------------------------------------------------------
# Threshold helpers (Rule_6 < $10,000 is auto "Below Threshold")
# ---------------------------------------------------------------------
def rule_trigger_mask(broken_rules_series: pd.Series, rule_name: str) -> pd.Series:
    pattern = rf"(?:^|;){re.escape(rule_name)}:"
    return broken_rules_series.fillna("").astype(str).str.contains(pattern, regex=True)


def invoice_amount_numeric(df: pd.DataFrame) -> pd.Series:
    if "Invoice Amount" not in df.columns:
        return pd.Series(float("nan"), index=df.index, dtype="float64")
    amount_str = (
        df["Invoice Amount"].astype(str).str.replace(",", "", regex=False).str.replace("$", "", regex=False).str.strip()
    )
    return pd.to_numeric(amount_str, errors="coerce")


def rule6_below_threshold_mask(df: pd.DataFrame) -> pd.Series:
    if "broken_rules" not in df.columns:
        return pd.Series(False, index=df.index)
    r6_mask = rule_trigger_mask(df["broken_rules"], RULE6_NAME)
    amt = invoice_amount_numeric(df).fillna(float("inf"))
    return r6_mask & (amt < RULE6_THRESHOLD).fillna(False)
