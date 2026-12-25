"""Regression checks for the CRM conversation denominator. No Telegram connection."""
import io
import math
import unittest

import openpyxl
import pandas as pd

from salary_compare import conversation_counts, crm_percentages, read_totals, salary_totals


class ConversionTests(unittest.TestCase):
    def setUp(self):
        # Unequal volumes. Neither missed calls nor rejections define a conversation.
        self.frame = pd.DataFrame({
            "Группа": ["Проект", "Проект"],
            "Ответственный": ["1 группа", "1 группа"],
            "Всего": [125, 10], "Недозвон": [16, 0], "Отклонённых": [2, 1],
            "Успешные": [4, 1], "Не актуальные": [90, 8], "Перезвон": [6, 1],
            "% дозвона до человека": [0.8, 1.0], "% успешных по дозвону": [0.04, 0.1],
        })

    def test_weighted_totals(self):
        self.assertEqual(conversation_counts(self.frame).tolist(), [100, 10])
        totals = salary_totals(self.frame)
        self.assertAlmostEqual(totals.conversion, 500 / 110)
        self.assertAlmostEqual(totals.reach, 11000 / 135)

    def test_status_counts_take_priority_over_rounded_rate(self):
        frame = self.frame.iloc[:1].copy()
        frame["Всего"] = 30000
        frame["% дозвона до человека"] = 0.0033
        self.assertEqual(conversation_counts(frame).item(), 100)
        book = openpyxl.Workbook()
        book.active.append(list(frame.columns))
        book.active.append(frame.iloc[0].tolist())
        stream = io.BytesIO()
        book.save(stream)
        stream.seek(0)
        self.assertEqual(read_totals(stream)[("Проект", 1)], [30000, 100, 4])

    def test_older_export_and_localized_percentages(self):
        frame = self.frame.drop(columns=["Не актуальные", "Перезвон"])
        frame["% дозвона до человека"] = ["80,00%", "100%"]
        self.assertEqual(conversation_counts(frame).tolist(), [100, 10])

    def test_empty_denominators_are_distinct_from_zero_success(self):
        cr, reach = crm_percentages(pd.Series([0, 10, 10]), pd.Series([0, 0, 6]), pd.Series([0, 0, 0]))
        self.assertTrue(math.isnan(cr[0]) and math.isnan(cr[1]) and math.isnan(reach[0]))
        self.assertEqual((cr[2], reach[1], reach[2]), (0, 0, 60))
        self.assertTrue(math.isnan(crm_percentages(10, 0, 0)[0]))

    def test_impossible_counts(self):
        with self.assertRaises(ValueError):
            conversation_counts(self.frame.assign(Перезвон=200))
