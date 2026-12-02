"""Candidate models. Every model exposes fit(X, y) / predict_proba(X) -> p(y=1) and explain()."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler


class EventRate:
    """Historical event-rate baseline: predicts the training base rate."""

    name = "event_rate"

    def fit(self, X: pd.DataFrame, y: np.ndarray) -> EventRate:
        self.p_ = float(np.mean(y))
        return self

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        return np.full(len(X), self.p_)

    def explain(self, X: pd.DataFrame) -> pd.DataFrame | None:
        return None


@dataclass
class Logit:
    """Logistic regression on standardised features (scaler fitted on the training window only).

    With a single yield-curve feature and weak regularisation this is the Estrella-Mishkin style
    baseline (logit rather than probit; the two are near-identical in practice).
    """

    features: list[str]
    C: float = 1.0
    name: str = "logistic"
    model: object = field(default=None, repr=False)

    def fit(self, X: pd.DataFrame, y: np.ndarray) -> Logit:
        self.model = make_pipeline(StandardScaler(), LogisticRegression(C=self.C, max_iter=2000))
        self.model.fit(X[self.features].to_numpy(), y)
        return self

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        return self.model.predict_proba(X[self.features].to_numpy())[:, 1]

    def coefficients(self) -> pd.Series:
        lr = self.model[-1]
        return pd.Series(lr.coef_[0], index=self.features)

    def explain(self, X: pd.DataFrame) -> pd.DataFrame:
        """Per-row contribution to the log-odds: coef * standardised value (intercept excluded)."""
        z = self.model[0].transform(X[self.features].to_numpy())
        return pd.DataFrame(z * self.model[-1].coef_[0], columns=self.features, index=X.index)


@dataclass
class GBM:
    """Shallow LightGBM classifier; SHAP values via LightGBM's exact TreeSHAP (pred_contrib)."""

    features: list[str]
    params: dict
    name: str = "lightgbm"
    model: object = field(default=None, repr=False)

    def fit(self, X: pd.DataFrame, y: np.ndarray) -> GBM:
        import lightgbm as lgb

        self.model = lgb.LGBMClassifier(**self.params)
        self.model.fit(X[self.features], y)
        return self

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        return self.model.predict_proba(X[self.features])[:, 1]

    def explain(self, X: pd.DataFrame) -> pd.DataFrame:
        contrib = self.model.predict_proba(X[self.features], pred_contrib=True)
        return pd.DataFrame(contrib[:, :-1], columns=self.features, index=X.index)  # last column = expected value


def lightgbm_available() -> bool:
    try:
        import lightgbm  # noqa: F401
    except ImportError:
        return False
    return True
