import os
import unittest
from unittest.mock import patch

import pandas as pd

with patch.dict(os.environ, BOT_TOKEN='12345:ABCD'):
    import main


class TestEntries(unittest.TestCase):
    def test_all_below_target(self):
        rows = [(f'Оператор{chr(1040+i//10)}{chr(1040+i%10)} Тест', '47 группа', i, 100, 0, i / 100)
                for i in range(80)]
        rows += [('Граница Тест', '47 группа', 7999, 10000, 0, '79,99%'),
                 ('Число Тест', '47 группа', 79, 100, 0, 79),
                 ('Ровно Тест', '47 группа', 80, 100, 0, 0.8),
                 ('Выше Тест', '47 группа', 81, 100, 0, '81%'),
                 ('Пусто Тест', '47 группа', 0, 100, 100, 0),
                 ('Другой Тест', '17 группа', 70, 100, 0, 0.7)]
        df = pd.DataFrame(rows, columns=['Оператор','Ответственный','Всего заходов',
                                         'Всего звонков','Не удалось оценить','Всего заходов, %'])
        report = main.generate_zakhod_report_text(df, '47')
        regular = '\n'.join(main.split_text(report)).split('ЗОНА ВНИМАНИЯ')[1]
        with patch.object(main, 'rating_chart', return_value=b''):
            _, focus = main.focus_zakhod(df, 'Неделя', 'test')
        caption, _, rest = main.report_caption_parts(focus)
        for text in (regular, '\n'.join([caption, *rest])):
            self.assertIn('ниже 80% · 82 чел.', text)
            self.assertIn('79,99%', text)
            for name, *_ in rows[:82]:
                self.assertEqual(text.count(name), 1, (name,text[:170]))
            for name, *_ in rows[82:]:
                self.assertNotIn(name, text)
