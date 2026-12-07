"""Các mô hình phân tích chuỗi thời gian cổ điển, Hệ Xám (GM(1,1), RL-FGM, GRA) & Fourier Ridge."""

from __future__ import annotations

import warnings
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy.linalg import solve_triangular, toeplitz
from scipy.special import gamma
from sklearn.ensemble import HistGradientBoostingRegressor
from statsmodels.tsa.forecasting.theta import ThetaModel
from statsmodels.tsa.holtwinters import ExponentialSmoothing
from statsmodels.tsa.statespace.sarimax import SARIMAX
from statsmodels.tsa.statespace.structural import UnobservedComponents

warnings.filterwarnings("ignore")

FORECAST_LOG_PATH = Path(__file__).resolve().parent.parent / "data" / "forecast_log.csv"

TARGET_CONFIG = {
    "de_2so": {
        "label": "2 số cuối Giải Đặc Biệt (Đề: 00–99)",
        "min_val": 0,
        "max_val": 99,
        "is_int": True,
    },
    "dau_de": {
        "label": "Chữ số Đầu Giải Đặc Biệt (0–9)",
        "min_val": 0,
        "max_val": 9,
        "is_int": True,
    },
    "duoi_de": {
        "label": "Chữ số Đuôi Giải Đặc Biệt (0–9)",
        "min_val": 0,
        "max_val": 9,
        "is_int": True,
    },
    "tong_de": {
        "label": "Tổng 2 số cuối Giải Đặc Biệt (0–18)",
        "min_val": 0,
        "max_val": 18,
        "is_int": True,
    },
    "loto_mean": {
        "label": "Trung bình cộng 27 giải Loto (0–99)",
        "min_val": 0,
        "max_val": 99,
        "is_int": False,
    },
    "even_count": {
        "label": "Số lượng Loto Chẵn trong ngày (0–27)",
        "min_val": 0,
        "max_val": 27,
        "is_int": True,
    },
    "high_count": {
        "label": "Số lượng Loto Tài >= 50 trong ngày (0–27)",
        "min_val": 0,
        "max_val": 27,
        "is_int": True,
    },
}


def _prepare_series(df: pd.DataFrame, target_col: str) -> pd.Series:
    """Chuẩn hóa chuỗi thời gian theo tần suất ngày (fill missing nếu có ngày nghỉ lễ)."""
    s = df.set_index("date")[target_col].astype(float).sort_index()
    full_idx = pd.date_range(start=s.index.min(), end=s.index.max(), freq="D")
    s = s.reindex(full_idx).interpolate(method="linear").bfill().ffill()
    return s


def _clip_series(values: np.ndarray, target_col: str) -> np.ndarray:
    cfg = TARGET_CONFIG[target_col]
    return np.clip(values, cfg["min_val"], cfg["max_val"])


def forecast_arima(series: pd.Series, horizon: int, target_col: str) -> Tuple[np.ndarray, np.ndarray, np.ndarray, str]:
    """Dự báo bằng ARIMA/SARIMA chọn bậc tối ưu theo AIC."""
    candidates = [
        ((1, 0, 1), (0, 0, 0, 0)),
        ((2, 0, 1), (0, 0, 0, 0)),
        ((1, 1, 1), (0, 0, 0, 0)),
        ((1, 0, 1), (1, 0, 1, 7)),
        ((2, 0, 2), (0, 0, 0, 0)),
    ]
    best_aic = float("inf")
    best_fit = None
    best_desc = "ARIMA(1,0,1)"

    for order, seasonal_order in candidates:
        try:
            model = SARIMAX(
                series,
                order=order,
                seasonal_order=seasonal_order,
                enforce_stationarity=False,
                enforce_invertibility=False,
            )
            fit = model.fit(disp=False, maxiter=100)
            if fit.aic < best_aic:
                best_aic = fit.aic
                best_fit = fit
                if seasonal_order[3] > 0:
                    best_desc = f"SARIMA{order}x{seasonal_order}"
                else:
                    best_desc = f"ARIMA{order}"
        except Exception:
            continue

    if best_fit is None:
        mean_val = np.full(horizon, series.mean())
        std_val = series.std()
        return (
            _clip_series(mean_val, target_col),
            _clip_series(mean_val - 1.28 * std_val, target_col),
            _clip_series(mean_val + 1.28 * std_val, target_col),
            "Mean Fallback",
        )

    fc = best_fit.get_forecast(steps=horizon)
    pred = fc.predicted_mean.to_numpy()
    ci = fc.conf_int(alpha=0.20).to_numpy()
    return (
        _clip_series(pred, target_col),
        _clip_series(ci[:, 0], target_col),
        _clip_series(ci[:, 1], target_col),
        best_desc,
    )


def forecast_holt_winters(series: pd.Series, horizon: int, target_col: str) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Dự báo bằng Exponential Smoothing (Holt-Winters chu kỳ 7 ngày)."""
    try:
        use_seasonal = len(series) >= 21
        model = ExponentialSmoothing(
            series,
            trend="add",
            damped_trend=True,
            seasonal="add" if use_seasonal else None,
            seasonal_periods=7 if use_seasonal else None,
        )
        fit = model.fit(optimized=True)
        pred = fit.forecast(horizon).to_numpy()
        resid_std = float(np.std(fit.resid)) if len(fit.resid) > 0 else float(series.std())
    except Exception:
        pred = np.full(horizon, series.ewm(span=14).mean().iloc[-1])
        resid_std = float(series.std())

    steps = np.arange(1, horizon + 1)
    margin = 1.28 * resid_std * np.sqrt(1 + 0.04 * steps)
    return (
        _clip_series(pred, target_col),
        _clip_series(pred - margin, target_col),
        _clip_series(pred + margin, target_col),
    )


def forecast_theta_seasonal(series: pd.Series, horizon: int, target_col: str) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Dự báo bằng Theta Model kết hợp thành phần mùa vụ tuần."""
    try:
        model = ThetaModel(series, period=7 if len(series) >= 21 else 1, deseasonalize=len(series) >= 21)
        fit = model.fit()
        pred = fit.forecast(horizon).to_numpy()
        pi = fit.prediction_intervals(horizon, alpha=0.20)
        lower = pi["lower"].to_numpy()
        upper = pi["upper"].to_numpy()
    except Exception:
        pred = np.full(horizon, series.rolling(14, min_periods=1).mean().iloc[-1])
        std_val = float(series.std())
        lower = pred - 1.28 * std_val
        upper = pred + 1.28 * std_val

    return (
        _clip_series(pred, target_col),
        _clip_series(lower, target_col),
        _clip_series(upper, target_col),
    )


