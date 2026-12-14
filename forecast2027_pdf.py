"""Сборка PDF «Личный прогноз на 2027» из расчётов forecast2027.compute()."""
import os
from datetime import date

from fpdf import FPDF

import astro_calc as ac
import forecast2027 as f
import forecast2027_life as L

BG = (14, 18, 40)
GOLD = (201, 169, 106)
TEXT = (38, 38, 52)
SOFT = (110, 110, 130)
PAPER = (252, 250, 245)

SIGN_DAT = {}


class Doc(FPDF):
    def __init__(self):
        super().__init__(format="A4")
        self.set_auto_page_break(auto=True, margin=18)
        self.add_font("D", "", os.path.join(f.FONT_DIR, "DejaVuSans.ttf"))
        self.add_font("D", "B", os.path.join(f.FONT_DIR, "DejaVuSans-Bold.ttf"))
        self.add_font("D", "I", os.path.join(f.FONT_DIR, "DejaVuSans-Oblique.ttf"))
        self.set_margins(18, 16, 18)
        self.cover = True

    def header(self):
        if self.cover:
            return
        self.set_fill_color(*PAPER)
        self.rect(0, 0, 210, 297, "F")

    def footer(self):
        if self.cover:
            return
        self.set_y(-12)
        self.set_font("D", "", 7.5)
        self.set_text_color(*SOFT)
        self.cell(0, 6, f"Небосвод  ·  личный прогноз на {f.YEAR}  ·  стр. {self.page_no() - 1}", align="C", new_x="LMARGIN", new_y="NEXT")

    def h1(self, txt):
        if self.get_y() > 235:
            self.add_page()
        self.ln(2)
        self.set_font("D", "B", 17)
        self.set_text_color(*BG)
        self.multi_cell(0, 8, txt, new_x="LMARGIN", new_y="NEXT", align="L")
        self.set_draw_color(*GOLD)
        self.set_line_width(0.6)
        y = self.get_y() + 1
        self.line(18, y, 58, y)
        self.ln(5)

    def h2(self, txt):
        if self.get_y() > 245:
            self.add_page()
        self.ln(2)
        self.set_font("D", "B", 11.5)
        self.set_text_color(*BG)
        self.multi_cell(0, 6, txt, new_x="LMARGIN", new_y="NEXT", align="L")
        self.ln(1)

    def p(self, txt, size=9.8, italic=False, color=TEXT, after=2.2):
        self.set_font("D", "I" if italic else "", size)
        self.set_text_color(*color)
        self.multi_cell(0, 5.2, txt, new_x="LMARGIN", new_y="NEXT", align="L")
        self.ln(after)

    def box(self, txt, title=None):
        self.set_fill_color(244, 238, 224)
        self.set_draw_color(*GOLD)
        self.set_line_width(0.3)
        x, y = self.get_x(), self.get_y()
        self.set_font("D", "", 9.5)
        if title:
            self.set_font("D", "B", 9.5)
            self.set_text_color(*BG)
            self.multi_cell(174, 5.6, title, border="LTR", fill=True, new_x="LMARGIN", new_y="NEXT", align="L")
        self.set_font("D", "", 9.5)
        self.set_text_color(*TEXT)
        self.multi_cell(174, 5.4, txt, border="LBR" if title else 1, fill=True, new_x="LMARGIN", new_y="NEXT", align="L")
        self.ln(3)


def stars(n):
    return "★" * n + "☆" * (5 - n)


def sn(i):
    return f.SIGN_RU[i]


