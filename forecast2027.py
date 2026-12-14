"""Личный прогноз на 2027 год: PDF по дате рождения (джйотиш, сидерический зодиак).

Считается только по дате рождения и положению Луны: Юпитер, Сатурн, Раху/Кету,
затмения, периоды (даша и подпериод), общий фон каждого месяца, благоприятные
и осторожные даты по таре (расстояние от накшатры Луны).
Без времени рождения точность по Луне до знака: если Луна у границы знака,
в файле стоит оговорка.
"""
import os
from datetime import date, timedelta

import astro_calc as ac
import channel_content as chn

YEAR = 2027
HERE = os.path.dirname(os.path.abspath(__file__))
FONT_DIR = os.path.join(HERE, "fonts")

MONTHS_NOM = ["Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль", "Август",
              "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"]
MONTHS_GEN = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
              "сентября", "октября", "ноября", "декабря"]
WEEKDAYS = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
SIGN_RU = ac.SIGNS  # Овен ... Рыбы
PLANET_RU = {"sun": "Солнце", "moon": "Луна", "mars": "Марс", "mercury": "Меркурий",
             "jupiter": "Юпитер", "venus": "Венера", "saturn": "Сатурн", "rahu": "Раху", "ketu": "Кету"}

# ---------------------------------------------------------------- тексты

# дом от натальной Луны: (название сферы, что в неё входит, что делать)
HOUSE = {
    1: ("вы сами, тело, самоощущение", "здоровье, образ, внутренний тонус, начало собственных дел",
        "займитесь собой: режим сна, питание, обновление образа, то дело, которое вы откладывали «до себя»"),
    2: ("деньги и ресурсы", "доход, накопления, семья, речь, то, что вы цените",
        "наведите порядок в бюджете, назовите свою цену и поговорите о деньгах прямо"),
    3: ("инициатива и ближний круг", "смелость, поездки, переписка, братья и сёстры, обучение руками",
        "делайте конкретные шаги, пишите, предлагайте, учитесь новому навыку"),
    4: ("дом, семья, внутренний покой", "жильё, родители, душевное равновесие, недвижимость",
        "обустройте дом, решите вопрос с жильём, найдите время для семьи и тишины"),
    5: ("творчество, любовь, дети", "романы, радость, дети, хобби, вдохновение, учителя",
        "делайте то, что приносит радость, развивайте творческое дело, не откладывайте свидания и игру"),
    6: ("работа, быт, здоровье, соперники", "ежедневный труд, служба, долги, привычки, болезни и их лечение",
        "наладьте режим, закройте долги и хвосты, возьмите работу на себя там, где это даёт результат"),
    7: ("отношения и партнёрство", "брак, деловые союзы, клиенты, договоры, значимый человек рядом",
        "ведите переговоры, оформляйте договорённости, пересматривайте сами условия союзов"),
    8: ("перемены, общие ресурсы, глубина", "общие деньги, кредиты, наследство, кризисы, скрытое",
        "будьте осторожны с кредитами и чужими деньгами, разбирайтесь в том, что копилось, и не спешите с необратимым"),
    9: ("смысл, учёба, дальние дороги", "путешествия, учителя, вера, образование, удача и покровители",
        "учитесь, ездите, ищите наставника, пишите и делитесь знанием"),
    10: ("дело, карьера, репутация", "профессия, статус, видимость, отношения с руководством",
         "заявляйте о себе в профессии, берите ответственность, показывайте результат"),
    11: ("доход, друзья, цели", "прибыль, круг общения, исполнение желаний, старшие братья и сёстры",
         "расширяйте круг, просите и принимайте поддержку, ставьте цели и считайте деньги по плану"),
    12: ("уединение, расходы, отпускание", "траты, сон, ретриты, дальние страны, подсознание, потери и освобождение",
         "берегите силы, не копите усталость, отдавайте лишнее и берите паузы"),
}

