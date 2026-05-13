"""Synthetic ETL example — test fixture (no real business content)."""

import logging

import pandas as pd

THRESHOLD = 10
LABEL = "example"
_PRIVATE = "ne_devrait_pas_apparaitre"


def load_source() -> pd.DataFrame:
    """Charge la table source depuis un CSV."""
    return pd.read_csv("input.csv")


def transform(df: pd.DataFrame, factor: int) -> pd.DataFrame:
    """Applique une transformation simple."""
    return df.assign(scaled=df["value"] * factor)


def save_output(df: pd.DataFrame) -> None:
    """Écrit le DataFrame transformé."""
    df.to_parquet("output.parquet")


class Pipeline:
    """Pipeline ETL minimal."""

    def run(self) -> None:
        """Exécute le pipeline complet."""
        df = load_source()
        df = transform(df, THRESHOLD)
        save_output(df)