def build(chart, date_str, out_path):
    data = f.compute(chart, date_str)
    nm = data["moon"]
    ms = data["ms"]
    y, m_, d_ = (int(x) for x in date_str.split("-"))
    pdf = Doc()

    # ---- обложка
    pdf.add_page()
    pdf.set_fill_color(*BG)
    pdf.rect(0, 0, 210, 297, "F")
    pdf.set_text_color(*GOLD)
    pdf.set_font("D", "B", 12)
    pdf.set_y(40)
    pdf.cell(0, 8, "Н Е Б О С В О Д", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("D", "B", 34)
    pdf.set_text_color(255, 255, 255)
    pdf.set_y(95)
    pdf.cell(0, 16, "Ваш 2027 год", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("D", "", 14)
    pdf.set_text_color(*GOLD)
    pdf.cell(0, 10, "личный прогноз: деньги, отношения, работа, здоровье", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.set_y(150)
    pdf.set_font("D", "", 11)
    pdf.set_text_color(225, 225, 235)
    pdf.cell(0, 8, f"Дата рождения: {d_:02d}.{m_:02d}.{y}", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.set_y(262)
    pdf.set_font("D", "I", 9)
    pdf.set_text_color(150, 150, 170)
    pdf.cell(0, 6, "Рассчитано по ведической астрологии (джйотиш)", align="C")
    pdf.cover = False

    # ---- главное
    pts, sc = L.summary_points(data)
    pdf.add_page()
    pdf.h1("Главное о вашем годе")
    pdf.p("Это прогноз о том, какой будет ваша жизнь в 2027 году: когда легче, когда тяжелее, на что опираться и чего беречься. "
          "Он не предсказывает конкретных событий, а показывает фон и подсказывает, как им пользоваться.")
    pdf.box("\n".join("•  " + t for t in pts), title="Коротко о вашем годе")
    if nm["near_edge"]:
        pdf.p("Вы не указали время рождения, а ваша Луна стоит близко к границе знака. Если вы родились в другое время суток, "
              "часть выводов может немного сдвинуться. Для полной точности лучше знать время рождения.", italic=True, color=SOFT)

    # ---- этап жизни
    pdf.h1("Ваш жизненный этап")
    pdf.p("В джйотиш жизнь делится на длинные этапы, у каждого своя тема. Ниже тот, в котором вы находитесь в 2027 году, "
          "и более короткие периоды внутри него.")
    for md in data["dasha"]:
        p0 = md["planet"]
        t, plus, minus = L.STAGE[p0]
        pdf.h2(f"Большой этап: {t}")
        pdf.p(f"Что он вам даёт: {plus}. Чего остерегаться: {minus}.")
        for q, a, b, fa, fb in md["subs"]:
            if q == p0:
                pdf.p(f"До {f.fmt_jd(fb)} действует основная тема этого этапа, описанная выше.")
                continue
            t2, plus2, minus2 = L.STAGE[q]
            pdf.h2(f"С {f.fmt_jd(fa)} по {f.fmt_jd(fb)}: {t2}")
            pdf.p(f"{plus2.capitalize()}. Остерегайтесь: {minus2}.")

    # ---- три влияния
    pdf.add_page()
    pdf.h1("Три главных влияния года")
    pdf.p("Эти три планеты движутся медленно и задают общий фон на весь год. Для каждой показано, в какой теме жизни она работает и в какие даты.")
    pdf.h2("Рост и удача (Юпитер)")
    for a, b, s, h in data["slow"]["jupiter"]:
        pdf.p(L.planet_line("jupiter", a, b, h))
    rj = data["retro"]["jupiter"]
    if rj:
        pdf.p("С " + ", ".join(f"{f.fmt_date(a)} по {f.fmt_date(b)}" for a, b in rj) + " рост идёт медленнее: хорошее время "
              "пересмотреть и доработать, а не начинать с нуля.", italic=True, color=SOFT)
    pdf.h2("Проверка на прочность (Сатурн)")
    for a, b, s, h in data["slow"]["saturn"]:
        pdf.p(L.planet_line("saturn", a, b, h))
    rs = data["retro"]["saturn"]
    if rs:
        pdf.p("С " + ", ".join(f"{f.fmt_date(a)} по {f.fmt_date(b)}" for a, b in rs) + " полезно пересмотреть обязательства "
              "и не брать новых долгосрочных договорённостей без запаса.", italic=True, color=SOFT)
    pdf.h2("Неожиданные повороты (Раху)")
    for a, b, s, h in data["slow"]["rahu"]:
        pdf.p(L.planet_line("rahu", a, b, h))

    # ---- ретро
    pdf.h1("Когда лучше перепроверять документы и переписку")
    rm = data["retro"]["mercury"]
    pdf.p("Три-четыре раза в год наступают недели, когда чаще путаются документы, сообщения, сроки и техника. Это период ретроградного Меркурия. "
          "В эти даты перечитывайте договоры, не торопитесь с крупными покупками техники, возвращайтесь к незавершённому:")
    for a, b in rm:
        pdf.p(f"•  с {f.fmt_date(a)} по {f.fmt_date(b)}", after=1)
    rma = data["retro"]["mars"]
    if rma:
        pdf.p("")
        pdf.p("С " + ", ".join(f"{f.fmt_date(a)} по {f.fmt_date(b)}" for a, b in rma) + " энергия действия падает, растёт раздражение: "
              "не начинайте крупных стартов, не спорьте по мелочам, доводите до конца уже начатое.")

    # ---- затмения
    pdf.h1("Даты поворотов: затмения")
    pdf.p("Затмение — это точка, где в какой-то теме что-то заканчивается или становится видно скрытое. За две недели до и после даты "
          "не начинайте больших дел в этой теме, лучше завершайте и отпускайте.")
    for e in data["ecl"]:
        name, topics, grow, press, do = L.LIFE[e["house"]]
        kind = "солнечное" if e["type"] == "solar" else "лунное"
        t = f"В эти недели затрагивается тема: {name}. Что может проявиться: {topics}. Что делать: {do}."
        if e["hit"]:
            t += " Эта дата для вас особенно значима."
        pdf.h2(f"{e['date'].day} {f.MONTHS_GEN[e['date'].month - 1]} ({kind} затмение)")
        pdf.p(t)

    # ---- сферы
    pdf.add_page()
    pdf.h1("Четыре сферы жизни")
    for key in ("money", "love", "career", "health"):
        pdf.h2(L.SPH_SIGNAL[key])
        fr = sc[key]["frac"]
        pdf.p(L.SPH_TONE[key][L.tone(fr)])
        best = L.months_list(sc[key]["months"], True, 3)
        worst = L.months_list(sc[key]["months"], False, 3)
        if best:
            pdf.p("Лучше всего идёт в месяцы: " + ", ".join(L.mname(m) for m in best) + ".", size=9.5, after=1)
        if worst:
            pdf.p("Осторожнее в месяцы: " + ", ".join(L.mname(m) for m in worst) + ".", size=9.5)

    # ---- месяц за месяцем
    pdf.add_page()
    pdf.h1("Месяц за месяцем")
    pdf.p("Звёзды показывают, насколько месяц лёгкий по сравнению с другими месяцами именно вашего года: пять звёзд — самый поддерживающий, "
          "одна — самый требовательный. Это подсказка, когда действовать смелее, а когда беречь силы.", italic=True, color=SOFT)
    for mth in range(1, 13):
        stars_n, names, sun_h = data["months"][mth]
        mid = f.month_mid_jd(mth)
        sun_house = f.house_from(f.sign_idx(f.sid("sun", mid)), ms)
        mars_house = f.house_from(f.sign_idx(f.sid("mars", mid)), ms)
        focus = L.LIFE[sun_house]
        notes = []
        for pl, segs in data["slow"].items():
            for a, b, s, h in segs:
                if a.year == f.YEAR and a.month == mth and a != date(f.YEAR, 1, 1):
                    who = {"jupiter": "Юпитер", "saturn": "Сатурн", "rahu": "Раху"}[pl]
                    notes.append(f"{f.fmt_date(a)}: {who} переходит в новую тему, начинается этап «{L.LIFE[h][0]}».")
        for e in data["ecl"]:
            if e["date"].month == mth:
                notes.append(f"{f.fmt_date(e['date'])}: {'солнечное' if e['type'] == 'solar' else 'лунное'} затмение, тема «{L.LIFE[e['house']][0]}».")
        for a, b in data["retro"]["mercury"]:
            if (a.month, b.month) and (a.month == mth or b.month == mth or a.month < mth < b.month):
                notes.append(f"С {f.fmt_date(a)} по {f.fmt_date(b)}: перепроверяйте документы и переписку.")
        good = f.pick(data["days"], mth, True, 4)
        bad = f.pick(data["days"], mth, False, 3)
        if pdf.get_y() > 205:
            pdf.add_page()
        pdf.h2(f"{f.MONTHS_NOM[mth - 1]}  {stars(stars_n)}")
        if stars_n >= 4:
            tone = "Один из самых лёгких месяцев года: можно действовать смелее и начинать новое."
        elif stars_n == 3:
            tone = "Хороший месяц: лёгкие и непростые дни чередуются, выигрывает тот, кто выбирает моменты."
        elif stars_n == 2:
            tone = "Месяц ровный, без рывков: результат даёт регулярность, а не риск."
        else:
            tone = "Один из самых требовательных месяцев: берегите силы и откладывайте необратимые решения."
        best, worst = f.month_best_worst(mth, ms)
        sun_ok = sun_house in f.FAV["sun"]
        focus_txt = focus[2] if sun_ok else focus[3]
        extra = ""
        if best:
            extra += f" Легче всего идёт: {L.LIFE[best[0][1]][0]}."
        if worst:
            extra += f" Требует внимания: {L.LIFE[worst[0][1]][0]}."
        pdf.p(f"{tone} В центре внимания месяца: {focus[0]}. {L.cap(focus_txt)}.{extra} Что делать: {focus[4]}.")
        for n in notes[:3]:
            pdf.p("•  " + n, size=9, color=SOFT, after=1)
        pdf.p("Удачные дни для важных дел: " + ", ".join(f"{x['d'].day} ({f.WEEKDAYS[x['d'].weekday()]})" for x in good) +
              ".  Лучше отложить сложное: " + ", ".join(f"{x['d'].day} ({f.WEEKDAYS[x['d'].weekday()]})" for x in bad) + ".", size=9, after=3)

    # ---- итог
    pdf.add_page()
    pdf.h1("Как пользоваться прогнозом")
    pdf.p("1. Сначала прочитайте «Главное о вашем годе» и решите, на что вы опираетесь, а где нужна осторожность.")
    pdf.p("2. Откройте раздел «Месяц за месяцем» и отметьте в календаре удачные дни для важных дел и дни, когда лучше не начинать трудного.")
    pdf.p("3. Возвращайтесь к файлу в начале каждого месяца: он занимает пять минут и помогает планировать.")
    pdf.p("Прогноз построен по дате рождения и положению Луны. Он описывает фон и тенденции, а не предопределяет события: "
          "решение всегда за вами. Он не заменяет консультацию врача, юриста или финансового советника.")
    pdf.h2("Словарик для любопытных")
    for t, d in L.GLOSSARY:
        pdf.p(f"{t}: {d}", size=9, after=1.5)
    pdf.ln(4)
    pdf.p("Чтобы увидеть разбор глубже, откройте бот и отправьте дату, время и город рождения: Небосвод пришлёт расширенную карту, "
          "матрицу судьбы и прогноз на каждый день.")
    pdf.set_font("D", "B", 11)
    pdf.set_text_color(*GOLD)
    pdf.cell(0, 8, "t.me/nebosvod_astro_bot", align="C")

    pdf.output(out_path)
    return out_path