HOUSE_HEALTH = {1: 1, 6: 1, 8: 1, 12: 1}
SPHERE_HOUSES = {
    "money": {2: "доход и ресурсы", 11: "прибыль", 8: "чужие и общие деньги", 5: "вложения и удача"},
    "love": {7: "партнёрство", 5: "романтика", 4: "дом и покой", 1: "вы в отношениях"},
    "career": {10: "карьера", 6: "ежедневная работа", 11: "доход от дела", 3: "инициатива"},
    "health": {1: "тело", 6: "болезни и режим", 8: "кризисы", 12: "истощение"},
}
SPHERE_TITLE = {"money": "Деньги", "love": "Любовь и семья", "career": "Работа и дело", "health": "Здоровье и силы"}

# благоприятные дома от Луны в классической гочаре
FAV = {
    "sun": {3, 6, 10, 11}, "mars": {3, 6, 11}, "mercury": {2, 4, 6, 8, 10, 11},
    "jupiter": {2, 5, 7, 9, 11}, "venus": {1, 2, 3, 4, 5, 8, 9, 11, 12}, "saturn": {3, 6, 11},
    "rahu": {3, 6, 10, 11},
}

DASHA = {
    "ketu": ("отпускание и внутренний поиск",
             "ясность о том, что больше не нужно, интуиция, интерес к глубокому и духовному",
             "ощущение «выпадения» из жизни, рассеянность; не принимайте необратимых решений в усталости"),
    "venus": ("любовь, красота и комфорт",
              "рост отношений, деньги через людей и творчество, желание обустроить жизнь",
              "излишества, траты на удовольствия, зависимость от чужого одобрения"),
    "sun": ("самореализация и роль",
            "видимость, признание, уверенность, связь с руководством и значимыми фигурами",
            "гордость, борьба за главенство, перегрузка сердца и спины"),
    "moon": ("чувства, дом и люди",
             "забота, семья, популярность, интуиция, внимание к себе",
             "перепады настроения, зависимость от чужих мнений, колебания дохода"),
    "mars": ("действие и энергия",
             "смелость, конкретные шаги, победы, недвижимость, спорт",
             "спешка, ссоры, перегрев и травмы; сначала остыть, потом отвечать"),
    "rahu": ("большие желания и перемены",
             "резкие возможности, новые страны и технологии, нестандартные пути, быстрый рост",
             "иллюзии и тревога, соблазн срезать путь; проверяйте все обещания, свои тоже"),
    "jupiter": ("рост и смысл",
                "обучение, учителя, везение, дети, расширение дохода и круга",
                "избыток, самоуверенность, растянутость; рост нужно подкреплять планом"),
    "saturn": ("труд и зрелость",
               "дисциплина, прочные результаты, карьера через упорство, ответственность",
               "усталость, ограничения, одиночество; результат приходит медленно, зато держится"),
    "mercury": ("ум, слово, торговля",
                "учёба, переговоры, деловые связи, письмо, заработок на знаниях и информации",
                "суета и нервы, поспешные подписи; проверяйте текст перед отправкой"),
}

SATURN_NAMED = {
    12: "Это первый этап «саде-сати»: Сатурн входит в зону вашей Луны. Идёт перестройка привычного, учитесь экономить силы и не раздувать расходы.",
    1: "Это пик «саде-сати»: Сатурн стоит на вашей Луне. Время самой серьёзной внутренней работы: больше порядка, меньше суеты, поддержка здоровья.",
    2: "Это завершающий этап «саде-сати»: Сатурн выходит из зоны Луны. Тема денег и речи требует дисциплины, зато итог закрепляется надолго.",
    8: "Сатурн в восьмом от Луны, это «аштама-шани»: возможны затяжные дела, давление и усталость. Берегите здоровье, не берите больших кредитов и обязательств без запаса.",
    4: "Сатурн в четвёртом от Луны, период «ардхаштама»: внимание к дому, семье и внутреннему покою, не откладывайте отдых.",
}

