def moving_average(values: list[float], window: int) -> float:
    if window <= 0 or len(values) < window:
        return 0.0
    target = values[-window:]
    return sum(target) / window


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
