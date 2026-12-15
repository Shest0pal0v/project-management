#!/usr/bin/env python3
"""Фаза 5. Серийная генерация расписания с ограниченными ресурсами (RCPSP).

Запуск из корня проекта: python3 scripts/phase5_schedule.py
Файл tasks.csv содержит входные данные. Остальные CSV в data создаёт скрипт.
Отсчёт в рабочих часах. Работа занимает [start, end), перерывы задаёт календарь.
"""
import argparse
import csv
import json
import random
from collections import Counter
from datetime import date, datetime, time, timedelta
from math import ceil
from pathlib import Path
from statistics import median

DATA = Path(__file__).resolve().parents[1] / "phases" / "phase-05-planning" / "data"
CAP = {"dev": 2, "qa": 1, "ux": 1}
TITLES = {"dev": "Fullstack", "qa": "QA", "ux": "Аналитик/UX"}


def read_tasks(path):
    tasks = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = csv.reader(f, delimiter=";")
        next(rows)
        for key, stage, scope, name, uc, pred, dur, dev, qa, ux in rows:
            demand = dict(zip(CAP, map(int, (dev, qa, ux))))
            if not key or key in tasks or int(dur) <= 0 or not sum(demand.values()):
                raise ValueError(f"{key}: проверьте код, длительность и ресурсы")
            if any(not 0 <= demand[r] <= CAP[r] for r in CAP):
                raise ValueError(f"{key}: недопустимое количество специалистов")
            tasks[key] = dict(id=key, stage=stage, scope=scope, name=name, uc=uc,
                              pred=pred.split(",") if pred else [], duration=int(dur),
                              effort=int(dur)*sum(demand.values()), **demand)
    if not tasks:
        raise ValueError("Нет задач")
    for t in tasks.values():
        if not set(t["pred"]) <= tasks.keys():
            raise ValueError(f'{t["id"]}: неизвестный предшественник')
        if len(set(t["pred"])) != len(t["pred"]):
            raise ValueError(f'{t["id"]}: повторяется предшественник')
    return tasks


def network(tasks):
    """Прямой и обратный проходы CPM без ограничений на число специалистов."""
    succ = {i: [j for j in tasks if i in tasks[j]["pred"]] for i in tasks}
    order = []
    while len(order) < len(tasks):
        ready = [i for i in tasks if i not in order and set(tasks[i]["pred"]) <= set(order)]
        if not ready:
            raise ValueError("В графе предшествования есть цикл")
        for i in ready:
            t = tasks[i]
            t["es"] = max((tasks[j]["ef"] for j in t["pred"]), default=0)
            t["ef"] = t["es"] + t["duration"]
            order.append(i)
    cpm = max(t["ef"] for t in tasks.values())
    for i in reversed(order):
        t = tasks[i]
        t["lf"] = min((tasks[j]["ls"] for j in succ[i]), default=cpm)
        t["ls"] = t["lf"] - t["duration"]
        t["slack"] = t["ls"] - t["es"]
        t["free"] = min((tasks[j]["es"] for j in succ[i]), default=cpm) - t["ef"]
    return succ, cpm


def priorities(tasks, succ):
    """Меньший ключ выбирается первым, поэтому у правил на максимум стоит минус."""
    count = {i: sum(t[r] for r in CAP) for i, t in tasks.items()}
    keys = {}
    for i, t in tasks.items():
        d, after = t["duration"], succ[i]
        keys[i] = dict(
            SLK=t["slack"], FREE=t["free"], LST=t["ls"], LFT=t["lf"],
            LSTLFT=t["ls"]+t["lf"], GRPW=-(d+sum(tasks[j]["duration"] for j in after)),
            LPT=-d, MIS=-len(after), GRD=-d*count[i], GRWC=-count[i],
            GCRWC=-(count[i]+sum(count[j] for j in after)),
            ROT=-sum(t[r]/CAP[r] for r in CAP)/d,
        )
    return {rule: sorted(tasks, key=lambda i: (keys[i][rule], i))
            for rule in next(iter(keys.values()))}