def forecast_grey_gm11(
    series: pd.Series, horizon: int, target_col: str, window: int = 21
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Mô hình Hệ Xám GM(1,1) trên cửa sổ trượt gần nhất."""
    vals = series.to_numpy(dtype=float)[-min(window, len(series)) :]
    n = len(vals)
    if n < 5:
        mean_val = np.full(horizon, float(np.mean(vals)))
        std_val = float(np.std(vals))
        return (
            _clip_series(mean_val, target_col),
            _clip_series(mean_val - 1.28 * std_val, target_col),
            _clip_series(mean_val + 1.28 * std_val, target_col),
        )

    shift = abs(float(np.min(vals))) + 20.0
    x0 = vals + shift
    x1 = np.cumsum(x0)

    z1 = 0.5 * x1[1:] + 0.5 * x1[:-1]
    B = np.column_stack([-z1, np.ones(n - 1)])
    Y = x0[1:]

    try:
        params, _, _, _ = np.linalg.lstsq(B, Y, rcond=None)
        a, b = float(params[0]), float(params[1])
    except Exception:
        a, b = 0.0, float(np.mean(x0))

    a = float(np.clip(a, -0.08, 0.08))
    if abs(a) < 1e-6:
        in_sample_x0 = np.full(n, float(np.mean(x0)))
        fut_x0 = np.full(horizon, float(np.mean(x0)))
    else:
        ratio = b / a
        k_all = np.arange(0, n + horizon, dtype=float)
        x1_hat = (x0[0] - ratio) * np.exp(-a * k_all) + ratio
        x0_hat = np.empty_like(x1_hat)
        x0_hat[0] = x0[0]
        x0_hat[1:] = np.diff(x1_hat)
        in_sample_x0 = x0_hat[:n]
        fut_x0 = x0_hat[n:]

    pred = fut_x0 - shift
    resid = vals - (in_sample_x0 - shift)
    resid_std = float(np.std(resid)) if len(resid) > 1 else float(series.std())
    steps = np.arange(1, horizon + 1)
    margin = 1.28 * resid_std * np.sqrt(1 + 0.03 * steps)

    return (
        _clip_series(pred, target_col),
        _clip_series(pred - margin, target_col),
        _clip_series(pred + margin, target_col),
    )


def _rl_matrix(length: int, order: float) -> np.ndarray:
    """Ma trận tích lũy phân số Riemann-Liouville (RL-FGM, Xu et al. 2026 / python-GreyTheory)."""
    if order == 0:
        return np.eye(length)
    j = np.arange(1, length + 1, dtype=float)
    weights = np.empty(length)
    weights[0] = 1.0 / gamma(order + 1.0)
    weights[1:] = j[1:] ** order * (-np.expm1(order * np.log1p(-1.0 / j[1:]))) / gamma(order + 1.0)
    return toeplitz(weights, np.r_[weights[0], np.zeros(length - 1)])


def _fit_rl_fgm_fixed(vals_pos: np.ndarray, order: float) -> Tuple[float, float, float]:
    """Khớp RL-FGM với bậc phân số `order` cố định."""
    rl_mat = _rl_matrix(len(vals_pos), order)
    acc = rl_mat @ vals_pos
    deriv = np.diff(acc)
    bg = 0.5 * (acc[1:] + acc[:-1])
    design = np.column_stack([-bg, np.ones(len(bg))])
    coeffs, _, _, _ = np.linalg.lstsq(design, deriv, rcond=None)
    a = float(np.clip(coeffs[0], -0.08, 0.08))
    b = float(coeffs[1])
    return float(acc[0]), a, b


def _predict_rl_fgm_fixed(initial: float, a: float, b: float, total_len: int, order: float) -> np.ndarray:
    t = np.arange(total_len, dtype=float)
    if abs(a) < 1e-8:
        factor = t * (1.0 - a * t / 2.0 + (a * t) ** 2 / 6.0)
    else:
        factor = -np.expm1(-a * t) / a
    acc_hat = initial + (b - a * initial) * factor
    rl_mat = _rl_matrix(total_len, order)
    return solve_triangular(rl_mat, acc_hat, lower=True)


def forecast_rl_fgm(
    series: pd.Series,
    horizon: int,
    target_col: str,
    window: int = 28,
    orders: Tuple[float, ...] = (0.25, 0.5, 0.75, 1.0, 1.25),
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, float]:
    """
    Riemann-Liouville Fractional-Order Grey Model (RL-FGM):
    Tự động chọn bậc tích lũy phân số tối ưu trên tập validation nội bộ.
    """
    vals = series.to_numpy(dtype=float)[-min(window, len(series)) :]
    n = len(vals)
    if n < 8:
        p, lo, hi = forecast_grey_gm11(series, horizon, target_col)
        return p, lo, hi, 1.0

    shift = abs(float(np.min(vals))) + 20.0
    vals_pos = vals + shift
    holdout = min(5, max(2, n // 5))
    train_pos = vals_pos[:-holdout]
    val_actual = vals[-holdout:]

    best_order = 1.0
    best_rmse = float("inf")
    for ord_cand in orders:
        try:
            init_v, a_v, b_v = _fit_rl_fgm_fixed(train_pos, ord_cand)
            pred_all = _predict_rl_fgm_fixed(init_v, a_v, b_v, n, ord_cand) - shift
            if not np.isfinite(pred_all).all():
                continue
            rmse = float(np.sqrt(np.mean((pred_all[-holdout:] - val_actual) ** 2)))
            if rmse < best_rmse:
                best_rmse = rmse
                best_order = ord_cand
        except Exception:
            continue

    try:
        init_f, a_f, b_f = _fit_rl_fgm_fixed(vals_pos, best_order)
        full_hat = _predict_rl_fgm_fixed(init_f, a_f, b_f, n + horizon, best_order) - shift
        if not np.isfinite(full_hat).all():
            raise ValueError("non-finite RL-FGM output")
        in_sample = full_hat[:n]
        resid_seq = vals - in_sample
        pred = full_hat[n:] + _markov_residual_correction(resid_seq, horizon, damping=0.30)
        resid_std = float(np.std(resid_seq))
    except Exception:
        p, lo, hi = forecast_grey_gm11(series, horizon, target_col)
        return p, lo, hi, 1.0

    steps = np.arange(1, horizon + 1)
    margin = 1.28 * resid_std * np.sqrt(1.0 + 0.03 * steps)
    return (
        _clip_series(pred, target_col),
        _clip_series(pred - margin, target_col),
        _clip_series(pred + margin, target_col),
        best_order,
    )


def _fourier_design_matrix(t: np.ndarray, periods: Tuple[int, ...] = (7, 14, 30)) -> np.ndarray:
    cols = [np.ones_like(t, dtype=float), t / max(float(np.max(t)), 1.0)]
    for p in periods:
        cols.append(np.sin(2.0 * np.pi * t / p))
        cols.append(np.cos(2.0 * np.pi * t / p))
    return np.column_stack(cols)


def forecast_fourier_ridge(
    series: pd.Series, horizon: int, target_col: str, alpha: float = 5.0
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Hồi quy Ridge trên cơ sở sóng điều hòa Fourier (chu kỳ 7, 14, 30 ngày) + xu hướng."""
    y = series.to_numpy(dtype=float)
    n = len(y)
    t_train = np.arange(n, dtype=float)
    X_train = _fourier_design_matrix(t_train)

    reg = alpha * np.eye(X_train.shape[1])
    reg[0, 0] = 0.0
    w = np.linalg.solve(X_train.T @ X_train + reg, X_train.T @ y)

    y_fit = X_train @ w
    resid_std = float(np.std(y - y_fit)) if n > 2 else float(series.std())

    t_fut = np.arange(n, n + horizon, dtype=float)
    X_fut = _fourier_design_matrix(t_fut)
    pred = X_fut @ w

    steps = np.arange(1, horizon + 1)
    margin = 1.28 * resid_std * np.sqrt(1 + 0.02 * steps)
    return (
        _clip_series(pred, target_col),
        _clip_series(pred - margin, target_col),
        _clip_series(pred + margin, target_col),
    )


def _markov_residual_correction(residuals: np.ndarray, horizon: int, damping: float = 0.35) -> np.ndarray:
    """Hiệu chỉnh phần dư bằng Chuỗi Markov 3 trạng thái (Thấp / Trung bình / Cao)."""
    if len(residuals) < 10 or float(np.std(residuals)) < 1e-6:
        return np.zeros(horizon)
    q33, q67 = np.quantile(residuals, [0.33, 0.67])
    states = np.where(residuals <= q33, 0, np.where(residuals <= q67, 1, 2))
    means = np.array([
        float(np.mean(residuals[states == s])) if np.any(states == s) else 0.0
        for s in range(3)
    ])
    P = np.ones((3, 3), dtype=float) * 0.1  # Laplace smoothing
    for i in range(len(states) - 1):
        P[states[i], states[i + 1]] += 1.0
    P = P / P.sum(axis=1, keepdims=True)

    v = np.zeros(3, dtype=float)
    v[states[-1]] = 1.0
    corr = np.zeros(horizon, dtype=float)
    for k in range(horizon):
        v = v @ P
        corr[k] = damping * float(v @ means)
    return corr


def forecast_kalman_ucm(
    series: pd.Series, horizon: int, target_col: str
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Mô hình Không gian Trạng thái Kalman Filter (Unobserved Components: Local Level + Seasonal 7d)."""
    try:
        use_seasonal = len(series) >= 28
        model = UnobservedComponents(
            series,
            level="local level",
            seasonal=7 if use_seasonal else None,
        )
        fit = model.fit(disp=False, maxiter=100)
        fc = fit.get_forecast(steps=horizon)
        pred = fc.predicted_mean.to_numpy()
        ci = fc.conf_int(alpha=0.20).to_numpy()
        return (
            _clip_series(pred, target_col),
            _clip_series(ci[:, 0], target_col),
            _clip_series(ci[:, 1], target_col),
        )
    except Exception:
        ewm = np.full(horizon, float(series.ewm(span=10).mean().iloc[-1]))
        std_val = float(series.std())
        return (
            _clip_series(ewm, target_col),
            _clip_series(ewm - 1.28 * std_val, target_col),
            _clip_series(ewm + 1.28 * std_val, target_col),
        )


def forecast_huber_robust(
    series: pd.Series, horizon: int, target_col: str
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Hồi quy Kháng nhiễu Ngoại lai (Huber Robust RLM) trên sóng Fourier 7/14 ngày + xu hướng."""
    y = series.to_numpy(dtype=float)
    n = len(y)
    t_train = np.arange(n, dtype=float)
    X_train = _fourier_design_matrix(t_train, periods=(7, 14))
    t_fut = np.arange(n, n + horizon, dtype=float)
    X_fut = _fourier_design_matrix(t_fut, periods=(7, 14))

    try:
        rlm = sm.RLM(y, X_train, M=sm.robust.norms.HuberT()).fit(maxiter=80)
        pred = rlm.predict(X_fut)
        resid_std = float(np.median(np.abs(y - rlm.fittedvalues)) * 1.4826)  # MAD scale
        if resid_std < 1e-6:
            resid_std = float(np.std(y))
    except Exception:
        pred = np.full(horizon, float(np.median(y[-min(30, n) :])))
        resid_std = float(np.std(y))

    steps = np.arange(1, horizon + 1)
    margin = 1.28 * resid_std * np.sqrt(1.0 + 0.02 * steps)
    return (
        _clip_series(pred, target_col),
        _clip_series(pred - margin, target_col),
        _clip_series(pred + margin, target_col),
    )


def _ssa_denoise_and_lrf(y: np.ndarray, window_len: int = 21, rank: int = 5) -> Tuple[np.ndarray, np.ndarray]:
    """
    Singular Spectrum Analysis (SSA):
    1) Tạo ma trận quỹ đạo Hankel (L x K)
    2) SVD giữ `rank` thành phần chính -> Diagonal Averaging (chuỗi sạch)
    3) Tính vector truy hồi tuyến tính LRF (Linear Recurrent Formula) để dự báo.
    """
    n = len(y)
    L = min(window_len, max(4, n // 3))
    K = n - L + 1
    mean_y = float(np.mean(y))
    yc = y - mean_y

    X = np.column_stack([yc[i : i + L] for i in range(K)])
    U, S, Vt = np.linalg.svd(X, full_matrices=False)
    r = min(rank, len(S))
    Xr = (U[:, :r] * S[:r]) @ Vt[:r, :]

    # Diagonal Averaging (Hankelization)
    recon = np.zeros(n, dtype=float)
    counts = np.zeros(n, dtype=float)
    for row_i in range(L):
        for col_j in range(K):
            recon[row_i + col_j] += Xr[row_i, col_j]
            counts[row_i + col_j] += 1.0
    denoised = recon / np.maximum(counts, 1.0) + mean_y

    # Linear Recurrent Formula (LRF)
    Ur = U[:, :r]
    pi = Ur[-1, :]
    nu2 = float(np.sum(pi**2))
    if nu2 >= 0.98:
        lrf = np.zeros(L - 1, dtype=float)
    else:
        lrf = (Ur[:-1, :] @ pi) / (1.0 - nu2)
    return denoised, lrf


def forecast_ssa_caterpillar(
    series: pd.Series, horizon: int, target_col: str
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Dự báo bằng Phân tích Phổ Kỳ Dị (Singular Spectrum Analysis - Caterpillar LRF)."""
    y = series.to_numpy(dtype=float)
    n = len(y)
    if n < 15:
        m = np.full(horizon, float(np.mean(y)))
        s = float(np.std(y))
        return _clip_series(m, target_col), _clip_series(m - 1.28 * s, target_col), _clip_series(m + 1.28 * s, target_col)

    try:
        denoised, lrf = _ssa_denoise_and_lrf(y, window_len=21, rank=5)
        mean_y = float(np.mean(y))
        buf = list(denoised - mean_y)
        L_minus_1 = len(lrf)
        preds = []
        for _ in range(horizon):
            nxt = float(np.dot(lrf, buf[-L_minus_1:])) if L_minus_1 > 0 else 0.0
            nxt = float(np.clip(nxt, -2.5 * np.std(y), 2.5 * np.std(y)))
            preds.append(nxt + mean_y)
            buf.append(nxt)
        pred = np.array(preds, dtype=float)
        resid_std = float(np.std(y - denoised))
    except Exception:
        pred = np.full(horizon, float(np.mean(y)))
        resid_std = float(np.std(y))

    steps = np.arange(1, horizon + 1)
    margin = 1.28 * resid_std * np.sqrt(1.0 + 0.02 * steps)
    return (
        _clip_series(pred, target_col),
        _clip_series(pred - margin, target_col),
        _clip_series(pred + margin, target_col),
    )


def _build_ml_features(vals: np.ndarray, idx_dates: pd.DatetimeIndex) -> np.ndarray:
    """Tạo ma trận đặc trưng tự hồi quy đa khung + lịch (sin/cos tuần & tháng)."""
    n = len(vals)
    feats = []
    for i in range(14, n):
        w = vals[i - 14 : i]
        dt = idx_dates[i]
        dow = dt.dayofweek
        dom = dt.day
        feats.append(
            [
                vals[i - 1],
                vals[i - 2],
                vals[i - 3],
                vals[i - 7],
                vals[i - 14],
                float(np.mean(w[-7:])),
                float(np.mean(w)),
                float(np.std(w)),
                float(np.sin(2.0 * np.pi * dow / 7.0)),
                float(np.cos(2.0 * np.pi * dow / 7.0)),
                float(np.sin(2.0 * np.pi * dom / 30.4)),
                float(np.cos(2.0 * np.pi * dom / 30.4)),
            ]
        )
    return np.array(feats, dtype=float)


def forecast_ssa_hgbt(
    series: pd.Series, horizon: int, target_col: str
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    SSA-Denoised HistGradientBoostingRegressor:
    1) Lọc nhiễu chuỗi bằng SSA (SVD)
    2) Tạo đặc trưng trễ & mùa vụ
    3) Huấn luyện HistGradientBoosting (loss='squared_error', L2 regularization)
    """
    y = series.to_numpy(dtype=float)
    n = len(y)
    if n < 35:
        m = np.full(horizon, float(np.mean(y)))
        s = float(np.std(y))
        return _clip_series(m, target_col), _clip_series(m - 1.28 * s, target_col), _clip_series(m + 1.28 * s, target_col)

    try:
        denoised, _ = _ssa_denoise_and_lrf(y, window_len=21, rank=6)
        X_train = _build_ml_features(denoised, series.index)
        y_train = y[14:]

        reg = HistGradientBoostingRegressor(
            max_iter=70,
            max_depth=3,
            learning_rate=0.05,
            min_samples_leaf=8,
            l2_regularization=3.0,
            random_state=42,
        )
        reg.fit(X_train, y_train)
        resid_std = float(np.std(y_train - reg.predict(X_train)))

        # Dự báo đệ quy `horizon` bước
        buf = list(denoised)
        last_dt = series.index.max()
        preds = []
        for k in range(1, horizon + 1):
            fut_dt = last_dt + pd.Timedelta(days=k)
            w = np.array(buf[-14:], dtype=float)
            x_row = np.array(
                [[
                    buf[-1],
                    buf[-2],
                    buf[-3],
                    buf[-7],
                    buf[-14],
                    float(np.mean(w[-7:])),
                    float(np.mean(w)),
                    float(np.std(w)),
                    float(np.sin(2.0 * np.pi * fut_dt.dayofweek / 7.0)),
                    float(np.cos(2.0 * np.pi * fut_dt.dayofweek / 7.0)),
                    float(np.sin(2.0 * np.pi * fut_dt.day / 30.4)),
                    float(np.cos(2.0 * np.pi * fut_dt.day / 30.4)),
                ]],
                dtype=float,
            )
            p_k = float(reg.predict(x_row)[0])
            preds.append(p_k)
            # Cập nhật mượt vào buffer để tránh trôi đệ quy
            buf.append(0.35 * p_k + 0.65 * float(np.mean(w[-7:])))

        pred = np.array(preds, dtype=float)
    except Exception:
        pred = np.full(horizon, float(np.mean(y)))
        resid_std = float(np.std(y))

    steps = np.arange(1, horizon + 1)
    margin = 1.28 * resid_std * np.sqrt(1.0 + 0.02 * steps)
    return (
        _clip_series(pred, target_col),
        _clip_series(pred - margin, target_col),
        _clip_series(pred + margin, target_col),
    )


def _compute_inverse_rmse_weights(series: pd.Series, target_col: str) -> Tuple[Dict[str, float], float]:
    """
    Tính trọng số tối ưu theo nghịch đảo RMSE^2 qua Walk-Forward 2 cửa sổ kiểm định,
    đồng thời tính Conformal Prediction Quantile 80% thực nghiệm từ phần dư Walk-Forward.
    """
    keys = [
        "arima", "holt_winters", "theta", "grey_gm11", "rl_fgm",
        "fourier_ridge", "kalman_ucm", "huber_robust", "ssa_caterpillar", "ssa_hgbt",
    ]
    val_days = min(8, max(5, len(series) // 12))
    fallback_q80 = float(np.quantile(np.abs(series - series.mean()), 0.80))
    if len(series) <= val_days * 2 + 25:
        return {k: 1.0 / len(keys) for k in keys}, fallback_q80

    rmse_acc = {k: [] for k in keys}
    fold_pred_list = []
    fold_actual_list = []

    for fold_end in (len(series), len(series) - val_days):
        sub = series.iloc[:fold_end]
        train = sub.iloc[:-val_days]
        actual = sub.iloc[-val_days:].to_numpy()

        p_ar, _, _, _ = forecast_arima(train, val_days, target_col)
        p_hw, _, _ = forecast_holt_winters(train, val_days, target_col)
        p_th, _, _ = forecast_theta_seasonal(train, val_days, target_col)
        p_gm, _, _ = forecast_grey_gm11(train, val_days, target_col)
        p_rl, _, _, _ = forecast_rl_fgm(train, val_days, target_col)
        p_fr, _, _ = forecast_fourier_ridge(train, val_days, target_col)
        p_km, _, _ = forecast_kalman_ucm(train, val_days, target_col)
        p_hb, _, _ = forecast_huber_robust(train, val_days, target_col)
        p_ss, _, _ = forecast_ssa_caterpillar(train, val_days, target_col)
        p_hg, _, _ = forecast_ssa_hgbt(train, val_days, target_col)

        fold_preds = {
            "arima": p_ar,
            "holt_winters": p_hw,
            "theta": p_th,
            "grey_gm11": p_gm,
            "rl_fgm": p_rl,
            "fourier_ridge": p_fr,
            "kalman_ucm": p_km,
            "huber_robust": p_hb,
            "ssa_caterpillar": p_ss,
            "ssa_hgbt": p_hg,
        }
        fold_pred_list.append(fold_preds)
        fold_actual_list.append(actual)
        for k, p in fold_preds.items():
            rmse_acc[k].append(float(np.sqrt(np.mean((actual - p) ** 2))))

    mean_rmses = np.array([float(np.mean(rmse_acc[k])) for k in keys])
    # Top-K Pruning: chỉ giữ Top 5 mô hình có RMSE thấp nhất trên Walk-Forward để tránh mô hình nhiễu kéo tụt Ensemble
    top_k_idx = np.argsort(mean_rmses)[:5]
    inv_weights = np.zeros(len(keys), dtype=float)
    inv_weights[top_k_idx] = 1.0 / (np.maximum(mean_rmses[top_k_idx], 1e-3) ** 3)
    norm_w = inv_weights / np.sum(inv_weights)
    weights = {k: float(norm_w[i]) for i, k in enumerate(keys)}

    # Tính Conformal Quantile 80% trên phần dư tổ hợp của 2 fold
    abs_resids = []
    for f_preds, f_act in zip(fold_pred_list, fold_actual_list):
        ens_f = sum(weights[k] * f_preds[k] for k in keys)
        abs_resids.extend(np.abs(f_act - ens_f).tolist())
    conformal_q80 = float(np.quantile(abs_resids, 0.80)) if abs_resids else fallback_q80
    return weights, conformal_q80


def run_forecast(
    df: pd.DataFrame,
    target_col: str,
    horizon: int = 14,
    model_choice: str = "ensemble",
) -> Tuple[pd.DataFrame, Dict]:
    """Chạy dự báo cho `horizon` ngày tiếp theo và trả về DataFrame + metadata."""
    series = _prepare_series(df, target_col)
    last_date = series.index.max()
    future_dates = pd.date_range(start=last_date + pd.Timedelta(days=1), periods=horizon, freq="D")

    arima_pred, arima_lo, arima_hi, arima_desc = forecast_arima(series, horizon, target_col)
    hw_pred, hw_lo, hw_hi = forecast_holt_winters(series, horizon, target_col)
    th_pred, th_lo, th_hi = forecast_theta_seasonal(series, horizon, target_col)
    gm_pred, gm_lo, gm_hi = forecast_grey_gm11(series, horizon, target_col)
    rl_pred, rl_lo, rl_hi, rl_order = forecast_rl_fgm(series, horizon, target_col)
    fr_pred, fr_lo, fr_hi = forecast_fourier_ridge(series, horizon, target_col)
    km_pred, km_lo, km_hi = forecast_kalman_ucm(series, horizon, target_col)
    hb_pred, hb_lo, hb_hi = forecast_huber_robust(series, horizon, target_col)
    ss_pred, ss_lo, ss_hi = forecast_ssa_caterpillar(series, horizon, target_col)
    hg_pred, hg_lo, hg_hi = forecast_ssa_hgbt(series, horizon, target_col)

    weights, conformal_q80 = _compute_inverse_rmse_weights(series, target_col)
    adaptive = compute_adaptive_feedback(df, target_col=target_col, model_choice="ensemble")
    if adaptive["live_weights"]:
        blended = {
            k: 0.65 * weights[k] + 0.35 * adaptive["live_weights"].get(k, weights[k])
            for k in weights
        }
        s_w = sum(blended.values())
        weights = {k: v / s_w for k, v in blended.items()}

    step_decay = np.exp(-0.12 * np.arange(horizon, dtype=float))
    bias_vec = adaptive["bias_correction"] * step_decay

    weighted_mean = (
        weights["arima"] * arima_pred
        + weights["holt_winters"] * hw_pred
        + weights["theta"] * th_pred
        + weights["grey_gm11"] * gm_pred
        + weights["rl_fgm"] * rl_pred
        + weights["fourier_ridge"] * fr_pred
        + weights["kalman_ucm"] * km_pred
        + weights["huber_robust"] * hb_pred
        + weights["ssa_caterpillar"] * ss_pred
        + weights["ssa_hgbt"] * hg_pred
    )
    model_stack = np.vstack([
        arima_pred, hw_pred, th_pred, gm_pred, rl_pred,
        fr_pred, km_pred, hb_pred, ss_pred, hg_pred,
    ])
    median_pred = np.median(model_stack, axis=0)
    ens_pred = _clip_series(0.78 * weighted_mean + 0.22 * median_pred + bias_vec, target_col)

    raw_lo = (
        weights["arima"] * arima_lo
        + weights["holt_winters"] * hw_lo
        + weights["theta"] * th_lo
        + weights["grey_gm11"] * gm_lo
        + weights["rl_fgm"] * rl_lo
        + weights["fourier_ridge"] * fr_lo
        + weights["kalman_ucm"] * km_lo
        + weights["huber_robust"] * hb_lo
        + weights["ssa_caterpillar"] * ss_lo
        + weights["ssa_hgbt"] * hg_lo
    )
    raw_hi = (
        weights["arima"] * arima_hi
        + weights["holt_winters"] * hw_hi
        + weights["theta"] * th_hi
        + weights["grey_gm11"] * gm_hi
        + weights["rl_fgm"] * rl_hi
        + weights["fourier_ridge"] * fr_hi
        + weights["kalman_ucm"] * km_hi
        + weights["huber_robust"] * hb_hi
        + weights["ssa_caterpillar"] * ss_hi
        + weights["ssa_hgbt"] * hg_hi
    )
    model_half = 0.5 * (raw_hi - raw_lo)
    conf_half = conformal_q80 * np.sqrt(1.0 + 0.015 * np.arange(1, horizon + 1))
    blended_half = 0.5 * model_half + 0.5 * conf_half
    ens_lo = _clip_series(ens_pred - blended_half, target_col)
    ens_hi = _clip_series(ens_pred + blended_half, target_col)

    mapping = {
        "arima": (arima_pred, arima_lo, arima_hi, arima_desc),
        "holt_winters": (hw_pred, hw_lo, hw_hi, "Holt-Winters (ETS)"),
        "theta": (th_pred, th_lo, th_hi, "Theta Seasonal (7d)"),
        "grey_gm11": (gm_pred, gm_lo, gm_hi, "Grey System GM(1,1) Rolling"),
        "rl_fgm": (rl_pred, rl_lo, rl_hi, f"Markov-RL-FGM (order={rl_order})"),
        "fourier_ridge": (fr_pred, fr_lo, fr_hi, "Fourier Harmonic Ridge"),
        "kalman_ucm": (km_pred, km_lo, km_hi, "Kalman State-Space (UCM 7d)"),
        "huber_robust": (hb_pred, hb_lo, hb_hi, "Huber Robust RLM (Outlier-Resistant)"),
        "ssa_caterpillar": (ss_pred, ss_lo, ss_hi, "SSA Caterpillar (SVD + LRF)"),
        "ssa_hgbt": (hg_pred, hg_lo, hg_hi, "SSA-Denoised HistGradientBoosting (ML)"),
        "ensemble": (
            ens_pred,
            ens_lo,
            ens_hi,
            "Robust Trimmed Walk-Forward Ensemble (10 mô hình + SSA-ML + Conformal CI)",
        ),
    }
    pred, lo, hi, used_desc = mapping.get(model_choice, mapping["ensemble"])

    is_int = TARGET_CONFIG[target_col]["is_int"]
    out = pd.DataFrame(
        {
            "date": future_dates,
            "date_vn": future_dates.strftime("%d/%m/%Y"),
            "weekday_vn": future_dates.dayofweek.map(
                {0: "Thứ 2", 1: "Thứ 3", 2: "Thứ 4", 3: "Thứ 5", 4: "Thứ 6", 5: "Thứ 7", 6: "Chủ Nhật"}
            ),
            "forecast": np.round(pred, 0).astype(int) if is_int else np.round(pred, 2),
            "forecast_raw": np.round(pred, 2),
            "lower_80": np.round(lo, 2),
            "upper_80": np.round(hi, 2),
            "arima": np.round(arima_pred, 2),
            "holt_winters": np.round(hw_pred, 2),
            "theta": np.round(th_pred, 2),
            "grey_gm11": np.round(gm_pred, 2),
            "rl_fgm": np.round(rl_pred, 2),
            "fourier_ridge": np.round(fr_pred, 2),
            "kalman_ucm": np.round(km_pred, 2),
            "huber_robust": np.round(hb_pred, 2),
            "ssa_caterpillar": np.round(ss_pred, 2),
            "ssa_hgbt": np.round(hg_pred, 2),
        }
    )

    meta = {
        "model_desc": used_desc,
        "train_days": len(series),
        "last_date": last_date.strftime("%d/%m/%Y"),
        "hist_mean": round(float(series.mean()), 2),
        "hist_std": round(float(series.std()), 2),
        "rl_fgm_order": rl_order,
        "weights": {k: round(v, 3) for k, v in weights.items()},
        "adaptive": adaptive,
    }
    return out, meta


def run_backtest(df: pd.DataFrame, target_col: str, test_days: int = 14) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Đánh giá hiệu năng các mô hình trên `test_days` ngày gần nhất."""
    series = _prepare_series(df, target_col)
    if len(series) <= test_days + 21:
        test_days = max(7, len(series) // 4)

    train = series.iloc[:-test_days]
    test = series.iloc[-test_days:]

    arima_pred, _, _, arima_desc = forecast_arima(train, test_days, target_col)
    hw_pred, _, _ = forecast_holt_winters(train, test_days, target_col)
    th_pred, _, _ = forecast_theta_seasonal(train, test_days, target_col)
    gm_pred, _, _ = forecast_grey_gm11(train, test_days, target_col)
    rl_pred, _, _, rl_order = forecast_rl_fgm(train, test_days, target_col)
    fr_pred, _, _ = forecast_fourier_ridge(train, test_days, target_col)
    km_pred, _, _ = forecast_kalman_ucm(train, test_days, target_col)
    hb_pred, _, _ = forecast_huber_robust(train, test_days, target_col)
    ss_pred, _, _ = forecast_ssa_caterpillar(train, test_days, target_col)
    hg_pred, _, _ = forecast_ssa_hgbt(train, test_days, target_col)

    weights, _ = _compute_inverse_rmse_weights(train, target_col)
    w_mean = (
        weights["arima"] * arima_pred
        + weights["holt_winters"] * hw_pred
        + weights["theta"] * th_pred
        + weights["grey_gm11"] * gm_pred
        + weights["rl_fgm"] * rl_pred
        + weights["fourier_ridge"] * fr_pred
        + weights["kalman_ucm"] * km_pred
        + weights["huber_robust"] * hb_pred
        + weights["ssa_caterpillar"] * ss_pred
        + weights["ssa_hgbt"] * hg_pred
    )
    m_med = np.median(
        np.vstack([arima_pred, hw_pred, th_pred, gm_pred, rl_pred, fr_pred, km_pred, hb_pred, ss_pred, hg_pred]),
        axis=0,
    )
    ens_pred = _clip_series(0.78 * w_mean + 0.22 * m_med, target_col)

    actual = test.to_numpy()
    compare_df = pd.DataFrame(
        {
            "date": test.index,
            "date_vn": test.index.strftime("%d/%m/%Y"),
            "Thuc_te": actual,
            "ARIMA": np.round(arima_pred, 2),
            "Holt_Winters": np.round(hw_pred, 2),
            "Theta": np.round(th_pred, 2),
            "Grey_GM11": np.round(gm_pred, 2),
            "RL_FGM": np.round(rl_pred, 2),
            "Fourier_Ridge": np.round(fr_pred, 2),
            "Kalman_UCM": np.round(km_pred, 2),
            "Huber_Robust": np.round(hb_pred, 2),
            "SSA_Caterpillar": np.round(ss_pred, 2),
            "SSA_HGBT": np.round(hg_pred, 2),
            "Ensemble": np.round(ens_pred, 2),
        }
    )

    metrics = []
    for name, col in [
        (arima_desc, "ARIMA"),
        ("Holt-Winters (ETS)", "Holt_Winters"),
        ("Theta Seasonal", "Theta"),
        ("Grey GM(1,1) Rolling", "Grey_GM11"),
        (f"Markov-RL-FGM (r={rl_order})", "RL_FGM"),
        ("Fourier Ridge", "Fourier_Ridge"),
        ("Kalman State-Space (UCM)", "Kalman_UCM"),
        ("Huber Robust RLM", "Huber_Robust"),
        ("SSA Caterpillar (SVD)", "SSA_Caterpillar"),
        ("SSA-HistGradientBoosting", "SSA_HGBT"),
        ("Robust Trimmed Ensemble", "Ensemble"),
    ]:
        err = actual - compare_df[col].to_numpy()
        mae = float(np.mean(np.abs(err)))
        rmse = float(np.sqrt(np.mean(err**2)))
        metrics.append({"Mo_hinh": name, "MAE": round(mae, 3), "RMSE": round(rmse, 3)})

    metrics_df = pd.DataFrame(metrics).sort_values("RMSE").reset_index(drop=True)
    return compare_df, metrics_df


def analyze_loto_00_99(df: pd.DataFrame, window: int = 200) -> pd.DataFrame:
    """Phân tích tần suất, Loto gan và chấm điểm GRA (Grey Relational Analysis) cho 00–99."""
    sub = df.sort_values("date").tail(window).reset_index(drop=True)
    total_days = len(sub)
    if total_days == 0:
        return pd.DataFrame()

    day_sets: List[set] = []
    day_lists: List[List[str]] = []
    for s in sub["loto_27"].astype(str):
        nums = [x.strip().zfill(2) for x in s.split(",") if x.strip()]
        day_lists.append(nums)
        day_sets.append(set(nums))

    de_list = sub["de_str"].astype(str).str.zfill(2).tolist()

    stats_rows = []
    for num in range(100):
        code = f"{num:02d}"
        freq_all = sum(lst.count(code) for lst in day_lists)
        days_hit = sum(1 for st in day_sets if code in st)
        freq_30 = sum(lst.count(code) for lst in day_lists[-30:]) if total_days >= 30 else freq_all
        de_hits = sum(1 for d in de_list if d == code)

        current_gan = 0
        for st in reversed(day_sets):
            if code in st:
                break
            current_gan += 1

        max_gan = 0
        cur = 0
        for st in day_sets:
            if code in st:
                max_gan = max(max_gan, cur)
                cur = 0
            else:
                cur += 1
        max_gan = max(max_gan, cur)

        expected_freq = 0.27 * total_days
        deviation = freq_all - expected_freq
        gan_ratio = current_gan / max(max_gan, 1)

        stats_rows.append(
            {
                "So": code,
                "So_nhay": freq_all,
                "So_ngay_ve": days_hit,
                "Nhay_30_ngay": freq_30,
                "Ve_G_DB": de_hits,
                "Gan_hien_tai": current_gan,
                "Max_gan": max_gan,
                "Chenh_ky_vong": round(deviation, 2),
                "Gan_ratio": round(gan_ratio, 3),
            }
        )

    res = pd.DataFrame(stats_rows)

    def _minmax(col: np.ndarray) -> np.ndarray:
        mn, mx = float(np.min(col)), float(np.max(col))
        if mx - mn < 1e-9:
            return np.zeros_like(col)
        return (col - mn) / (mx - mn)

    n_gan = _minmax(res["Gan_hien_tai"].to_numpy(dtype=float))
    n_ratio = _minmax(res["Gan_ratio"].to_numpy(dtype=float))
    n_deficit = _minmax(-res["Chenh_ky_vong"].to_numpy(dtype=float))

    deltas = np.column_stack([1.0 - n_gan, 1.0 - n_ratio, 1.0 - n_deficit])
    d_min = float(np.min(deltas))
    d_max = float(np.max(deltas))
    rho = 0.5
    grc = (d_min + rho * d_max) / (deltas + rho * d_max + 1e-9)
    gra_grade = np.mean(grc, axis=1)

    res["Diem_chu_y"] = np.round(gra_grade * 100.0, 2)
    return res


def save_forecast_snapshot(
    fc_df: pd.DataFrame,
    target_col: str,
    model_choice: str,
    based_on_date: str,
) -> None:
    """Lưu lại bản dự báo theo ngày gốc (`based_on_date`) kèm 7 mô hình thành phần để tự học khi có KQXS mới."""
    if fc_df.empty:
        return
    FORECAST_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)

    base_cols = ["date", "date_vn", "forecast", "forecast_raw", "lower_80", "upper_80"]
    comp_cols = [
        "arima", "holt_winters", "theta", "grey_gm11", "rl_fgm",
        "fourier_ridge", "kalman_ucm", "huber_robust", "ssa_caterpillar", "ssa_hgbt",
    ]
    avail_comp = [c for c in comp_cols if c in fc_df.columns]

    snap = fc_df[base_cols + avail_comp].copy()
    snap["target_date"] = snap["date"].dt.strftime("%Y-%m-%d")
    snap["target_col"] = target_col
    snap["model_choice"] = model_choice
    snap["based_on_date"] = based_on_date
    out_cols = [
        "based_on_date",
        "target_col",
        "model_choice",
        "target_date",
        "date_vn",
        "forecast",
        "forecast_raw",
        "lower_80",
        "upper_80",
    ] + avail_comp
    snap = snap[out_cols]

    if FORECAST_LOG_PATH.exists():
        old = pd.read_csv(FORECAST_LOG_PATH)
        combined = pd.concat([old, snap], ignore_index=True)
        combined = combined.drop_duplicates(
            subset=["based_on_date", "target_col", "model_choice", "target_date"],
            keep="last",
        )
    else:
        combined = snap

    combined.to_csv(FORECAST_LOG_PATH, index=False, encoding="utf-8-sig")


def compute_adaptive_feedback(df: pd.DataFrame, target_col: str, model_choice: str = "ensemble") -> Dict:
    """
    Tự động đọc các bản dự báo đã lưu ở các ngày hôm trước, đối chiếu với kết quả thực tế
    mới cập nhật để:
      1) Tính độ lệch hệ thống (EWMA Bias Correction)
      2) Tính trọng số thích nghi theo RMSE thực tế (Live Model Weights)
    """
    default_out = {
        "matched_days": 0,
        "live_mae": None,
        "live_rmse": None,
        "bias_ewm": 0.0,
        "bias_correction": 0.0,
        "live_weights": {},
        "note": "Đang tích lũy log dự báo; sẽ tự động hiệu chỉnh khi có kết quả ngày tiếp theo.",
    }
    if not FORECAST_LOG_PATH.exists() or df.empty:
        return default_out

    try:
        log_df = pd.read_csv(FORECAST_LOG_PATH)
    except Exception:
        return default_out

    sub = log_df[(log_df["target_col"] == target_col) & (log_df["model_choice"] == model_choice)].copy()
    if sub.empty:
        return default_out

    actual_map = df.assign(target_date=df["date"].dt.strftime("%Y-%m-%d"))[["target_date", target_col]].rename(
        columns={target_col: "Thuc_te"}
    )
    merged = sub.merge(actual_map, on="target_date", how="inner")
    if merged.empty:
        return default_out

    # Ưu tiên bản dự báo gần target_date nhất (based_on_date mới nhất cho mỗi target_date)
    merged = merged.sort_values(["target_date", "based_on_date"]).drop_duplicates(subset=["target_date"], keep="last")
    errors = (merged["Thuc_te"] - merged["forecast_raw"]).to_numpy(dtype=float)

    # EWMA bias (ưu tiên ngày gần nhất)
    ewm_bias = float(pd.Series(errors).ewm(alpha=0.45, adjust=True).mean().iloc[-1])
    bias_corr = round(0.25 * ewm_bias, 3)

    comp_cols = [
        "arima", "holt_winters", "theta", "grey_gm11", "rl_fgm",
        "fourier_ridge", "kalman_ucm", "huber_robust", "ssa_caterpillar", "ssa_hgbt",
    ]
    live_weights: Dict[str, float] = {}
    inv_rmses = {}
    for c in comp_cols:
        if c in merged.columns and merged[c].notna().any():
            valid = merged[merged[c].notna()]
            rmse_c = float(np.sqrt(np.mean((valid["Thuc_te"] - valid[c]) ** 2)))
            inv_rmses[c] = 1.0 / max(rmse_c, 1e-3)
    if len(inv_rmses) == len(comp_cols):
        tot = sum(inv_rmses.values())
        live_weights = {k: round(v / tot, 4) for k, v in inv_rmses.items()}

    live_mae = round(float(np.mean(np.abs(errors))), 3)
    live_rmse = round(float(np.sqrt(np.mean(errors**2))), 3)

    return {
        "matched_days": int(len(merged)),
        "live_mae": live_mae,
        "live_rmse": live_rmse,
        "bias_ewm": round(ewm_bias, 3),
        "bias_correction": bias_corr,
        "live_weights": live_weights,
        "note": (
            f"Đã tự học từ {len(merged)} kỳ dự báo trước "
            f"(Live MAE={live_mae}, RMSE={live_rmse}, hiệu chỉnh bias={bias_corr:+.2f})."
        ),
    }


def evaluate_recent_forecasts(df: pd.DataFrame, target_col: str, model_choice: str) -> pd.DataFrame:
    """Đối chiếu các bản dự báo đã lưu trước đó với kết quả thực tế mới cập nhật."""
    if not FORECAST_LOG_PATH.exists() or df.empty:
        return pd.DataFrame()

    log_df = pd.read_csv(FORECAST_LOG_PATH)
    sub = log_df[(log_df["target_col"] == target_col) & (log_df["model_choice"] == model_choice)].copy()
    if sub.empty:
        return pd.DataFrame()

    actual_map = df.assign(target_date=df["date"].dt.strftime("%Y-%m-%d"))[["target_date", target_col]].rename(
        columns={target_col: "Thuc_te"}
    )
    merged = sub.merge(actual_map, on="target_date", how="inner")
    if merged.empty:
        return pd.DataFrame()

    merged["Sai_so"] = (merged["Thuc_te"] - merged["forecast_raw"]).abs().round(2)
    merged["Trong_khoang_80"] = (merged["Thuc_te"] >= merged["lower_80"]) & (merged["Thuc_te"] <= merged["upper_80"])
    return merged.sort_values(["target_date", "based_on_date"], ascending=[False, False]).reset_index(drop=True)


def recommend_numbers_for_date(
    df: pd.DataFrame,
    days_ahead: int = 1,
    model_choice: str = "ensemble",
    window: int = 200,
) -> Dict:
    """
    Tư vấn lựa chọn tối ưu nhất và các bộ số có khả năng/tín hiệu thống kê cao
    cho ngày thứ `days_ahead` tiếp theo (1 = ngày kế tiếp).
    Kết hợp:
      1) Vùng kỳ vọng Chuỗi Thời Gian (Weighted Ensemble 6 mô hình: Đầu, Đuôi, Tổng, Đề)
      2) Điểm Quan hệ Xám GRA (Gan hiện tại, Tỷ lệ Gan/Max, Chênh kỳ vọng)
      3) Đà tần suất ngắn hạn 30 ngày (Momentum)
    """
    horizon = max(1, int(days_ahead))
    targets = ["de_2so", "dau_de", "duoi_de", "tong_de", "even_count", "high_count"]
    fc_map = {}
    for col in targets:
        fc_df, _ = run_forecast(df, target_col=col, horizon=horizon, model_choice=model_choice)
        fc_map[col] = fc_df.iloc[horizon - 1]

    target_date_vn = str(fc_map["de_2so"]["date_vn"])
    target_weekday = str(fc_map["de_2so"]["weekday_vn"])

    de_exp = float(fc_map["de_2so"]["forecast_raw"])
    dau_exp = float(fc_map["dau_de"]["forecast_raw"])
    duoi_exp = float(fc_map["duoi_de"]["forecast_raw"])
    tong_exp = float(fc_map["tong_de"]["forecast_raw"])
    even_exp = float(fc_map["even_count"]["forecast_raw"])
    high_exp = float(fc_map["high_count"]["forecast_raw"])

    loto_df = analyze_loto_00_99(df, window=min(window, len(df))).copy()
    max_30 = max(float(loto_df["Nhay_30_ngay"].max()), 1.0)

    ts_scores = []
    mom_scores = []
    total_scores = []
    reasons = []

    for _, row in loto_df.iterrows():
        num = int(row["So"])
        d_dau = num // 10
        d_duoi = num % 10
        d_tong = d_dau + d_duoi

        # 1) Điểm khớp vùng Chuỗi Thời Gian (0..40)
        s_dau = max(0.0, 12.0 - 4.0 * abs(d_dau - dau_exp))
        s_duoi = max(0.0, 12.0 - 4.0 * abs(d_duoi - duoi_exp))
        s_tong = max(0.0, 10.0 - 2.5 * abs(d_tong - tong_exp))
        s_de = max(0.0, 6.0 - 0.2 * abs(num - de_exp))
        ts_sc = s_dau + s_duoi + s_tong + s_de

        # 2) Điểm GRA (0..40)
        gra_sc = 0.40 * float(row["Diem_chu_y"])

        # 3) Điểm Đà 30 ngày (0..20) - thưởng các số đang chạy đều
        mom_sc = 20.0 * (float(row["Nhay_30_ngay"]) / max_30)
        if int(row["Gan_hien_tai"]) <= 3:
            mom_sc = min(20.0, mom_sc + 4.0)

        tot_sc = round(ts_sc + gra_sc + 0.5 * mom_sc, 2)
        ts_scores.append(round(ts_sc, 2))
        mom_scores.append(round(mom_sc, 2))
        total_scores.append(tot_sc)

        tags = []
        if abs(d_dau - dau_exp) <= 1.2:
            tags.append(f"Khớp Đầu {d_dau}")
        if abs(d_duoi - duoi_exp) <= 1.2:
            tags.append(f"Khớp Đuôi {d_duoi}")
        if abs(d_tong - tong_exp) <= 2.0:
            tags.append(f"Tổng {d_tong}")
        if float(row["Gan_ratio"]) >= 0.85:
            tags.append("Chạm đỉnh Gan")
        elif int(row["Gan_hien_tai"]) <= 3 and int(row["Nhay_30_ngay"]) >= 8:
            tags.append("Đà chạy đều")
        reasons.append(", ".join(tags) if tags else "Cân bằng đa tiêu chí")

    loto_df["Diem_TS"] = ts_scores
    loto_df["Diem_Da"] = mom_scores
    loto_df["Diem_Toi_Uu"] = total_scores
    loto_df["Ly_do"] = reasons

    top_optimal = loto_df.sort_values(["Diem_Toi_Uu", "Diem_chu_y"], ascending=False).head(6).reset_index(drop=True)
    top_momentum = (
        loto_df[loto_df["Gan_hien_tai"] <= 5]
        .sort_values(["Diem_Da", "Diem_TS"], ascending=False)
        .head(6)
        .reset_index(drop=True)
    )
    top_gan = loto_df.sort_values(["Diem_chu_y", "Gan_hien_tai"], ascending=False).head(6).reset_index(drop=True)

    # Khoanh vùng Đầu / Đuôi / Tổng tốt nhất
    dau_center = int(round(dau_exp))
    duoi_center = int(round(duoi_exp))
    tong_center = int(round(tong_exp))

    summary = {
        "date_vn": target_date_vn,
        "weekday_vn": target_weekday,
        "days_ahead": horizon,
        "de_exp": round(de_exp, 2),
        "de_round": f"{int(round(de_exp)):02d}",
        "de_ci": (float(fc_map["de_2so"]["lower_80"]), float(fc_map["de_2so"]["upper_80"])),
        "dau_range": sorted({max(0, min(9, dau_center + d)) for d in (-1, 0, 1)}),
        "duoi_range": sorted({max(0, min(9, duoi_center + d)) for d in (-1, 0, 1)}),
        "tong_range": sorted({max(0, min(18, tong_center + d)) for d in (-1, 0, 1)}),
        "even_exp": round(even_exp, 1),
        "high_exp": round(high_exp, 1),
    }

    return {
        "summary": summary,
        "top_optimal": top_optimal,
        "top_momentum": top_momentum,
        "top_gan": top_gan,
    }


PRIZE_SLOTS: List[Tuple[str, str]] = [
    ("G.ĐB", "Giải Đặc Biệt"),
    ("G.1", "Giải Nhất"),
    ("G.2", "Giải Nhì (1)"),
    ("G.2", "Giải Nhì (2)"),
    ("G.3", "Giải Ba (1)"),
    ("G.3", "Giải Ba (2)"),
    ("G.3", "Giải Ba (3)"),
    ("G.3", "Giải Ba (4)"),
    ("G.3", "Giải Ba (5)"),
    ("G.3", "Giải Ba (6)"),
    ("G.4", "Giải Tư (1)"),
    ("G.4", "Giải Tư (2)"),
    ("G.4", "Giải Tư (3)"),
    ("G.4", "Giải Tư (4)"),
    ("G.5", "Giải Năm (1)"),
    ("G.5", "Giải Năm (2)"),
    ("G.5", "Giải Năm (3)"),
    ("G.5", "Giải Năm (4)"),
    ("G.5", "Giải Năm (5)"),
    ("G.5", "Giải Năm (6)"),
    ("G.6", "Giải Sáu (1)"),
    ("G.6", "Giải Sáu (2)"),
    ("G.6", "Giải Sáu (3)"),
    ("G.7", "Giải Bảy (1)"),
    ("G.7", "Giải Bảy (2)"),
    ("G.7", "Giải Bảy (3)"),
    ("G.7", "Giải Bảy (4)"),
]


def forecast_all_27_prizes(df: pd.DataFrame, horizon: int = 14) -> pd.DataFrame:
    """
    Dự báo 2 số cuối (00–99) cho toàn bộ 27 vị trí giải (G.ĐB -> G.7)
    trong `horizon` ngày tiếp theo, dùng tổ hợp (Holt-Winters + Theta + Grey GM(1,1) + Fourier Ridge)
    kết hợp GRA để gợi ý Top 3 ứng viên cho từng vị trí.
    """
    sub = df.sort_values("date").reset_index(drop=True)
    if sub.empty:
        return pd.DataFrame()

    # Xây dựng ma trận N x 27
    mat = []
    valid_dates = []
    for _, row in sub.iterrows():
        parts = [x.strip() for x in str(row["loto_27"]).split(",") if x.strip()]
        if len(parts) == 27:
            mat.append([int(x) for x in parts])
            valid_dates.append(row["date"])

    if not mat:
        return pd.DataFrame()

    mat_arr = np.array(mat, dtype=float)
    date_idx = pd.to_datetime(valid_dates)
    full_idx = pd.date_range(start=date_idx.min(), end=date_idx.max(), freq="D")
    last_date = full_idx.max()
    future_dates = pd.date_range(start=last_date + pd.Timedelta(days=1), periods=horizon, freq="D")
    weekday_map = {0: "Thứ 2", 1: "Thứ 3", 2: "Thứ 4", 3: "Thứ 5", 4: "Thứ 6", 5: "Thứ 7", 6: "Chủ Nhật"}

    loto_df = analyze_loto_00_99(sub, window=min(200, len(sub)))
    gra_map = dict(zip(loto_df["So"], loto_df["Diem_chu_y"]))

    rows = []
    for pos_idx, (tier, slot_name) in enumerate(PRIZE_SLOTS):
        s_raw = pd.Series(mat_arr[:, pos_idx], index=date_idx)
        s = s_raw.reindex(full_idx).interpolate(method="linear").bfill().ffill()

        hw_p, hw_lo, hw_hi = forecast_holt_winters(s, horizon, "de_2so")
        th_p, th_lo, th_hi = forecast_theta_seasonal(s, horizon, "de_2so")
        gm_p, gm_lo, gm_hi = forecast_grey_gm11(s, horizon, "de_2so")
        fr_p, fr_lo, fr_hi = forecast_fourier_ridge(s, horizon, "de_2so")

        ens = np.clip(0.30 * hw_p + 0.30 * th_p + 0.20 * gm_p + 0.20 * fr_p, 0, 99)
        lo = np.clip(0.30 * hw_lo + 0.30 * th_lo + 0.20 * gm_lo + 0.20 * fr_lo, 0, 99)
        hi = np.clip(0.30 * hw_hi + 0.30 * th_hi + 0.20 * gm_hi + 0.20 * fr_hi, 0, 99)

        # Tần suất xuất hiện tại đúng vị trí giải này
        pos_counts = pd.Series(mat_arr[:, pos_idx].astype(int)).value_counts().to_dict()

        for step_idx in range(horizon):
            center = float(ens[step_idx])
            center_int = int(round(center))
            # Chấm điểm Top 3 ứng viên quanh vùng trung tâm của giải + GRA + tần suất vị trí
            cand_scores = []
            for num in range(100):
                code = f"{num:02d}"
                dist_score = max(0.0, 50.0 - 1.5 * abs(num - center))
                gra_sc = 0.35 * float(gra_map.get(code, 50.0))
                pos_sc = min(15.0, float(pos_counts.get(num, 0)) * 3.0)
                cand_scores.append((dist_score + gra_sc + pos_sc, code))
            cand_scores.sort(reverse=True)
            top3 = ", ".join(c[1] for c in cand_scores[:3])

            fut_dt = future_dates[step_idx]
            rows.append(
                {
                    "day_ahead": step_idx + 1,
                    "date": fut_dt.strftime("%Y-%m-%d"),
                    "date_vn": fut_dt.strftime("%d/%m/%Y"),
                    "weekday_vn": weekday_map[fut_dt.dayofweek],
                    "pos_idx": pos_idx + 1,
                    "tier": tier,
                    "slot_name": slot_name,
                    "forecast_2so": f"{center_int:02d}",
                    "forecast_raw": round(center, 2),
                    "lower_80": round(float(lo[step_idx]), 1),
                    "upper_80": round(float(hi[step_idx]), 1),
                    "top3_candidates": top3,
                }
            )

    return pd.DataFrame(rows)


def analyze_bac_nho_transitions(df: pd.DataFrame) -> Dict:
    """
    Phân tích chuyên sâu Bạc Nhớ (Markov Transition), Lô Rơi & Biến động Đa Khung Thời Gian (7d / 30d / 90d).
    """
    sub = df.sort_values("date").reset_index(drop=True)
    if len(sub) < 10:
        return {}

    latest_de = int(sub["de_2so"].iloc[-1])
    latest_dau = latest_de // 10
    latest_duoi = latest_de % 10

    # 1) Tỷ lệ Lô Rơi (GĐB hôm nay rơi lại trong 27 giải ngày mai)
    de_repeat_loto = 0
    de_repeat_gdb = 0
    same_dau_next_loto: Dict[str, int] = {}
    same_dau_next_dau: Dict[int, int] = {d: 0 for d in range(10)}
    total_same_dau_events = 0

    for i in range(len(sub) - 1):
        cur_de = int(sub["de_2so"].iloc[i])
        cur_de_str = f"{cur_de:02d}"
        cur_dau = cur_de // 10

        next_de = int(sub["de_2so"].iloc[i + 1])
        next_dau = next_de // 10
        next_loto = set(str(sub["loto_27"].iloc[i + 1]).split(","))

        if cur_de_str in next_loto:
            de_repeat_loto += 1
        if cur_de == next_de:
            de_repeat_gdb += 1

        if cur_dau == latest_dau:
            total_same_dau_events += 1
            same_dau_next_dau[next_dau] += 1
            for num_s in next_loto:
                ns = num_s.strip().zfill(2)
                same_dau_next_loto[ns] = same_dau_next_loto.get(ns, 0) + 1

    # Top cặp số hay về ngày hôm sau khi Đầu GĐB hôm nay = latest_dau
    top_follow_loto = sorted(
        [
            {
                "So": k,
                "So_lan_ve": v,
                "Xac_suat_pct": round(100.0 * v / max(total_same_dau_events, 1), 1),
            }
            for k, v in same_dau_next_loto.items()
        ],
        key=lambda x: (x["So_lan_ve"], -int(x["So"])),
        reverse=True,
    )[:10]

    dau_transition = sorted(
        [
            {
                "Dau_ngay_mai": d,
                "So_lan": cnt,
                "Xac_suat_pct": round(100.0 * cnt / max(total_same_dau_events, 1), 1),
            }
            for d, cnt in same_dau_next_dau.items()
        ],
        key=lambda x: x["So_lan"],
        reverse=True,
    )

    # 2) Biến động Đa Khung Thời Gian (7d vs 30d vs 90d) của 10 Đầu số (0..9)
    def _dau_freq(slice_df: pd.DataFrame) -> Dict[int, float]:
        counts = {d: 0 for d in range(10)}
        for s in slice_df["loto_27"].astype(str):
            for item in s.split(","):
                item = item.strip().zfill(2)
                if item.isdigit():
                    counts[int(item) // 10] += 1
        days_cnt = max(len(slice_df), 1)
        return {d: round(counts[d] / days_cnt, 2) for d in range(10)}

    f7 = _dau_freq(sub.tail(7))
    f30 = _dau_freq(sub.tail(30))
    f90 = _dau_freq(sub.tail(90))
    drift_rows = []
    for d in range(10):
        drift = round(f7[d] - f90[d], 2)
        drift_rows.append(
            {
                "Dau": d,
                "TB_7d": f7[d],
                "TB_30d": f30[d],
                "TB_90d": f90[d],
                "Xu_huong_7d_vs_90d": drift,
                "Trang_thai": "🔥 Đang nóng" if drift >= 0.4 else ("❄️ Đang nguội" if drift <= -0.4 else "⚖️ Ổn định"),
            }
        )

    return {
        "latest_de": f"{latest_de:02d}",
        "latest_dau": latest_dau,
        "latest_duoi": latest_duoi,
        "repeat_loto_pct": round(100.0 * de_repeat_loto / max(len(sub) - 1, 1), 1),
        "repeat_gdb_pct": round(100.0 * de_repeat_gdb / max(len(sub) - 1, 1), 2),
        "same_dau_events": total_same_dau_events,
        "top_follow_loto": top_follow_loto,
        "dau_transition": dau_transition,
        "dau_drift": drift_rows,
    }


def build_forecast_postmortem(
    df: pd.DataFrame, target_col: str = "de_2so", days: int = 14
) -> Dict:
    """
    So sánh kết quả dự báo (t -> t+1) với kết quả thực tế của `days` ngày gần nhất
    để kiểm tra, chấm điểm từng mô hình và tự động rút kinh nghiệm.
    """
    series = _prepare_series(df, target_col)
    if len(series) < days + 25:
        days = max(5, len(series) // 5)

    # Đọc log dự báo thực tế đã lưu trước đó (nếu có)
    log_lookup: Dict[str, Dict] = {}
    if FORECAST_LOG_PATH.exists():
        try:
            ldf = pd.read_csv(FORECAST_LOG_PATH)
            sub_l = ldf[(ldf["target_col"] == target_col) & (ldf["model_choice"] == "ensemble")].copy()
            sub_l = sub_l.sort_values(["target_date", "based_on_date"]).drop_duplicates(subset=["target_date"], keep="last")
            for _, r in sub_l.iterrows():
                log_lookup[str(r["target_date"])] = r.to_dict()
        except Exception:
            pass

    is_int = TARGET_CONFIG[target_col]["is_int"]
    rows = []
    win_counts: Dict[str, int] = {}

    start_idx = len(series) - days
    for i in range(start_idx, len(series)):
        target_dt = series.index[i]
        target_iso = target_dt.strftime("%Y-%m-%d")
        target_vn = target_dt.strftime("%d/%m/%Y")
        prev_vn = series.index[i - 1].strftime("%d/%m/%Y")
        actual = float(series.iloc[i])

        train_s = series.iloc[:i]
        # Dự báo 1 bước tiếp theo (t -> t+1) của các mô hình
        p_hw, lo_hw, hi_hw = forecast_holt_winters(train_s, 1, target_col)
        p_th, lo_th, hi_th = forecast_theta_seasonal(train_s, 1, target_col)
        p_gm, _, _ = forecast_grey_gm11(train_s, 1, target_col)
        p_rl, _, _, _ = forecast_rl_fgm(train_s, 1, target_col)
        p_fr, _, _ = forecast_fourier_ridge(train_s, 1, target_col)
        p_km, _, _ = forecast_kalman_ucm(train_s, 1, target_col)
        p_hb, _, _ = forecast_huber_robust(train_s, 1, target_col)

        comp = {
            "Holt-Winters": float(p_hw[0]),
            "Theta": float(p_th[0]),
            "Grey GM(1,1)": float(p_gm[0]),
            "Markov-RL-FGM": float(p_rl[0]),
            "Fourier Ridge": float(p_fr[0]),
            "Kalman UCM": float(p_km[0]),
            "Huber RLM": float(p_hb[0]),
        }

        if target_iso in log_lookup:
            lg = log_lookup[target_iso]
            pred_raw = float(lg["forecast_raw"])
            lo_val = float(lg["lower_80"])
            hi_val = float(lg["upper_80"])
            source_tag = "Log thực tế"
        else:
            vals = list(comp.values())
            pred_raw = float(0.75 * np.mean(vals) + 0.25 * np.median(vals))
            lo_val = float(0.5 * (lo_hw[0] + lo_th[0]))
            hi_val = float(0.5 * (hi_hw[0] + hi_th[0]))
            source_tag = "Mô phỏng 1-step"

        pred_round = int(round(pred_raw)) if is_int else round(pred_raw, 2)
        actual_disp = int(round(actual)) if is_int else round(actual, 2)
        err = round(abs(actual - pred_raw), 2)
        diff = round(pred_raw - actual, 2)
        in_ci = bool(lo_val <= actual <= hi_val)

        # Kiểm tra khớp vùng Đầu / Đuôi (±1) nếu là de_2so
        dau_match = None
        duoi_match = None
        if target_col == "de_2so":
            p_int = int(round(pred_raw))
            a_int = int(round(actual))
            dau_match = abs((p_int // 10) - (a_int // 10)) <= 1
            duoi_match = abs((p_int % 10) - (a_int % 10)) <= 1

        # Tìm mô hình sát thực tế nhất trong ngày
        best_m = min(comp.keys(), key=lambda k: abs(comp[k] - actual))
        win_counts[best_m] = win_counts.get(best_m, 0) + 1

        rows.append(
            {
                "date": target_iso,
                "date_vn": target_vn,
                "based_on_vn": prev_vn,
                "Nguon": source_tag,
                "Du_bao": pred_round,
                "Ky_vong": round(pred_raw, 2),
                "Thuc_te": actual_disp,
                "Sai_so": err,
                "Do_lech": diff,
                "Xu_huong_lech": "Cao hơn thực tế" if diff > 0.5 else ("Thấp hơn thực tế" if diff < -0.5 else "Rất sát"),
                "CI_80": f"{round(lo_val, 1)} – {round(hi_val, 1)}",
                "lower_80": round(lo_val, 2),
                "upper_80": round(hi_val, 2),
                "Trung_CI_80": in_ci,
                "Khop_Dau_pm1": dau_match,
                "Khop_Duoi_pm1": duoi_match,
                "Mo_hinh_sat_nhat": best_m,
            }
        )

    rows_desc = list(reversed(rows))
    n_days = max(len(rows), 1)
    ci_hit_rate = round(100.0 * sum(1 for r in rows if r["Trung_CI_80"]) / n_days, 1)
    mean_err = round(float(np.mean([r["Sai_so"] for r in rows])), 2)
    mean_bias = round(float(np.mean([r["Do_lech"] for r in rows])), 2)

    dau_rate = None
    duoi_rate = None
    if target_col == "de_2so":
        dau_rate = round(100.0 * sum(1 for r in rows if r["Khop_Dau_pm1"]) / n_days, 1)
        duoi_rate = round(100.0 * sum(1 for r in rows if r["Khop_Duoi_pm1"]) / n_days, 1)

    top_model = max(win_counts.items(), key=lambda x: x[1]) if win_counts else ("Robust Ensemble", 0)
    ranking = sorted(
        [{"Mo_hinh": k, "So_ngay_thang": v, "Ty_le_pct": round(100.0 * v / n_days, 1)} for k, v in win_counts.items()],
        key=lambda x: x["So_ngay_thang"],
        reverse=True,
    )

    bias_note = (
        f"có xu hướng dự báo CAO hơn thực tế trung bình +{abs(mean_bias)} đơn vị (cần giảm nhẹ)."
        if mean_bias > 1.5
        else (
            f"có xu hướng dự báo THẤP hơn thực tế trung bình -{abs(mean_bias)} đơn vị (cần nâng nhẹ)."
            if mean_bias < -1.5
            else "khá cân bằng quanh mức trung bình thực tế (độ lệch nhỏ)."
        )
    )
    ci_note = (
        "Khoảng tin cậy 80% đang bao phủ TỐT thực tế."
        if ci_hit_rate >= 75.0
        else "Biến động thực tế đang rộng hơn dự kiến; nên mở rộng biên độ tham khảo."
    )
    region_note = (
        f" Tỷ lệ bắt trúng vùng Đầu (±1) đạt **{dau_rate}%**, vùng Đuôi (±1) đạt **{duoi_rate}%**."
        if dau_rate is not None
        else ""
    )

    lesson_text = (
        f"Qua đối chiếu **{n_days} ngày** gần nhất: Sai số tuyệt đối trung bình **MAE = {mean_err}**, "
        f"tỷ lệ thực tế nằm trong vùng tin cậy 80% đạt **{ci_hit_rate}%** ({ci_note}). "
        f"Hệ thống {bias_note}{region_note} "
        f"Mô hình bám sát thực tế nhiều ngày nhất là **{top_model[0]}** ({top_model[1]}/{n_days} ngày) — nên ưu tiên tham khảo thêm mô hình này cho kỳ tới."
    )

    return {
        "rows": rows_desc,
        "summary": {
            "days": n_days,
            "mean_mae": mean_err,
            "mean_bias": mean_bias,
            "ci_hit_rate": ci_hit_rate,
            "dau_hit_rate": dau_rate,
            "duoi_hit_rate": duoi_rate,
            "top_model": top_model[0],
            "top_model_wins": top_model[1],
            "lesson_text": lesson_text,
        },
        "model_ranking": ranking,
    }
