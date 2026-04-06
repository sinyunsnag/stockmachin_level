def moving_average(values: list[float], window: int) -> float:
    if window <= 0 or len(values) < window:
        return 0.0
    target = values[-window:]
    return sum(target) / window


def exponential_moving_average(values: list[float], window: int) -> float:
    if window <= 0 or len(values) < window:
        return 0.0
    alpha = 2 / (window + 1)
    ema = moving_average(values[:window], window)
    for value in values[window:]:
        ema = alpha * value + (1 - alpha) * ema
    return ema


def momentum(values: list[float], window: int) -> float:
    if window <= 0 or len(values) <= window:
        return 0.0
    prev = values[-window - 1]
    if prev == 0:
        return 0.0
    return (values[-1] - prev) / prev


def volatility(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    variance = sum((v - mean) ** 2 for v in values) / (len(values) - 1)
    return variance ** 0.5


def average_true_range(highs: list[float], lows: list[float], closes: list[float], window: int) -> float:
    if window <= 0:
        return 0.0
    size = min(len(highs), len(lows), len(closes))
    if size < window + 1:
        return 0.0
    true_ranges: list[float] = []
    for idx in range(1, size):
        high = highs[idx]
        low = lows[idx]
        prev_close = closes[idx - 1]
        true_range = max(high - low, abs(high - prev_close), abs(low - prev_close))
        true_ranges.append(true_range)
    if len(true_ranges) < window:
        return 0.0
    return sum(true_ranges[-window:]) / window


def average(values: list[float], window: int) -> float:
    if window <= 0 or len(values) < window:
        return 0.0
    target = values[-window:]
    return sum(target) / window
