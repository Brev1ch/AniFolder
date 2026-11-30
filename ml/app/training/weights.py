"""Веса ALS: вес статуса × поправка за оценку × необязательное затухание.

Нулевые веса исключаются из обучения, но полная история сохраняется для
исключения просмотренного. Параметры рабочего pipeline задаются в train.py;
значения по умолчанию здесь используются также в офлайн-экспериментах.
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np
import pandas as pd

DEFAULT_STATUS_WEIGHTS: dict[str, float] = {
    "completed": 1.0,
    "watching": 1.0,
    "on_hold": 0.5,
    "planned": 0.5,
    "dropped": 0.0,
}


def score_adjustment(
    df: pd.DataFrame,
    coef: float = 0.2,
    min_score: int = 5,
    min_user_scores: int = 5,
    clip: tuple[float, float] = (0.5, 1.5),
) -> np.ndarray:
    """Поправка за оценку для каждой записи.

    - нет оценки → 1;
    - оценка ниже min_score → 0;
    - иначе 1 + coef × (оценка − личное среднее), ограничено clip.

    Среднее учитывает и низкие оценки. При числе оценок меньше min_user_scores
    используется общее среднее по df. Для оценки качества передавайте только train.
    """
    if coef < 0:
        raise ValueError("coef должен быть неотрицательным")
    low, high = clip
    if not 0 < low <= 1 <= high:
        raise ValueError("clip должен быть (low, high) с 0 < low <= 1 <= high")

    score = df["score"].astype("Float64").to_numpy(dtype=float, na_value=np.nan)
    if np.isnan(score).all():
        return np.ones(len(df))
    by_user = pd.Series(score, index=df.index).groupby(df["user_id"])
    user_mean = by_user.transform("mean").to_numpy()
    user_count = by_user.transform("count").to_numpy()
    reference = np.where(user_count >= min_user_scores, user_mean, np.nanmean(score))

    adjustment = np.clip(1 + coef * (score - reference), low, high)
    adjustment = np.where(np.isnan(score), 1.0, adjustment)
    # сравнение с NaN даёт False, так что записи без оценки здесь не обнулятся
    return np.where(score < min_score, 0.0, adjustment)


def recency_decay(
    updated_at: pd.Series,
    half_life_days: float,
    now: pd.Timestamp | None = None,
    floor: float = 0.25,
) -> np.ndarray:
    """Множитель давности: 0.5 ** (возраст в днях / half_life_days), не меньше floor.

    now по умолчанию равен самой поздней дате. Записи без updated_at получают floor.
    """
    if half_life_days <= 0:
        raise ValueError("half_life_days должен быть положительным")
    if not 0 < floor <= 1:
        raise ValueError("floor должен быть в (0, 1]")
    if now is None:
        now = updated_at.max()
    age_days = ((now - updated_at).dt.total_seconds() / 86400).clip(lower=0)
    decay = 0.5 ** (age_days.to_numpy(dtype=float, na_value=np.nan) / half_life_days)
    return np.where(np.isnan(decay), floor, np.maximum(decay, floor))


def interaction_weights(
    df: pd.DataFrame,
    status_weights: Mapping[str, float] = DEFAULT_STATUS_WEIGHTS,
    score_coef: float = 0.2,
    min_score: int = 5,
    min_user_scores: int = 5,
    clip: tuple[float, float] = (0.5, 1.5),
    half_life_days: float | None = None,
    now: pd.Timestamp | None = None,
    decay_floor: float = 0.25,
) -> pd.Series:
    """Вес каждой записи df (индекс тот же). Параметры — для сравнения вариантов на ALS."""
    if any(weight < 0 for weight in status_weights.values()):
        raise ValueError("веса статусов должны быть неотрицательными")
    status = df["status"].map(status_weights)
    unknown = status.isna()
    if unknown.any():
        raise ValueError(f"нет веса для статусов: {sorted(df.loc[unknown, 'status'].astype(str).unique())}")

    weight = status.to_numpy(dtype=float) * score_adjustment(df, score_coef, min_score, min_user_scores, clip)
    if half_life_days is not None:
        weight *= recency_decay(df["updated_at"], half_life_days, now, decay_floor)
    return pd.Series(weight, index=df.index, name="weight")


def weighted_interactions(df: pd.DataFrame, **params) -> pd.DataFrame:
    """Записи для обучения: df с колонкой weight, без записей с весом 0."""
    out = df.assign(weight=interaction_weights(df, **params))
    return out[out["weight"] > 0].reset_index(drop=True)
