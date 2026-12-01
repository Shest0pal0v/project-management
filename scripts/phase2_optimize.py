#!/usr/bin/env python3
"""Расчёт оптимального распределения фазы 2; 11 назначаемых задач и общая T08."""
import numpy as np
from scipy.optimize import milp, LinearConstraint, Bounds

people = ["Шестопалов", "Михайлов", "Мирошников", "Валяльщиков"]
task_ids = ["T01","T02","T03","T04","T05","T06","T07","T09","T10","T11","T12"]
hours = np.array([4,10,12,12,8,8,10,8,8,8,12], dtype=float)
preference = np.array([
    [4,5,3,3], [5,4,3,3], [4,5,3,4], [4,3,5,3],
    [3,3,5,4], [3,4,5,3], [2,3,5,4], [3,4,3,5],
    [4,5,4,4], [5,4,3,4], [5,4,3,5],
], dtype=float)

m = len(people)
n = len(task_ids)
capacity = np.array([30,30,30,30], dtype=float)
mandatory_hours = np.array([2,2,2,2], dtype=float)  # T08 — все участники
A = np.zeros((n, n*m))
B = np.zeros((m, n*m))
C = np.zeros((m, n*m))
for i in range(n):
    for j in range(m):
        A[i, i*m+j] = 1      # каждая задача ровно одному
        B[j, i*m+j] = hours[i]
        C[j, i*m+j] = 1      # не менее двух основных задач на участника
constraints = [
    LinearConstraint(A, np.ones(n), np.ones(n)),
    LinearConstraint(B, np.zeros(m), capacity-mandatory_hours),
    LinearConstraint(C, np.full(m,2), np.full(m,n)),
]
res = milp(-preference.ravel(), integrality=np.ones(n*m),
           bounds=Bounds(0,1), constraints=constraints,
           options={"mip_rel_gap":0.0})
if not res.success:
    raise RuntimeError(res.message)

x = np.rint(res.x.reshape((n,m))).astype(int)
utility = int(np.sum(x*preference))
print("Оптимальная полезность:", utility, "баллов")
for i,tid in enumerate(task_ids):
    j = int(np.argmax(x[i]))
    print(tid, "→", people[j], int(hours[i]), "ч")
print("T08 → все участники, по 2 ч")
for j,person in enumerate(people):
    load = int(np.sum(x[:,j]*hours)+mandatory_hours[j])
    print(person, load, "ч; резерв", int(capacity[j]-load), "ч")
assert utility == 53
assert int(sum(hours)+sum(mandatory_hours)) == 108