def serial_sgs(tasks, ranking):
    """Выбираем первую допустимую работу, вставляем в самое раннее свободное окно.

    В моменты старта и финиша обновляем потребность в ресурсах. Между соседними
    событиями загрузка постоянна. Если в каком-либо интервале мощности недостаточно,
    новое окно может начинаться лишь в конце этого интервала или позже.
    """
    pending = list(ranking)
    schedule = {}
    events = {}
    while pending:
        i = next(k for k in pending if all(j in schedule for j in tasks[k]["pred"]))
        pending.remove(i)
        t = tasks[i]
        start = max((schedule[j][1] for j in t["pred"]), default=0)
        allowed = [CAP[r] - t[r] for r in CAP]
        used = [0] * len(CAP)
        previous = 0
        for moment in sorted(events):
            if previous >= start + t["duration"]:
                break
            if moment > start and any(a > b for a, b in zip(used, allowed)):
                start = moment
            for k, change in enumerate(events[moment]):
                used[k] += change
            previous = moment
        end = start + t["duration"]
        schedule[i] = start, end
        for moment, sign in ((start, 1), (end, -1)):
            change = events.setdefault(moment, [0] * len(CAP))
            for k, r in enumerate(CAP):
                change[k] += sign*t[r]
    return schedule


def check(tasks, schedule):
    """Независимо проверяем все интервалы на шкале рабочих часов."""
    assert schedule.keys() == tasks.keys()
    horizon = max(end for start, end in schedule.values())
    usage = {r: [0]*horizon for r in CAP}
    for i, (start, end) in schedule.items():
        t = tasks[i]
        assert start >= 0 and end-start == t["duration"], i
        assert all(schedule[j][1] <= start for j in t["pred"]), i
        for r in CAP:
            if t[r]:
                for h in range(start, end):
                    usage[r][h] += t[r]
    for r in CAP:
        assert max(usage[r]) <= CAP[r], r
        assert sum(usage[r]) == sum(t[r]*t["duration"] for t in tasks.values()), r
    return usage


def calendar(first, offset, finish=False):
    """В начале интервала 4 ч означают 14:00, в конце — 13:00; 8 ч — 09:00 / 18:00."""
    day, hour = divmod(offset-int(finish), 8)
    weeks, weekday = divmod(first.weekday()+day, 5)
    current = first + timedelta(days=7*weeks+weekday-first.weekday())
    instant = datetime.combine(current, time(9+hour+int(hour >= 4))) + timedelta(hours=int(finish))
    return instant.strftime("%d.%m.%Y %H:%M")


