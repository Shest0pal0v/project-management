#!/usr/bin/env python3
"""Фаза 4. Срок подготовки учебной фазы 5 по недельной истории команды.

Базовые часы в history.csv — план по неделе публикации, а не табель.
Для расчёта по факту укажите другой файл той же структуры через --history.
Все интервалы Пн–Вс равновероятны, включая недели с нулевым результатом.
"""
import argparse
import csv
import json
import math
import random
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "phases/phase-04-forecasting/data"


def read_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as src:
        return list(csv.DictReader(src, delimiter=";"))


def inputs(history_path, tasks_path):
    history, tasks = read_rows(history_path), read_rows(tasks_path)
    if not history or not tasks:
        raise ValueError("Нужны недельная история и перечень работ.")
    previous = None
    for row in history:
        start, end = date.fromisoformat(row["start"]), date.fromisoformat(row["end"])
        if start.weekday() or end != start + timedelta(days=6) or (
            previous is not None and start != previous + timedelta(days=1)
        ):
            raise ValueError("Ожидаются последовательные полные недели с понедельника.")
        previous = end
        for key in ("closed", "tasks", "hours"):
            row[key] = float(row[key].replace(",", ".")) if key == "hours" else int(row[key])
            if not math.isfinite(row[key]) or row[key] < 0:
                raise ValueError("Показатели недели должны быть конечными и неотрицательными.")
    if len(set(t["id"] for t in tasks)) != len(tasks):
        raise ValueError("Коды работ не должны повторяться.")
    for row in tasks:
        a, m, b = [float(row[k].replace(",", ".")) for k in ("a", "m", "b")]
        if not (0 < a <= m <= b and math.isfinite(b)):
            raise ValueError("Нарушено 0 < a ≤ m ≤ b у " + row["id"])
        row.update(a=a, m=m, b=b, mean=(a + m + b) / 3)
    return history, tasks


def simulate(name, supply, tasks, runs, seed, by_hours=False):
    """Сначала задаём объём работы на прогон, затем выбираем недели с возвращением."""
    if max(supply) <= 0:
        raise ValueError("Нет ни одной продуктивной недели для модели «" + name + "».")
    rng = random.Random(seed)
    frequencies = Counter()
    for _ in range(runs):
        # random.triangular принимает параметры в порядке минимум, максимум, мода.
        left = (sum(rng.triangular(t["a"], t["b"], t["m"]) for t in tasks)
                if by_hours else len(tasks))
        weeks = 0
        while left > 0:
            left -= rng.choice(supply)
            weeks += 1
        frequencies[weeks] += 1

    counts = [frequencies[w] for w in range(1, max(frequencies) + 1)]
    def quantile(p):
        threshold = math.ceil(runs * p / 100)
        completed = 0
        for week, count in enumerate(counts, 1):
            completed += count
            if completed >= threshold:
                return week
        raise AssertionError("Частоты не покрывают заданный квантиль.")

    p80 = quantile(80)
    before, at = sum(counts[:p80-1]) / runs, sum(counts[:p80]) / runs
    assert sum(counts) == runs and before < 0.8 <= at
    return dict(name=name, mean=sum(w * n for w, n in frequencies.items()) / runs,
                p50=quantile(50), p80=p80, p90=quantile(90),
                before=before, at=at, counts=counts)


def forecast(history, tasks, runs, seed):
    if runs < 1:
        raise ValueError("Число прогонов должно быть положительным.")
    results = []
    for offset, (key, name) in enumerate((
        ("tasks", "По задачам"), ("hours", "По часам"), ("closed", "По закрытиям Issues")
    )):
        supply = [row[key] for row in history]
        if key == "closed" and not any(supply):
            continue  # этот дополнительный сценарий имеет смысл только при наличии закрытий
        results.append(simulate(name, supply, tasks, runs, seed + offset, key == "hours"))
    return dict(runs=runs, seed=seed, history=history, tasks=tasks, results=results)


def save(result, output):
    output.mkdir(parents=True, exist_ok=True)
    with (output / "forecast.csv").open("w", encoding="utf-8-sig", newline="") as dst:
        writer = csv.writer(dst, delimiter=";", lineterminator="\n")
        writer.writerow(["model", "runs", "seed", "mean_weeks", "p50", "p80", "p90",
                         "probability_before_p80", "probability_at_p80"])
        for i, x in enumerate(result["results"]):
            writer.writerow([x["name"], result["runs"], result["seed"] + i, x["mean"],
                             x["p50"], x["p80"], x["p90"], x["before"], x["at"]])
    with (output / "distribution.csv").open("w", encoding="utf-8-sig", newline="") as dst:
        writer = csv.writer(dst, delimiter=";", lineterminator="\n")
        writer.writerow(["model", "weeks", "count", "probability", "cumulative_probability"])
        for x in result["results"]:
            total = 0
            for week, n in enumerate(x["counts"], 1):
                total += n
                writer.writerow([x["name"], week, n, n / result["runs"], total / result["runs"]])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history", type=Path, default=DATA / "history.csv")
    parser.add_argument("--tasks", type=Path, default=DATA / "phase5-tasks.csv")
    parser.add_argument("--runs", type=int, default=100_000)
    parser.add_argument("--seed", type=int, default=20261215)
    parser.add_argument("--output", type=Path, default=DATA)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    history, tasks = inputs(args.history, args.tasks)
    result = forecast(history, tasks, args.runs, args.seed)
    save(result, args.output)
    if args.json:
        args.json.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Ожидаемая трудоёмкость: %.2f чел.-ч" % sum(t["mean"] for t in tasks))
    for x in result["results"]:
        print(f'{x["name"]}: P80 = {x["p80"]} нед. ({x["before"]:.2%} → {x["at"]:.2%})')


if __name__ == "__main__":
    main()
