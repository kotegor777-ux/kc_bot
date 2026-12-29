"""Private operator reports. Persist only reporting columns, never raw uploads."""
import asyncio
import io
import json
import logging
import os
import re
import sqlite3
import zipfile
import unicodedata
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta
from fractions import Fraction

import openpyxl
from aiogram import F
from aiogram.filters import Command, StateFilter
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from salary_compare import _counts

TITLE = "📊 Управление рангами"
GROUPS = ("17", "29", "47")
PEERS = {"4": {"34","41","42","47"}, "5": {"11","17","29"}}
DB = os.getenv("KC_RANK_DB", "kc_ranks.sqlite3")
DEFAULT = dict(minimum=150, idle=30, target=3.8, gp=0)
LOCK = asyncio.Lock()


class Mode(StatesGroup):
    upload = State()
    query = State()
    config = State()


def db():
    con = sqlite3.connect(DB, timeout=15)
    con.execute("CREATE TABLE IF NOT EXISTS reports(owner INTEGER,g TEXT,d TEXT,kind TEXT,data TEXT,PRIMARY KEY(owner,g,d,kind))")
    return con


class PeriodError(ValueError):
    """The uploader can supply a period without uploading the file again."""


def clean_filename(name):
    name = unicodedata.normalize("NFKC", name or "")
    name = "".join(c for c in name if unicodedata.category(c) != "Cf")
    return re.sub(r"(?:\s*\(\s*\d{1,3}\s*\))+$", "", name.strip()).strip()


def period(name):
    text = re.sub(r"\.xlsx$", "", clean_filename(name), flags=re.I)
    text = clean_filename(text)
    # Telegram clients may replace dots or spaces with underscores.
    sep = r"\s*[._/-]\s*"
    tokens = re.findall(rf"(?<!\d)(\d{{4}}{sep}\d{{1,2}}{sep}\d{{1,2}}|"
                        rf"\d{{1,2}}{sep}\d{{1,2}}{sep}\d{{4}})(?!\d)", text)
    if len(tokens) not in (1, 2):
        raise PeriodError("Не удалось определить период.")
    if len(tokens)==1 and re.search(r"(?<!\d)\d{1,2}[._/]\d{1,2}\s*[-–—]", text.replace(tokens[0], "")):
        raise PeriodError("Укажите год в обеих датах.")
    try:
        dates = []
        for token in tokens:
            parts = list(map(int,re.split(sep,token)))
            dates.append(date(*(parts if parts[0]>999 else parts[::-1])))
    except ValueError as exc:
        raise PeriodError("Проверьте календарные даты.") from exc
    if dates[-1] < dates[0]:
        raise PeriodError("Конец периода раньше начала.")
    return dates[0], dates[-1]


def parse(name, data):
    start, end = period(name)
    if start != end and start != end.replace(day=1):
        return None
    with zipfile.ZipFile(io.BytesIO(data)) as book:
        if sum(x.file_size for x in book.infolist()) > 96*1024**2:
            raise ValueError("Слишком большая таблица после распаковки.")
    grouped = defaultdict(dict)
    seen = set()
    with closing(openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)) as book:
        sheet = book["Проекты"] if "Проекты" in book else book.active
        it = sheet.values
        headers = [str(x).strip().replace("–","-") for x in next(it)]
        required = {"ID","ФИО","Ответственный","Смен","Группа","Всего","Успешные","Категория 1-4"}
        if not required.issubset(headers) or not ("% дозвона до человека" in headers or
                {"Не актуальные","Перезвон"}.issubset(headers)):
            raise ValueError("Пришлите «Зарплаты за период» с рангом, сменами и статусами.")
        for values in it:
            row = dict(zip(headers, values))
            match = re.match(r"\s*(\d+)\s+группа\b", str(row["Ответственный"]), re.I)
            if not match or not row["ID"]:
                continue
            g = match[1]
            if g not in PEERS["4"] | PEERS["5"]:
                continue
            uid = str(row["ID"])
            if uid in seen:
                raise ValueError("Повтор ID внутри одного среза.")
            seen.add(uid)
            calls, contacts, wins = _counts(row)
            shifts = int(row["Смен"] or 0)
            if not shifts and not calls:
                continue
            rank = float(str(row["Категория 1-4"]).replace(",","."))
            if not 1 <= rank <= 4 or not 1 <= shifts <= (end-start).days+1:
                raise ValueError("Проверьте даты, смены и ранги.")
            gp = str(row["Группа"]).strip().split(".")[0]
            last = str(row.get("Последнее действие") or "")
            grouped[g][uid] = dict(name=str(row["ФИО"]).split("(")[0].strip(), gp=gp,
                n=shifts, points=round(rank*shifts), c=calls, d=contacts, w=wins, last=last)
    return end.isoformat(), "day" if start==end else "month", grouped