def calculate(tasks, first, seed, trials):
    succ, cpm = network(tasks)
    results, best, chosen = [], None, None

    def evaluate(rule, ranking):
        schedule = serial_sgs(tasks, ranking)
        end = max(b for a, b in schedule.values())
        mvp = max(b for i, (a, b) in schedule.items() if tasks[i]["scope"] == "MVP")
        return dict(name=rule, hours=end, days=end/8, end_dt=calendar(first, end, True),
                    order=list(schedule), mvp_hours=mvp), schedule

    def score(result):
        # При равенстве сроков полной версии предпочитаем более ранний MVP.
        return result["hours"], result["mvp_hours"]

    for rule, ranking in priorities(tasks, succ).items():
        result, schedule = evaluate(rule, ranking)
        check(tasks, schedule)
        results.append(result)
        if best is None or score(result) < score(best):
            best, chosen = result, schedule
    rng = random.Random(seed)
    random_best, random_schedule, sample = None, None, []
    for n in range(1, trials+1):
        ranking = list(tasks)
        rng.shuffle(ranking)
        result, schedule = evaluate(f"RND-{n:04d}", ranking)
        sample.append(result["hours"])
        if random_best is None or score(result) < score(random_best):
            random_best, random_schedule = result, schedule
    check(tasks, random_schedule)
    results.append(random_best)
    if score(random_best) < score(best):
        best, chosen = random_best, random_schedule
    usage = check(tasks, chosen)
    for i, (start, end) in chosen.items():
        tasks[i].update(start=start, end=end, start_dt=calendar(first, start),
                        end_dt=calendar(first, end, True))
    stages = []
    for name in dict.fromkeys(t["stage"] for t in tasks.values()):
        rows = [t for t in tasks.values() if t["stage"] == name]
        start, end = min(t["start"] for t in rows), max(t["end"] for t in rows)
        stages.append(dict(name=name, ids=[t["id"] for t in rows], start=start, end=end,
                           start_dt=calendar(first, start), end_dt=calendar(first, end, True),
                           effort=sum(t["effort"] for t in rows)))
    effort = sum(t["effort"] for t in tasks.values())
    resources = []
    for r, cap in CAP.items():
        hours = sum(usage[r])
        resources.append(dict(name=TITLES[r], capacity=cap, hours=hours, share=hours/effort,
                              utilization=hours/(cap*best["hours"]), peak=max(usage[r]),
                              bound=ceil(hours/cap)))
    bound = max(cpm, *(r["bound"] for r in resources))
    assert bound <= best["hours"]
    return dict(tasks=list(tasks.values()), stages=stages, resources=resources, results=results,
                cpm=cpm, lower_bound=bound, best=best, start_dt=calendar(first, 0), end_dt=best["end_dt"],
                effort=effort, mvp_hours=best["mvp_hours"], mvp_end_dt=calendar(first, best["mvp_hours"], True),
                mvp_effort=sum(t["effort"] for t in tasks.values() if t["scope"] == "MVP"),
                seed=seed, trials=trials, random_min=min(sample), random_median=median(sample),
                random_max=max(sample), random_frequency=dict(sorted(Counter(sample).items())))


def write_csv(path, header, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, delimiter=";", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def export(data, directory):
    directory.mkdir(exist_ok=True, parents=True)
    write_csv(directory/"schedule.csv",
              ["Код", "Работа", "Длительность, ч", "Трудоёмкость, чел.-ч", "ES", "EF", "LS", "LF",
               "Общий резерв, ч", "Свободный резерв, ч", "Старт, ч", "Финиш, ч", "Начало", "Окончание"],
              ([t[k] for k in ("id", "name", "duration", "effort", "es", "ef", "ls", "lf",
                               "slack", "free", "start", "end", "start_dt", "end_dt")] for t in data["tasks"]))
    write_csv(directory/"priorities.csv",
              ["Правило", "Рабочие часы до MVP", "Рабочие часы до выпуска", "Окончание", "Порядок выбора работ"],
              ([r["name"], r["mvp_hours"], r["hours"], r["end_dt"], ",".join(r["order"])] for r in data["results"]))
    write_csv(directory/"random-search.csv", ["Длительность, ч", "Число расписаний"],
              data["random_frequency"].items())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks", type=Path, default=DATA/"tasks.csv")
    parser.add_argument("--out", type=Path, default=DATA)
    parser.add_argument("--start", type=date.fromisoformat, default=date(2027, 2, 1))
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--trials", type=int, default=2000)
    parser.add_argument("--json", type=Path, help="Дополнительно сохранить все показатели расчёта")
    args = parser.parse_args()
    if args.start.weekday() >= 5 or args.trials < 1:
        parser.error("Нужны рабочая дата старта и хотя бы один случайный порядок")
    data = calculate(read_tasks(args.tasks), args.start, args.seed, args.trials)
    export(data, args.out)
    if args.json:
        args.json.write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(f'Работ: {len(data["tasks"])}. Трудоёмкость: {data["effort"]} чел.-ч.')
    print(f'CPM: {data["cpm"]} ч. Нижняя граница: {data["lower_bound"]} ч.')
    for result in data["results"]:
        print(f'{result["name"]:10s} {result["hours"]:4d} ч   {result["end_dt"]}')
    print(f'Выбрано {data["best"]["name"]}. MVP: {data["mvp_end_dt"]}. Выпуск: {data["end_dt"]}.')


if __name__ == "__main__":
    main()
