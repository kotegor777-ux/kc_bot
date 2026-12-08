"""Сравнение двух выгрузок зарплат по направлениям прозвона."""
import io
import re
from collections import defaultdict

import openpyxl
import xlsxwriter
from matplotlib.figure import Figure


def read_totals(stream):
    book = openpyxl.load_workbook(stream, read_only=True, data_only=True)
    totals = defaultdict(lambda: [0, 0, 0])
    try:
        rows = iter(book.active.values)
        header = next(rows, ())
        columns = ["Группа", "Ответственный", "Всего", "% дозвона до человека",
                   "Успешные", "% успешных по дозвону"]
        missing = [name for name in columns if name not in header]
        if missing:
            raise ValueError("Отсутствуют колонки: " + ", ".join(missing))
        indexes = [header.index(name) for name in columns]
        for line, row in enumerate(rows, 2):
            project, owner, calls, rate, success, conversion = (row[i] for i in indexes)
            group = re.match(r"^\s*(\d+)\b", str(owner))
            if not project or not group:
                continue
            calls, success = int(calls or 0), int(success or 0)
            hits = round(calls * (rate or 0))
            if (not 0 <= success <= hits <= calls or
                    abs(hits - calls * (rate or 0)) > calls * .00005 + 1e-8 or
                    abs(success - hits * (conversion or 0)) > hits * .00005 + 1e-8):
                raise ValueError(f"Строка {line}: проверьте число звонков и проценты дозвона.")
            counts = totals[str(project).strip(), int(group[1])]
            counts[0] += calls
            counts[1] += hits
            counts[2] += success
    finally:
        book.close()
    if not totals:
        raise ValueError("В файле нет строк с номером группы в колонке «Ответственный».")
    return dict(totals)


def rates(counts):
    calls, hits, success = counts or (0, 0, 0)
    return (success / hits if hits else None, hits / calls if calls else None)


def ranked_rows(first, second, project, groups, metric):
    rows = [(g, rates(first.get((project, g)))[metric],
             rates(second.get((project, g)))[metric]) for g in groups]
    return sorted(rows, key=lambda row: (row[2] is None, -(row[2] or 0), row[0]))


def comparison_png(first, second, project, period):
    groups = {g for p, g in first.keys() | second.keys() if p == project}
    figure = Figure(figsize=(13, 2.8 + .78 * len(groups)), dpi=120)
    figure.subplots_adjust(left=.085, right=.985, bottom=.13, top=.75, wspace=.28)
    figure.text(.03, .92, project, fontsize=18, fontweight="bold", color="#182D41")
    figure.text(.03, .84, period + "   •   Срез 1 — Зарплаты   •   Срез 2 — Зарплаты 2.0", fontsize=12)
    for metric, axis in enumerate(figure.subplots(1, 2)):
        rows = ranked_rows(first, second, project, groups, metric)
        maximum = max((value or 0 for _, old, new in rows for value in (old, new)), default=0) or 1
        axis.set_title(["Конверсия по дозвону", "Дозвон до человека"][metric],
                       loc="left", fontweight="bold", fontsize=15, pad=12)
        labels = []
        for i, (group, old, new) in enumerate(rows):
            rank = 1 + sum(n is not None and n > new for _, _, n in rows) if new is not None else "—"
            labels.append(f"{rank}. Гр. {group}")
            for y, value, color, name in [(i-.18, old, "#5D7087", "Зарплаты"),
                                           (i+.18, new, "#007B75", "Зарплаты 2.0")]:
                width = (value or 0) / maximum
                axis.barh(y, width, height=.32, color=color)
                number = "нет данных" if value is None else f"{100*value:.2f}%".replace(".", ",")
                if width >= .53:
                    axis.text(.015, y, name, va="center", color="white", fontsize=10)
                    axis.text(width-.015, y, number, ha="right", va="center", color="white", fontsize=10)
                else:
                    axis.text(width+.012, y, f"{name} · {number}", va="center", fontsize=9)
            change = "—" if old is None or new is None else f"{100*(new-old):+.2f}".replace(".", ",")
            axis.text(1.05, i, change, va="center", fontsize=11)
        axis.set_yticks(range(len(labels)), labels)
        axis.set_xlim(0, 1.25)
        axis.set_ylim(len(labels)-.47, -.55)
        axis.set_xticks([])
        axis.tick_params(length=0)
        for spine in axis.spines.values():
            spine.set_visible(False)
    figure.text(.03, .045, "Места по срезу 2. Справа от полос — разница между срезами в процентных пунктах.", fontsize=11)
    output = io.BytesIO()
    figure.savefig(output, format="png")
    return output.getvalue()