def save(owner, group, name, data):
    name = clean_filename(name)
    undated = []
    files = {}
    skipped = 0

    def add(filename, raw):
        nonlocal skipped
        result = parse(filename, raw)
        if not result:
            skipped += 1
            return
        day, kind, groups = result
        for g, ops in groups.items():
            key = (g,day,kind)
            if key in files and files[key] != ops:
                raise ValueError(f"Два разных среза за {day} для группы {g}. Оставьте один.")
            files[key] = ops

    if name.lower().endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            items = [x for x in archive.infolist() if clean_filename(x.filename).lower().endswith(".xlsx")
                     and not x.filename.startswith("__MACOSX/") and not x.filename.split("/")[-1].startswith((".", "~"))]
            if len(items)>100 or sum(x.file_size for x in items)>120*1024**2:
                raise ValueError("Разделите архив на части до 100 таблиц и 120 МБ.")
            for x in items:
                filename = x.filename.split("/")[-1]
                try:
                    add(filename,archive.read(x))
                except PeriodError:
                    undated.append(filename[:90])
        if undated and not files:
            raise ValueError("В ZIP нет срезов с понятными датами. Отправьте отдельно с датой в подписи: "+undated[0])
    elif name.lower().endswith(".xlsx"):
        add(name,data)
    if not files:
        raise ValueError("Нужны дневные XLSX или срез с первого числа месяца. Недельные файлы не подходят.")
    with closing(db()) as con, con:
        con.executemany("INSERT OR REPLACE INTO reports VALUES (?,?,?,?,?)",
            [(owner,*key,json.dumps(value,ensure_ascii=False)) for key,value in files.items()])
    included = sorted(set(k[0] for k in files if k[0] in GROUPS))
    return (f"Группы: {', '.join(included) or 'только данные ГП'}. Для {group}: "
            f"{sum(k[0]==group and k[2]=='day' for k in files)} дневных, "
            f"{sum(k[0]==group and k[2]=='month' for k in files)} месячных. Пропущено периодов: {skipped}."
            + (f"\nНе загружено из-за дат: {len(undated)}. Отправьте отдельно с датой в подписи: "
               + ", ".join(undated[:3]) if undated else ""))


def options(owner,g,settings=None):
    with closing(db()) as con, con:
        if settings is not None:
            con.execute("INSERT OR REPLACE INTO reports VALUES (?,?, '', 'cfg',?)",(owner,g,json.dumps(settings)))
        row = con.execute("SELECT data FROM reports WHERE owner=? AND g=? AND kind='cfg'",(owner,g)).fetchone()
        return dict(DEFAULT,**(json.loads(row[0]) if row else {}))