SUN_MONTH_FAV = "Месяц идёт легче обычного: солнце стоит в благоприятной для вас зоне, действовать проще."
SUN_MONTH_NEUT = "Месяц обычный по фону: берите результат ровной работой, а не рывком."

NUM_YEAR = {
    1: "Год начала: новые проекты, самостоятельность, смелые решения. Начинайте то, что давно зрело.",
    2: "Год союзов: терпение, партнёрства, дипломатия, мягкое продвижение к цели.",
    3: "Год выражения: слово, творчество, общение, видимость. Показывайте себя и своё дело.",
    4: "Год основ: система, труд, документы, прочный фундамент. Результат придёт, если не спешить.",
    5: "Год перемен: поездки, новые люди, смена формата. Гибкость выигрывает у жёсткого плана.",
    6: "Год дома и ответственности: семья, забота, красота, обустройство жизни и отношений.",
    7: "Год внутренней работы: учёба, анализ, уединение, глубокие ответы. Меньше суеты, больше смысла.",
    8: "Год масштаба: деньги, власть, реальный результат. Крупные решения в карьере и финансах.",
    9: "Год завершения: подведение итогов, отпускание старого, подготовка нового цикла.",
}

# ---------------------------------------------------------------- расчёты


def jd_of(d, hour=6):
    return ac.to_jd(d.year, d.month, d.day, hour, 0)


def fmt_jd(jd):
    y, m, d = ac.jd_to_ymd(jd)
    return f"{d} {MONTHS_GEN[m - 1]} {y}"


def fmt_date(d):
    return f"{d.day} {MONTHS_GEN[d.month - 1]}"


def sid(planet, jd):
    if planet == "sun":
        t = ac.sun_longitude(jd)
    elif planet == "moon":
        t = ac.moon_longitude(jd)
    elif planet == "rahu":
        t = ac.north_node_longitude(jd)
    elif planet == "ketu":
        t = ac.north_node_longitude(jd) + 180
    else:
        t = ac.planet_longitude(planet, jd)
    return ac.sidereal_lon(t, jd)