def workbook(first, second, period):
    stream = io.BytesIO()
    book = xlsxwriter.Workbook(stream, {"in_memory": True, "strings_to_formulas": False,
                                       "strings_to_urls": False})
    title = book.add_format({"bold": True, "font_size": 17, "font_color": "#182D41"})
    head = book.add_format({"bold": True, "bg_color": "#E2ECF0", "text_wrap": True})
    percent = book.add_format({"num_format": "0.00%"})
    delta = book.add_format({"num_format": '+0.00;-0.00;0.00'})
    keys = first.keys() | second.keys()
    def project_order(project):
        number = re.match(r"^(\d+)", project)
        return (int(number[1]) if number else 10000, project)

    for index, project in enumerate(sorted({p for p, _ in keys}, key=project_order), 1):
        name = re.sub(r"[\[\]:*?/\\]", "-", project)
        name = re.sub(r"^\d+\.\s*", "", name)
        sheet = book.add_worksheet(f"{index}. {name}"[:31].rstrip("'"))
        sheet.hide_gridlines(2)
        sheet.set_column("A:L", 14)
        sheet.merge_range("A1:L1", project, title)
        sheet.write("A2", period + "   •   Рейтинг по срезу 2.0 среди номерных групп")
        groups = [g for p, g in keys if p == project]
        height = max(340, 90 + 60 * len(groups))
        start = 5 + (height + 19) // 20
        for metric, label in enumerate(["Конверсия по дозвону", "Дозвон до человека"]):
            offset = metric * 6
            rows = ranked_rows(first, second, project, groups, metric)
            sheet.write_row(start, offset, ["Группа", "Зарплаты", "Зарплаты 2.0", "Разница, п. п."], head)
            chart = book.add_chart({"type": "bar"})
            for i, (g, old, new) in enumerate(rows, 1):
                row = start + i
                rank = 1 + sum(n is not None and n > new for _, _, n in rows) if new is not None else None
                sheet.write(row, offset, f"{rank or '—'}. Гр. {g}")
                for col, value in enumerate((old, new), 1):
                    sheet.write(row, offset + col, value, percent)
                if old is not None and new is not None:
                    left = xlsxwriter.utility.xl_rowcol_to_cell(row, offset+1)
                    right = xlsxwriter.utility.xl_rowcol_to_cell(row, offset+2)
                    sheet.write_formula(row, offset+3, f"=({right}-{left})*100", delta, (new-old)*100)
            for col, color in [(2, "#007B75"), (1, "#5D7087")]:
                chart.add_series({"name": [sheet.name, start, offset+col],
                                  "categories": [sheet.name, start+1, offset, start+len(rows), offset],
                                  "values": [sheet.name, start+1, offset+col, start+len(rows), offset+col],
                                  "fill": {"color": color}, "border": {"none": True},
                                  "data_labels": {"value": True, "num_format": "0.00%", "position": "inside_end",
                                                  "font": {"color": "#FFFFFF", "bold": True}}})
            chart.set_title({"name": label})
            chart.set_y_axis({"reverse": True})
            chart.set_x_axis({"visible": False, "min": 0})
            chart.set_legend({"position": "bottom"})
            chart.set_size({"width": 585, "height": height})
            sheet.insert_chart(3, offset, chart)
    book.close()
    return stream.getvalue()