def cat(points,n):
    return min(4,(2*points+n-1)//(2*n))


def pct(w,d):
    return f"{100*w/d:.2f}%".replace(".",",") if d else "—"


def margin(w,d,p):
    # Strictly above the benchmark, including when exactly on the line.
    return max(0,(w*p.denominator-1)//p.numerator-d), max(0,(d*p.numerator-w*p.denominator)//(p.denominator-p.numerator)+1)


def stamp(row):
    try:
        return datetime.fromisoformat(row["last"])
    except (ValueError, KeyError):
        return None


def load(owner,g):
    cfg = options(owner,g)
    with closing(db()) as con:
        end = con.execute("SELECT max(d) FROM reports WHERE owner=? AND g=? AND kind!='cfg'",(owner,g)).fetchone()[0]
        if not end:
            raise ValueError("Сначала загрузите «Зарплаты» за день и с начала месяца.")
        dt = date.fromisoformat(end)
        start = dt.replace(day=1)
        history = {}
        for group, day, kind, raw in con.execute("SELECT g,d,kind,data FROM reports WHERE owner=? AND d BETWEEN ? AND ? ORDER BY d",
                (owner,(dt-timedelta(days=90)).isoformat(),end)):
            history[group,date.fromisoformat(day),kind] = json.loads(raw)
    daily = {day:r for (grp,day,k),r in history.items() if grp==g and k=="day"}
    months = {day:r for (grp,day,k),r in history.items() if grp==g and k=="month" and day>=start}
    anchor = max(months,default=start-timedelta(days=1))
    month = {i:x.copy() for i,x in months.get(anchor,{}).items()}
    today = daily.get(dt,{})
    # If the same day is in both reports never count it twice.
    day = anchor+timedelta(days=1)
    while day<=dt:
        if day not in daily:
            raise ValueError(f"Нет среза {day:%d.%m}. Добавьте его или свежий месячный файл.")
        for i,x in daily[day].items():
            if i not in month:
                month[i]=x.copy()
            else:
                for k in ('n','points','c','w','d'):
                    month[i][k]+=x[k]
        day+=timedelta(days=1)
    latest = max((stamp(x) for x in today.values() if stamp(x)),default=None)
    totals = {}
    def benchmark(gp,day):
        if gp not in PEERS:
            return None
        key = gp,day
        if key not in totals:
            w=d=0
            for grp in PEERS[gp]:
                part=history.get((grp,day,'day'))
                if not part:
                    return None
                for x in part.values():
                    if x['gp']==gp:
                        w+=x['w']
                        d+=x['d']
            totals[key]=(w,d)
        return totals[key]

    for i,x in month.items():
        x['rank']=x['points']/x['n']
        x['cat']=cat(x['points'],x['n'])
        x['today']=today.get(i,{})
        time=stamp(x['today'])
        x['idle']=None if not time or not latest else (latest-time).total_seconds()>=60*cfg['idle']
        x['next']=[(x['points']+r)/(x['n']+1) for r in range(1,5)]
        x['moves']=[cat(x['points']+r,x['n']+1) for r in range(1,5)]
        seq=[]
        for offset in range(91):
            day=dt-timedelta(days=offset)
            if day not in daily:
                break
            if i in daily[day]:
                seq.append((day,daily[day][i]))
            if len(seq)==7:
                break
        x['seq']=seq
        x['p']=None
        if len(seq)!=7:
            continue
        x['seven']=(sum(y['w'] for _,y in seq),sum(y['d'] for _,y in seq))
        if cfg['gp']:
            p=Fraction(str(cfg['gp']))/100
        else:
            samples=[benchmark(y['gp'],day) for day,y in seq]
            if None in samples:
                continue
            wins,contacts=map(sum,zip(*samples))
            if not 0<wins<contacts:
                continue
            p=Fraction(wins,contacts)
        if x['seven'][1]:
            x['p']=p
            x['margin']=margin(*x['seven'],p)
    return dt,latest,cfg,month,daily,anchor


def keyboard(g, action='', show=False, tags=False):
    def btn(label, name, group=g, flag=False, short=False):
        return InlineKeyboardButton(text=label,callback_data=f"rk:{group}:{name}:{int(flag)}:{int(short)}")
    rows=[[btn(('✓ ' if v==g else '')+v,'home',v) for v in GROUPS],
          [btn("🔴 Кого отпустить","cut"),btn("⚠️ Пограничники","edge")],
          [btn("🛡 Запас дозвонов","safe"),btn("🔍 Поиск","find")],
          [btn(str(i)+" кат.",str(i)) for i in range(1,5)],
          [btn("📈 Динамика","trend"),btn("📊 Доля звонков","share")],
          [btn("📥 Загрузить Excel / ZIP","upload"),btn("⚙️ Настройки","cfg")],
          [InlineKeyboardButton(text="🏷 Загрузить базу тегов",callback_data="rank_tags_upload")]]
    if action in ('cut','cut34','edge','safe','1','2','3','4'):
        controls=[btn('С цифрами' if tags else 'Только теги',action,g,show,not tags)]
        if action in ('cut','cut34'):
            controls.append(btn('Добавить пограничных 2 → 3' if action=='cut34' else 'Только 3–4', 'cut' if action=='cut34' else 'cut34',g,show,tags))
            controls.append(btn('Скрыть неактивных' if show else 'Включить неактивных',action,g,not show,tags))
        rows.insert(0,controls)
    return InlineKeyboardMarkup(inline_keyboard=rows)


def daily_line(x):
    y=x['today']
    if not y:
        return 'нет в дневном срезе'
    flag={None:"нет времени",True:"пауза",False:""}[x['idle']]
    time=stamp(y)
    return f"{y['c']} зв. / {y['w']} усп. / {pct(y['w'],y['d'])} " + (time.strftime('%H:%M') if time else '') + ' '+flag


def reserve(x):
    if not x['p']:
        if 'seven' not in x:
            return f"в непрерывной истории {len(x['seq'])}/7 смен"
        w,d=x['seven']
        return f"{pct(w,d)} · "+("нужна средняя ГП" if d else "нет дозвонов")
    left,need=x['margin']
    w,d=x['seven']
    return (f"{w}/{d} = {pct(w,d)} · ГП {float(x['p'])*100:.3f}% · запас {left} дозв."
            + (f" · нужно {need} успешных подряд" if need else ''))


def report(owner,g,action,show,tags,lookup,query=''):
    dt,latest,cfg,month,daily,anchor=load(owner,g)
    lines=[f"Группа {g} · 01–{dt:%d.%m.%Y}"+(latest.strftime(' · срез %H:%M') if latest else '')]
    if dt==anchor and any(i in month and (x['c']>month[i]['c'] or
            (stamp(x) and stamp(month[i]) and stamp(x)>stamp(month[i]))) for i,x in daily.get(dt,{}).items()):
        lines.append('Дневной срез новее месячного. Для актуальных категорий обновите месячный файл.')
    if dt not in daily:
        lines.append('Нет дневного среза на последнюю дату.')
    elif set(daily[dt])-set(month):
        lines.append('В дневном срезе есть новые ID. Обновите месячный файл.')
    if anchor<dt:
        lines.append('Ранги дополнены из дневных файлов. Сверяйте с месячным срезом.')
    if action in ('safe','find','edge'):
        lines.append('До средней ГП, не прогноз потери ранга. '+(
            f"Порог вручную {cfg['gp']}%." if cfg['gp'] else "ГП по группам направления за даты 7 смен."))
    if action=='share':
        for title,items in [('За месяц',month.values()),('За день по месячному рангу',[x for x in month.values() if x['today']])]:
            sums=[sum((x if title=='За месяц' else x['today'])['c'] for x in items if x['cat']==k) for k in range(1,5)]
            lines.append(title)
            lines.extend(f"{k} кат. · {v} из {sum(sums)} · {pct(v,sum(sums))}" for k,v in enumerate(sums,1))
        return lines
    if action=='trend':
        lines.append('Доля звонков 1-го ранга по дням (ранг смены)')
        for day,ops in sorted(daily.items()):
            if day.month!=dt.month:
                continue
            total=sum(x['c'] for x in ops.values())
            first=sum(x['c'] for x in ops.values() if x['points']==1)
            lines.append(f"{day:%d.%m} · {first}/{total} · {pct(first,total)}")
        return lines if dt in daily else lines+['Загрузите дневные файлы.']
    if action in ('cut','cut34'):
        if not daily.get(dt):
            raise ValueError(f"Пришлите дневной срез за {dt:%d.%m.%Y}.")
        scope = '3–4 категории и пограничные 2 → 3' if action=='cut' else '3–4 категории'
        lines.append(f"{scope} · конверсия до {cfg['target']}% включительно · любой объём. "
                     f"Пауза от {cfg['idle']} мин относительно среза. Статус смены уточните.")
    if action=='edge':
        lines.append('Переход за следующую смену или расстояние до границы ≤ 0,10. Прогноз по рангу следующей смены.')
    results=[]
    for uid,x in month.items():
        name=x['name']
        tag=lookup(name) or name.split()[0]
        if tag and tag!=name and re.fullmatch(r'[A-Za-z0-9_]{5,32}',tag):
            tag='@'+tag
        if not tag.startswith('@'):
            tag=name.split()[0]
        key=(x['rank'],name)
        line=f"{tag} · {x['rank']:.2f} · {daily_line(x)}"
        y=x['today']
        if action in ('cut','cut34'):
            if not y or not y['d'] or (not show and x['idle'] is True):
                continue
            # Only the lower-performance boundary of category 2 matters here.
            at_risk = x['cat']==2 and (x['rank']>=2.4 or max(x['moves'])>=3)
            if x['cat']<3 and not (action=='cut' and at_risk):
                continue
            rate=100*y['w']/y['d']
            if rate>cfg['target']:
                continue
            early = y['c'] < cfg['minimum']
            category = '2 (риск перехода в 3)' if at_risk else str(x['cat'])
            line=f"Кат. {category} · {line.rstrip()}"
            if early:
                line += f" (пока не достиг {cfg['minimum']} звонков)"
            key=(early,-x['cat'],rate,-y['c'],name)
        elif action=='edge':
            moves=[f"{i} → {v:.2f} (кат. {k})" for i,(v,k) in enumerate(zip(x['next'],x['moves']),1) if k!=x['cat']]
            if not moves and min(abs(x['rank']-v) for v in (1.5,2.5,3.5))>0.100001:
                continue
            line+='\n'+(' · '.join(moves) or 'За одну смену категория сохранится')+'\n'+reserve(x)
        elif action=='safe':
            key=(x.get('margin',(float('inf'),))[0],name)
            line=f"{tag} · {x['rank']:.2f} · {reserve(x)}"
        elif action=='find':
            q=query.strip().casefold().lstrip('@')
            if not q or not (q in name.casefold() or q==tag.casefold().lstrip('@') or uid==q):
                continue
            line=(f"{name} · {tag} · ID {uid}\nКат. {x['cat']} · ранг {x['rank']:.2f} · {x['n']} смен · {x['c']} зв. · {pct(x['w'],x['d'])}"
                  f"\nЗа день: {daily_line(x)}\n7 смен: {reserve(x)}\nРанг смены → средний: "
                  +' / '.join(f"{i} → {v:.2f}" for i,v in enumerate(x['next'],1))
                  +'\nПоследние смены (дата / ранг): '+', '.join(f"{day:%d.%m} / {y['points']}" for day,y in x['seq']))
        elif str(x['cat'])!=action:
            continue
        results.append((key,tag if tags else line))
    if not results:
        return lines+['Нет совпадений по фильтру.']
    items=[s for _,s in sorted(results)]
    if tags:
        return [' '.join(items)]
    label={'cut':'Проседающие','cut34':'Проседающие','edge':'Пограничники','safe':'Запас без успешных','find':'Операторы'}.get(action,action+' категория')
    return lines+[f"{label} · {len(items)}"]+items


def register_rank_control(dp,get_tags,resolve):
    async def send(message,owner,g,action,show=False,tags=False,query=''):
        mapping=get_tags()
        try:
            lines=await asyncio.to_thread(report,owner,g,action,show,tags,lambda name:resolve(name,mapping),query)
        except ValueError as exc:
            lines=[str(exc)]
        chunk=''
        for line in lines:
            if len(chunk)+len(line)>3400:
                await message.answer(chunk)
                chunk=''
            chunk+=line+'\n'
        await message.answer(chunk,reply_markup=keyboard(g,action,show,tags))

    @dp.message(Command("ranks"))
    @dp.message(F.text==TITLE)
    async def enter(message,state):
        await state.clear()
        await state.set_state(Mode.upload)
        await state.update_data(rank_group="47")
        await message.answer("Управление рангами · группа 47. Выберите группу или отправьте месячный и дневной XLSX прямо сюда, по одному или несколько сразу.",reply_markup=keyboard("47"))

    @dp.callback_query(F.data.startswith("rk:"))
    async def choose(call,state):
        await call.answer()
        _,g,action,show,tags=call.data.split(':')
        if g not in GROUPS:
            return
        if (await state.get_data()).get("rank_group") != g:
            await state.clear()
        await state.set_state(Mode.upload)
        await state.update_data(rank_group=g)
        owner=call.from_user.id
        if action in ('upload','find','cfg'):
            await state.set_state(dict(upload=Mode.upload,find=Mode.query,cfg=Mode.config)[action])
            await state.update_data(rank_group=g)
            cfg=options(owner,g)
            prompt=dict(upload="Отправьте XLSX с начала месяца и дневные «Зарплаты» по одному, несколько сразу или в ZIP. Номера копий (1), (2) допустимы. В имени или подписи к XLSX укажите день либо обе даты с годом. Срез группы за ту же дату заменяется целиком. Для 7 смен нужны все дни, включая выходные. Недельные файлы пропускаются. Теги — через «Настройки» главного меню.",
                find="Введите фамилию, ID или @тег.",
                cfg=f"Отправьте четыре числа через пробел: порог пометки по звонкам (не фильтр), порог конверсии %, пауза в минутах, средняя ГП % (0 — авто по полным группам 34/41/42/47 или 11/17/29).\nСейчас: {cfg['minimum']} {cfg['target']} {cfg['idle']} {cfg['gp']}")[action]
            await call.message.answer(f"Группа {g}. "+prompt,reply_markup=keyboard(g))
        elif action=='home':
            await call.message.answer("Группа "+g,reply_markup=keyboard(g))
        else:
            await send(call.message,owner,g,action,show=='1',tags=='1')

    # Keep only Telegram references, never spreadsheet bytes in the FSM.
    albums = {}
    locks = defaultdict(asyncio.Lock)

    async def import_document(message,g,file_id,name):
        try:
            async with LOCK:
                data=await message.bot.download(file_id)
                return True, await asyncio.to_thread(save,message.from_user.id,g,name,data.read())
        except ValueError as exc:
            return False, "Не сохранено. "+str(exc)[:180]
        except Exception:
            logging.exception("Ошибка импорта рангов")
            return False, "Не удалось загрузить файл. Проверьте формат XLSX или ZIP."

    def prompt(queue):
        return (f"Уточните период для «{queue[0][1]}». Осталось файлов: {len(queue)}. "
                "Напишите день 28.12.2026 или диапазон 01.12.2026 - 28.12.2026. "
                "Повторно отправлять файл не нужно. Чтобы пропустить его, напишите «пропустить».")

    rank_states = StateFilter(Mode.upload,Mode.query,Mode.config)

    @dp.message(rank_states,F.document)
    async def upload(message,state):
        owner=message.from_user.id
        g=(await state.get_data()).get("rank_group")
        if g not in GROUPS:
            return
        batch=[message]
        if message.media_group_id:
            key=(owner,g,message.media_group_id)
            if key in albums:
                albums[key].append(message)
                return
            albums[key]=batch
            try:
                await asyncio.sleep(0.8)
            finally:
                albums.pop(key,None)
        async with locks[owner]:
            context=await state.get_data()
            if context.get('rank_group')!=g:
                await message.answer("Группа изменилась. Отправьте файлы ещё раз в нужной группе.")
                return
            pending=context.get('pending_rank_files',[])
            notes=[]
            for item in sorted(batch,key=lambda m:m.message_id):
                doc=item.document
                name=clean_filename(doc.file_name or "report.xlsx")
                label=name[:80]
                if (doc.file_size or 0)>20*1024**2:
                    notes.append(f"{label} · больше 20 МБ")
                    continue
                if not name.lower().endswith(('.xlsx','.zip')):
                    if doc.mime_type=='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet':
                        name+='.xlsx'
                    else:
                        notes.append(f"{label} · нужен XLSX или ZIP")
                        continue
                if name.lower().endswith('.xlsx'):
                    try:
                        period(name)
                    except PeriodError:
                        name=(item.caption or "")+".xlsx"
                        try:
                            period(name)
                        except PeriodError:
                            pending.append((doc.file_id,label))
                            continue
                ok,text=await import_document(item,g,doc.file_id,name)
                notes.append(f"{'✅' if ok else '❌'} {label} · {text[:225]}")
            if (await state.get_data()).get('rank_group')==g:
                await state.set_state(Mode.upload)
                await state.update_data(pending_rank_files=pending)
            if pending:
                notes.append(prompt(pending))
            else:
                notes.append("Можно отправить ещё файлы или выбрать отчёт.")
            await message.answer("\n".join(notes),reply_markup=keyboard(g))

    @dp.message(Mode.upload,F.text)
    async def date_reply(message,state):
        async with locks[message.from_user.id]:
            context=await state.get_data()
            pending=context.get("pending_rank_files",[])
            if not pending:
                await message.answer("Пришлите XLSX по одному или вместе. ZIP тоже подходит.")
                return
            g=context["rank_group"]
            file_id,label=pending[0]
            if message.text.strip().casefold()=="пропустить":
                text="Пропущено: "+label
            else:
                try:
                    period(message.text)
                except PeriodError as exc:
                    await message.answer(f"{exc} Пример: 28.12.2026 или 01.12.2026 - 28.12.2026.")
                    return
                ok,text=await import_document(message,g,file_id,message.text+".xlsx")
                if not ok:
                    await message.answer(text+"\n"+prompt(pending))
                    return
            pending=pending[1:]
            await state.update_data(pending_rank_files=pending)
            await message.answer(text+("\n"+prompt(pending) if pending else ""),reply_markup=keyboard(g))

    @dp.message(Mode.query,F.text)
    async def search(message,state):
        g=(await state.get_data())['rank_group']
        await send(message,message.from_user.id,g,'find',query=message.text)

    @dp.message(Mode.config,F.text)
    async def configure(message,state):
        g=(await state.get_data())['rank_group']
        try:
            a,b,c,d=message.text.replace(',','.').replace('%','').split()
            cfg=dict(minimum=int(a),target=float(b),idle=int(c),gp=float(d))
            if not (0<=cfg['minimum']<=50000 and 0<=cfg['target']<=100 and 1<=cfg['idle']<=1440 and 0<=cfg['gp']<100):
                raise ValueError
        except ValueError:
            await message.answer("Пример: 150 3,8 30 3,58")
            return
        options(message.from_user.id,g,cfg)
        await state.set_state(Mode.upload)
        await message.answer("Настройки сохранены для группы "+g,reply_markup=keyboard(g))