def sign_idx(lon):
    return int(ac.norm360(lon) // 30)


def house_from(sign, moon_sign):
    return ((sign - moon_sign) % 12) + 1


def natal_moon(chart):
    jd = chart["birth_jd"]
    lon = ac.sidereal_lon(ac.moon_longitude(jd), jd)
    nak = ac.nakshatra_of(lon)
    nak_idx = ac.NAKSHATRAS.index(nak["name"])
    near_edge = min(lon % 30, 30 - lon % 30) < 7
    return {"lon": lon, "sign": sign_idx(lon), "nak": nak["name"], "nak_idx": nak_idx,
            "pada": nak["pada"], "near_edge": near_edge and not chart.get("has_time")}


def segments(planet, moon_sign):
    """Участки 2027 года с постоянным знаком: [(начало, конец, знак, дом)]."""
    start = date(YEAR, 1, 1)
    res = []
    prev = None
    for i in range(366 if YEAR % 4 == 0 else 365):
        d = start + timedelta(days=i)
        s = sign_idx(sid(planet, jd_of(d)))
        if prev is None or s != prev[2]:
            if prev:
                res[-1][1] = d - timedelta(days=1)
            res.append([d, date(YEAR, 12, 31), s, house_from(s, moon_sign)])
        prev = res[-1]
    return res


def retro_periods(planet):
    start = date(YEAR - 0, 1, 1)
    out, cur = [], None
    for i in range(0, 372):
        d = date(YEAR, 1, 1) + timedelta(days=i - 3)
        r = ac.is_retrograde(planet, jd_of(d))
        if r and cur is None:
            cur = d
        elif not r and cur is not None:
            out.append((cur, d - timedelta(days=1)))
            cur = None
    if cur:
        out.append((cur, date(YEAR, 12, 31)))
    ys, ye = date(YEAR, 1, 1), date(YEAR, 12, 31)
    return [(max(a, ys), min(b, ye)) for a, b in out if b >= ys and a <= ye]


def dasha_for_year(chart, moon_lon):
    """Махадаша и подпериоды (антардаши) с пересечением 2027 года."""
    tl = ac.dasha_timeline(chart["birth_jd"], moon_lon, 120)
    ys, ye = ac.to_jd(YEAR, 1, 1, 0, 0), ac.to_jd(YEAR + 1, 1, 1, 0, 0)
    mahas = [(p, s, e) for p, s, e in tl if e > ys and s < ye]
    out = []
    for p, s, e in mahas:
        full_start = e - ac.DASHA_YEARS[p] * ac.DASHA_YEAR_DAYS
        i = ac.DASHA_ORDER.index(p)
        cur = full_start
        subs = []
        for k in range(9):
            q = ac.DASHA_ORDER[(i + k) % 9]
            ln = ac.DASHA_YEARS[p] * ac.DASHA_YEARS[q] / 120 * ac.DASHA_YEAR_DAYS
            a, b = cur, cur + ln
            cur = b
            if b > ys and a < ye and b > chart["birth_jd"]:
                subs.append((q, max(a, ys), min(b, ye), a, b))
        out.append({"planet": p, "start": s, "end": e, "subs": subs})
    return out


def month_mid_jd(m):
    return jd_of(date(YEAR, m, 15))


WEIGHT = {"jupiter": 3, "saturn": 3, "rahu": 2, "sun": 1, "mars": 1, "mercury": 1, "venus": 1}


def month_score(m, moon_sign):
    """Оценка месяца 1-5 по благоприятности планет от Луны, Юпитер и Сатурн весомее.
    Берём не середину месяца, а три точки (1-е, 15-е, 28-е), чтобы поймать смену знака."""
    pts = [date(YEAR, m, 1), date(YEAR, m, 15), date(YEAR, m, 28)]
    total = sum(WEIGHT.values()) * len(pts)
    got, names = 0, set()
    for d in pts:
        jd = jd_of(d)
        for p, w in WEIGHT.items():
            h = house_from(sign_idx(sid(p, jd)), moon_sign)
            if h in FAV[p]:
                got += w
                names.add(PLANET_RU[p])
    frac = got / total
    stars = 0  # звёзды расставляются позже относительно других месяцев года
    sun_h = house_from(sign_idx(sid("sun", month_mid_jd(m))), moon_sign)
    return frac, sorted(names), sun_h


def relative_stars(months):
    """Звёзды 1-5 по месту месяца среди других месяцев ЭТОГО года (не абсолютная шкала)."""
    vals = [v[0] for v in months.values()]
    lo, hi = min(vals), max(vals)
    out = {}
    for m, (frac, names, sun_h) in months.items():
        st = 3 if hi == lo else 1 + round(4 * (frac - lo) / (hi - lo))
        out[m] = (st, names, sun_h)
    return out


def month_best_worst(m, moon_sign):
    """Сфера, где месяц идёт легче всего (дом благоприятной планеты) и где труднее."""
    jd = month_mid_jd(m)
    best, worst = [], []
    for p in ("jupiter", "venus", "mercury", "saturn", "mars", "rahu"):
        h = house_from(sign_idx(sid(p, jd)), moon_sign)
        (best if h in FAV[p] else worst).append((p, h))
    return best, worst


def tara_name(t):
    return {1: "джанма", 2: "сампат", 3: "випат", 4: "кшема", 5: "пратьяри",
            6: "садхана", 7: "найдхана", 8: "митра", 9: "парама-митра"}[t]


def day_table(nak_idx, moon_sign):
    days = []
    d0 = date(YEAR, 1, 1)
    for i in range(365):
        d = d0 + timedelta(days=i)
        jd = jd_of(d)
        ml = sid("moon", jd)
        n = int(ml // (360 / 27))
        tara = (n - nak_idx) % 9 + 1
        h = house_from(sign_idx(ml), moon_sign)
        elong = ac.norm360(ac.moon_longitude(jd) - ac.sun_longitude(jd))
        days.append({"d": d, "nak": ac.NAKSHATRAS[n], "tara": tara, "h": h, "waxing": elong < 180})
    return days


def pick(days, month, good=True, n=4, gap=3):
    pool = [x for x in days if x["d"].month == month]
    if good:
        pool = [x for x in pool if x["tara"] in (2, 4, 6, 8, 9) and x["h"] != 8]
        pool.sort(key=lambda x: (not x["waxing"], x["tara"] not in (9, 2), x["d"]))
    else:
        pool = [x for x in pool if x["tara"] in (3, 5, 7) or x["h"] == 8]
        pool.sort(key=lambda x: (x["h"] != 8, x["tara"] != 7, x["d"]))
    chosen = []
    for x in pool:
        if all(abs((x["d"] - y["d"]).days) >= gap for y in chosen):
            chosen.append(x)
        if len(chosen) >= n:
            break
    return sorted(chosen, key=lambda x: x["d"])


def compute(chart, date_str):
    nm = natal_moon(chart)
    ms = nm["sign"]
    data = {"moon": nm, "ms": ms}
    data["slow"] = {p: segments(p, ms) for p in ("jupiter", "saturn", "rahu")}
    data["ketu"] = segments("ketu", ms)
    data["dasha"] = dasha_for_year(chart, nm["lon"])
    data["retro"] = {p: retro_periods(p) for p in ("mercury", "venus", "mars", "jupiter", "saturn")}
    data["months"] = relative_stars({m: month_score(m, ms) for m in range(1, 13)})
    data["days"] = day_table(nm["nak_idx"], ms)
    # затмения
    natal_pts = {}
    for k in ("sun", "moon", "rising"):
        p = chart.get(k)
        if p:
            natal_pts[k] = ac.SIGNS.index(p["sign"]) * 30 + p["deg"] + 0.5
    ecl = []
    for y, m, d, typ, lon in ac.ECLIPSES:
        if y != YEAR:
            continue
        jd = ac.to_jd(y, m, d, 12, 0)
        s = sign_idx(ac.sidereal_lon(lon, jd))
        hit = None
        for name, pl in natal_pts.items():
            dd = abs(ac.norm360(lon - pl))
            dd = 360 - dd if dd > 180 else dd
            if dd <= 5:
                hit = name
                break
        ecl.append({"date": date(y, m, d), "type": typ, "sign": s, "house": house_from(s, ms), "hit": hit})
    data["ecl"] = ecl
    y, m, d = (int(x) for x in date_str.split("-"))
    data["num"] = ac.personal_year_number(d, m, YEAR)
    return data


# ---------------------------------------------------------------- тексты для планет


def jupiter_text(h):
    t, what, act = HOUSE[h]
    if h in FAV["jupiter"]:
        return (f"Юпитер в {h}-м доме от вашей Луны поддерживает сферу «{t}»: {what}. "
                f"Здесь проще расти, получать помощь и находить возможности. Что делать: {act}.")
    return (f"Юпитер в {h}-м доме от вашей Луны не даёт лёгкого роста в сфере «{t}»: {what}. "
            f"Возможны растянутость, лишние обещания и избыток. Держите план и не расширяйтесь без расчёта. Что делать: {act}.")


def saturn_text(h):
    t, what, act = HOUSE[h]
    base = ""
    if h in SATURN_NAMED:
        base = SATURN_NAMED[h] + " "
    if h in FAV["saturn"]:
        return (base + f"Сатурн в {h}-м доме от Луны работает на вас в сфере «{t}»: дисциплина превращается в результат, "
                f"трудности отступают. Что делать: {act}.")
    return (base + f"Сатурн проверяет сферу «{t}» на прочность: {what}. Темп замедляется, всё держится на терпении и порядке. "
            f"Что делать: {act}, но без спешки.")


def rahu_text(h):
    t, what, act = HOUSE[h]
    opp = ((h + 5) % 12) + 1
    to = HOUSE[opp][0]
    if h in FAV["rahu"]:
        return (f"Раху в {h}-м доме от Луны усиливает сферу «{t}» в хорошую сторону: смелые шаги здесь окупаются. "
                f"Кету стоит напротив, в «{to}»: там идёт отпускание и усталость от суеты.")
    return (f"Раху в {h}-м доме от Луны раскачивает сферу «{t}»: желание большего, неожиданные повороты, соблазн срезать путь. "
            f"Проверяйте обещания и документы. Кету напротив, в «{to}»: там идёт отпускание лишнего.")


def eclipse_text(e):
    t, what, act = HOUSE[e["house"]]
    kind = "Солнечное" if e["type"] == "solar" else "Лунное"
    s = (f"{kind} затмение выпадает на {e['house']}-й дом от вашей Луны, сфера «{t}». "
         f"Это время, когда здесь вскрывается скрытое и ставятся точки. Новых больших начинаний в эту тему "
         f"лучше не запускать примерно за две недели до и после, а завершать и отпускать.")
    if e["hit"]:
        nm = {"sun": "вашему Солнцу", "moon": "вашей Луне", "rising": "вашему восходящему знаку"}[e["hit"]]
        s += f" Затмение стоит близко к {nm}, поэтому отзывается сильнее обычного."
    return s


# ---------------------------------------------------------------- сферы


def sphere_lines(key, data):
    out = []
    ms = data["ms"]
    houses = SPHERE_HOUSES[key]
    for pl, segs in data["slow"].items():
        for a, b, s, h in segs:
            if h in houses:
                span = f"с {fmt_date(a)} по {fmt_date(b)}" if (a, b) != (date(YEAR, 1, 1), date(YEAR, 12, 31)) else "весь год"
                good = h in FAV[pl]
                out.append((pl, span, h, good))
    return out


def sphere_text(key, data):
    lines = sphere_lines(key, data)
    if not lines:
        return ("Крупные планеты в этом году не стоят в домах этой сферы. Значит, она развивается ровно и без больших рывков: "
                "результат дают регулярность и внимание, а не события.")
    parts = []
    for pl, span, h, good in lines:
        what = SPHERE_HOUSES[key][h]
        if good:
            parts.append(f"{span.capitalize()}: {PLANET_RU[pl]} в {h}-м доме от Луны ({what}). Поддержка есть: действуйте, но без лишнего риска.")
        else:
            parts.append(f"{span.capitalize()}: {PLANET_RU[pl]} в {h}-м доме от Луны ({what}). Тут нужна осторожность и запас прочности.")
    return " ".join(parts)


# ---------------------------------------------------------------- тизер для бота


def teaser(chart, date_str):
    d = compute(chart, date_str)
    nm = d["moon"]
    m = d["dasha"][0] if d["dasha"] else None
    jup = d["slow"]["jupiter"][0]
    sat = d["slow"]["saturn"][0]
    lines = [f"Ваша Луна в накшатре {nm['nak']}, знак Луны: {SIGN_RU[nm['sign']]}."]
    if m:
        lines.append(f"Сейчас у вас большой период {PLANET_RU[m['planet']]}: {DASHA[m['planet']][0]}.")
    lines.append(f"Юпитер в 2027 начинает год в {jup[3]}-м доме от вашей Луны ({HOUSE[jup[3]][0]}).")
    lines.append(f"Сатурн начинает год в {sat[3]}-м доме ({HOUSE[sat[3]][0]}).")
    return "\n".join(lines)
