import io
import tempfile
import unittest
from fractions import Fraction
from unittest.mock import patch
from zipfile import ZipFile

import openpyxl
import rank_control as rc


def sheet(calls=100, rank=1, groups=(47,34,41,42)):
    wb = openpyxl.Workbook()
    tab = wb.active
    tab.append(['ID','ФИО','Группа','Ответственный','Всего','Успешные','Не актуальные',
                'Перезвон','Смен','Категория 1-4','Последнее действие'])
    for g in groups:
        tab.append([g,'Тест Имя','4. Солянка прочее',f'{g} Группа',calls,
                    5 if g==47 else 3,calls-15 if g==47 else calls-13,0,1,rank,'2026-12-08 12:00:00'])
    buf=io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class TestRanks(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p=patch.object(rc,'DB',tmp.name+'/r.sqlite')
        p.start()
        self.addCleanup(p.stop)

    def test_exact(self):
        self.assertEqual(rc.margin(4,90,Fraction(1,25)),(9,0))
        self.assertEqual(rc.margin(4,100,Fraction(1,25)),(0,1))
        self.assertEqual([rc.cat(x,2) for x in range(2,9)], [1,1,2,2,3,3,4])

    def test_upload_and_reports(self):
        raw=sheet()
        archive=io.BytesIO()
        with ZipFile(archive,'w') as z:
            for d in range(1,9):
                if d!=4:
                    z.writestr(f'{d:02}.12.2026 - {d:02}.12.2026.xlsx',raw)
            z.writestr('04.12.2026 - 04.12.2026.xlsx',sheet(groups=(34,41,42)))
            z.writestr('07.12.2026 - 13.12.2026.xlsx',raw)
        # No record for the whole group means missing data, not a day off.
        rc.save(7,'47','a.zip',archive.getvalue())
        with self.assertRaises(ValueError):
            rc.load(7,'47')
        filename='04.12.2026 - 04.12.2026.xlsx'
        rc.save(7,'47',filename,raw)
        rc.save(7,'47',filename,raw)
        x=rc.load(7,'47')[3]['47']
        self.assertEqual((x['n'],x['seven'],x['p']),(8,(35,630),Fraction(14,360)))
        with self.assertRaises(ValueError):
            rc.load(8,'47')
        rc.save(7,'47','08.12.2026 - 08.12.2026.xlsx',sheet(200,4))
        self.assertEqual(rc.load(7,'47')[3]['47']['c'],900)
        for action in ('safe','trend','cut','edge','find','share','1','2','3','4'):
            self.assertTrue(rc.report(7,'47',action,True,False,lambda n:'@tester','@tester'))
        rc.options(7,'47',dict(gp=3.58))
        self.assertEqual(rc.load(7,'47')[3]['47']['p'],Fraction(358,10000))

    def test_no_double_count(self):
        rc.save(1,'47','01.12.2026 - 08.12.2026.xlsx',sheet(200,3))
        rc.save(1,'47','08.12.2026 - 08.12.2026.xlsx',sheet(200,3))
        x=rc.load(1,'47')[3]['47']
        self.assertEqual(x['c'],200)
        self.assertIsNone(x['p'])
        self.assertEqual(rc.report(1,'47','cut',False,True,lambda n:'@tester'),['@tester'])

    def test_copy_names(self):
        for suffix in (' (1)', '(2)', ' (1)(2)', ' （2）'):
            name='Зарплаты за период 01.12.2026 - 28.12.2026'+suffix+'.xlsx'
            self.assertEqual(rc.parse(name,sheet())[:2],('2026-12-28','month'))
        for name in ('28.12.2026 (1).xlsx','28_12_2026__28_12_2026(2).xlsx',
                     '2026-12-28.xlsx (1)', '28.12.20\u200b26(2).XLSX'):
            self.assertEqual(rc.parse(name,sheet())[:2],('2026-12-28','day'))
        for name in ('Зарплаты (2).xlsx','31.02.2026 (1).xlsx','01.12 - 28.12.2026.xlsx'):
            with self.assertRaises(rc.PeriodError):
                rc.period(name)

    def test_mixed_archive(self):
        buf=io.BytesIO()
        with ZipFile(buf,'w') as z:
            z.writestr('folder/01.12.2026 - 28.12.2026 (2).xlsx',sheet())
            z.writestr('report (1).xlsx',sheet())
        self.assertIn('report (1)',rc.save(1,'47','history (2).zip',buf.getvalue()))
        self.assertEqual(rc.load(1,'47')[3]['47']['c'],100)

    def test_low_conversion_mark(self):
        rc.save(1,'47','01.12.2026 - 08.12.2026.xlsx',sheet(500,2))
        def report(action='cut'):
            return '\n'.join(rc.report(1,'47',action,False,False,lambda n:'@tester'))
        for calls in (149,150):
            rc.save(1,'47','08.12.2026.xlsx',sheet(calls))
            self.assertIn('@tester',report())
            self.assertEqual('(пока не достиг 150 звонков)' in report(),calls<150)
            self.assertNotIn('@tester',report('cut34'))
        rc.save(1,'47','08.12.2026.xlsx',sheet(100))
        self.assertNotIn('@tester',report())

    def test_album_and_missing_dates(self):
        import asyncio
        from aiogram import Bot, Dispatcher
        from aiogram.types import Update
        from unittest.mock import AsyncMock

        async def run():
            bot=Bot('12345:ABCD')
            bot.session.make_request=AsyncMock(return_value=True)
            bot.download=AsyncMock(side_effect=lambda fid:io.BytesIO(sheet(150+int(fid))))
            dp=Dispatcher()
            rc.register_rank_control(dp,dict,lambda n,t:n)
            async def post(i,text=None,name=None,callback=None):
                user=dict(id=1,is_bot=False,first_name='Test')
                msg={'from':user,'message_id':i,'date':1700000000,'chat':dict(id=1,type='private'),'text':text}
                if name:
                    msg.update(media_group_id='batch' if i<6 else None,
                               document=dict(file_name=name,file_id=str(i),file_unique_id=str(i)))
                args={'message':msg}
                if callback:
                    args={'callback_query':{'id':str(i),'from':user,'chat_instance':'1','message':msg,'data':callback}}
                await dp.feed_update(bot,Update(update_id=i,**args))
            await post(1,'/ranks')
            await asyncio.gather(post(2,name='01.12.2026 - 08.12.2026 (1).xlsx'),
                                 post(3,name='08.12.2026 (2).xlsx'),
                                 post(5,name='b.xlsx'),post(4,name='a.xlsx'))
            self.assertEqual(rc.load(1,'47')[3]['47']['today']['c'],153)
            await post(6,'06.12.2026')
            await post(7,'07.12.2026')
            self.assertEqual([x.args[0] for x in bot.download.await_args_list],['2','3','4','5'])
            await post(8,callback='rk:47:cut:0:0')
            await post(9,name='08.12.2026.xlsx')
            self.assertEqual(rc.load(1,'47')[3]['47']['today']['c'],159)
            await bot.session.close()
        asyncio.run(run())

    def test_cut_only_lower_boundary_of_second_category(self):
        rc.save(1,'47','01.12.2026 - 08.12.2026.xlsx',sheet(500,2))
        rc.save(1,'47','08.12.2026.xlsx',sheet(149))
        data=rc.load(1,'47')
        x=data[3]['47']
        with patch.object(rc,'load',return_value=data):
            for points,n,visible in [(15,10,False),(16,10,False),(20,10,False),
                                     (47,20,False),(48,20,True),(25,10,True),
                                     (7,3,True),(3,1,True),(4,1,True)]:
                x.update(rank=points/n,cat=rc.cat(points,n),
                         moves=[rc.cat(points+r,n+1) for r in range(1,5)])
                for action in ('cut','cut34'):
                    for tags in (True,False):
                        lines=rc.report(1,'47',action,False,tags,lambda n:'@tester')
                        self.assertEqual('@tester' in ' '.join(lines),
                                         visible and (action=='cut' or x['cat']>=3),
                                         (points,n,action,tags))
