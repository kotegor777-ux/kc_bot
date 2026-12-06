"""KPI rules mirrored from the current Google Sheets rating."""
import json
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import pandas as pd

CONFIG = json.loads(Path(__file__).with_name("rating_config.json").read_text(encoding="utf-8"))
PREMIUM = (2000, 1300, 600, 0, 0)


def calculate_rating(frame):
    required = {"ID", "ФИО", "Ответственный", "Всего", "За период"}
    if missing := required - set(frame.columns):
        raise ValueError("Для KPI не хватает столбцов: " + ", ".join(sorted(missing)))
    name = frame["ФИО"].fillna("").astype(str).str.strip()
    owner = frame["Ответственный"].fillna("").astype(str).str.strip()
    group = owner.str.extract(r"^(\d+) ", expand=False)
    project = group.map(CONFIG["groups"])
    calls = frame["Всего"]
    income = frame["За период"]
    numeric = lambda series: series.map(lambda value: isinstance(value, (int, float)) and pd.notna(value))
    valid = (name.ne("") & project.notna() & numeric(calls) & numeric(income)
             & ~(name + " " + owner).str.contains(r"итог|total|служеб|service", case=False))
    result = pd.DataFrame({"ID": frame["ID"], "ФИО": name, "Группа": group, "ГП": project})[valid].copy()
    if result["ID"].isna().any() or result["ID"].duplicated().any():
        raise ValueError("В рейтинге отсутствуют или повторяются ID операторов")
    scores = []
    for index in result.index:
        price = Decimal(str(CONFIG["prices"][project.at[index]]))
        score = Decimal(str(income.at[index])) - Decimal(str(calls.at[index])) * price
        scores.append(score)
    result["Доход УСП"] = scores
    result["_ключ"] = [int((score * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP)) for score in scores]
    result = result.sort_values("_ключ", ascending=False, kind="stable")
    projects = result.groupby("ГП")
    result["Место"] = projects.cumcount() + 1
    size = projects["Место"].transform("size")
    result["Категория"] = 1 + sum(
        (result["Место"] > size // 5 * n + (size % 5).clip(upper=n)).astype(int)
        for n in range(1, 5)
    )
    thresholds = result.groupby(["ГП", "Категория"])["Доход УСП"].min().to_dict()
    result["До перехода"] = [
        None if category == 1 else thresholds[(gp, category - 1)] - score + Decimal(1)
        for gp, category, score in zip(result["ГП"], result["Категория"], result["Доход УСП"])
    ]
    return result.drop(columns="_ключ")


def counts(rating, group):
    series = rating.loc[rating["Группа"].eq(str(group)), "Категория"]
    return [int(series.eq(category).sum()) for category in range(1, 6)]


def money(value):
    return f"{value:,.0f}".replace(",", " ") + " ₽"


def summary(rating, group):
    categories = counts(rating, group)
    total = sum(categories)
    if not total:
        return f"Группа {group}: в рейтинге нет операторов."
    top = sum(categories[:3])
    premium = sum(n * rate for n, rate in zip(categories, PREMIUM))
    share = f"{top / total:.1%}".replace(".", ",")
    split = " / ".join(map(str, categories))
    return (f"Группа {group} · {total} операторов\n"
            f"Категории 1–5  {split}\n"
            f"ТОП‑1–3  {top} из {total} · {share}\nПремия СВ  {money(premium)}")


def growth(rating, group):
    group_rows = rating[rating["Группа"].eq(str(group))]
    lines = [f"Зоны роста · группа {group}"]
    for category in range(2, 6):
        candidates = group_rows[group_rows["Категория"].eq(category)].nsmallest(
            5, "Место"
        ).sort_values("До перехода", kind="stable")
        if candidates.empty:
            continue
        lines.append(f"\n{category} → {category - 1}")
        lines.extend(f"• {name} · {money(gap)}" for name, gap in
                     zip(candidates["ФИО"], candidates["До перехода"]))
    return "\n".join(lines) if len(lines) > 1 else summary(rating, group)
