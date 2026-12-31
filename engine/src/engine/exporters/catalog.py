"""Catálogo de exportadores por nombre. Un formato nuevo es una entrada más."""

import io
import json
import re
from collections.abc import Callable
from datetime import date
from html import escape
from typing import Any

import polars as pl
import xlsxwriter
from openpyxl import load_workbook
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION
from pptx.util import Pt

from .. import service
from ..core.states import NO_ANSWER, NOT_APPLICABLE, NOT_ASKED
from ..core.study import Dataset
from ..core.waves import period_title, resolve_period
from ..readers.spss import study as real
from ..readers.spss.consent import HIDDEN
from ..readers.spss.reader import hide_contacts
from ..techniques.tables import box_label
from . import spss

NAVY, TEAL, BLUE, CONTEXT, MUTED = "#121b5a", "#14a19e", "#3346b8", "#a3a9c2", "#585f7d"
MONTHS = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"]


def es(value: float, digits: int = 1) -> str:
    text = f"{abs(value):,.{digits}f}".translate(str.maketrans(",.", ".,"))
    return ("−" if round(value, digits) < 0 else "") + text


def month(wave: str) -> str:
    """Ola o trimestre: «Nov 2026», «T4 2026»."""
    if wave[4] == "T":
        return f"{wave[4:]} {wave[:4]}"
    return f"{MONTHS[int(wave[4:]) - 1]} {wave[:4]}"


def excel_tables(req: service.TablesRequest) -> bytes:
    return write_tables(service.banner_tables(req)["tables"], period_title(req.wave, req.period), service.dataset(req.study).synthetic)


def sheet_name(position: int, question: str) -> str:
    """Excel admite 31 caracteres y prohíbe algunos signos."""
    return f"T{position} {re.sub(r"[\[\]:*?/\\']", "_", question)[:26]}"


def write_tables(tables: list[dict[str, Any]], period: str, synthetic: bool = True) -> bytes:
    buffer = io.BytesIO()
    book = xlsxwriter.Workbook(buffer, {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False})
    head = book.add_format({"bold": True, "bg_color": NAVY, "font_color": "white", "text_wrap": True, "align": "center", "valign": "vcenter"})
    base, bold = book.add_format({"num_format": "#,##0", "font_color": MUTED}), book.add_format({"bold": True})
    title = book.add_format({"bold": True, "font_size": 14, "font_color": NAVY})
    marks = book.add_format({"font_color": "#0b7a78", "font_size": 9})
    number = {(d, b): book.add_format({"num_format": "0.0" if d == 1 else "0.00", "bold": b}) for d in (1, 2) for b in (True, False)}
    index = book.add_worksheet("Índice")
    index.set_column(0, 0, 60)
    index.write(0, 0, f"Tablas de banner · {period}{" · datos sintéticos" if synthetic else ""}", title)
    for i, table in enumerate(tables):
        name = sheet_name(i + 1, table["id"])
        index.write_url(i + 2, 0, f"internal:'{name}'!A1", string=table["title"])
        sheet = book.add_worksheet(name)
        sheet.set_column(0, 0, 30)
        sheet.set_column(1, 2 * len(table["columns"]), 8)
        sheet.write(0, 0, table["title"], title)
        sheet.set_row(2, 48)
        for c, col in enumerate(table["columns"]):
            sheet.merge_range(2, 1 + 2 * c, 2, 2 + 2 * c, f"{col['group']}\n{col['label']}\n({col['letter']})", head)
            for r, key in enumerate(("n", "weighted", "effective")):
                sheet.write_number(3 + r, 1 + 2 * c, col[key], base)
            if col["low_base"]:
                sheet.write(3, 2 + 2 * c, "(!)", marks)
        for r, label in enumerate(("Casos sin ponderar", "Base ponderada", "Base efectiva")):
            sheet.write(3 + r, 0, label, base)
        for r, row in enumerate(table["rows"]):
            sheet.write(6 + r, 0, row["label"], bold if row["net"] else None)
            for c, cell in enumerate(row["cells"]):
                if cell["suppressed"]:
                    sheet.write(6 + r, 1 + 2 * c, "*")
                    continue
                digits = 2 if row["kind"] in ("mean", "sd", "se") else 1
                sheet.write_number(6 + r, 1 + 2 * c, cell["value"], number[digits, row["net"]])
                note = cell["trend"] + "".join(m["letter"] for m in cell["marks"])
                if note:
                    sheet.write(6 + r, 2 + 2 * c, note, marks)
        end = 7 + len(table["rows"])
        for i2, note in enumerate(["Mayúscula: valor mayor que la columna indicada, 95%. Minúscula: 90%. Dos colas, base efectiva.",
                                   "▲ ▼ frente a la ola de referencia al 95%; con punto, al 90%.", "(!) Base con advertencia. * Base insuficiente: el dato se oculta."]):
            sheet.write(end + i2, 0, note)
        sheet.freeze_panes(3, 1)
    book.close()
    return buffer.getvalue()


def _rows(q: service.Query) -> pl.DataFrame:
    """Las encuestas del periodo, con el peso que usan los cálculos."""
    waves = resolve_period([w for w in service.dataset(q.study).waves if w in q.waves], q.wave, q.period)
    if not waves:
        raise service.NotFound("La ola pedida no está disponible.")
    return service.period_rows(q, waves, q.wave)


def _hidden(ds: Dataset) -> list[str]:
    consent = None if ds.synthetic else real.consent(ds.key)
    return consent.hide if consent else []


def _client_columns(q: service.Query) -> tuple[pl.DataFrame, list[tuple[str, str, list[Any]]]]:
    """Nombre, etiqueta y valores. En un estudio real, todas las variables no excluidas con sus etiquetas de respuesta."""
    ds, df = service.dataset(q.study), _rows(q)
    texts = {NO_ANSWER: "No sabe o no responde", NOT_APPLICABLE: "No aplica", NOT_ASKED: "No se preguntó"}
    if ds.synthetic:
        middle = [(v.name, v.label, [texts.get(x, x) if isinstance(x, int) else x for x in df[v.column].to_list()]) for v in ds.variables]
    else:
        hide, denied, middle = set(_hidden(ds)), df["denied"].to_list(), []
        for c in spss.stack([real.processed(q.study, w) for w in df["wave"].unique(maintain_order=True)]):
            values = [v.strftime("%d-%m-%Y") if hasattr(v, "strftime") else c.labels.get(v, v) for v in c.values.to_list()]
            middle.append((c.name, c.label, [HIDDEN if no else v for v, no in zip(values, denied, strict=True)] if c.name in hide else values))
    return df, [("ID", "Identificador", df["id"].to_list()), ("OLA", "Ola", df["wave"].to_list()), *middle, ("PESO", "Peso usado", df["weight"].to_list())]


def excel_client(q: service.Query) -> bytes:
    """Una fila por encuestado. Quien no autoriza compartir sus datos lleva ocultas las variables elegidas. Requiere permiso por publicación."""
    df, columns = _client_columns(q)
    buffer = io.BytesIO()
    book = xlsxwriter.Workbook(buffer, {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False})
    head = book.add_format({"bold": True, "bg_color": NAVY, "font_color": "white", "text_wrap": True})
    sheet, words = book.add_worksheet("Base"), book.add_worksheet("Diccionario")
    for c, (name, label, values) in enumerate(columns):
        sheet.write(0, c, f"{label} ({name})", head)
        for r, value in enumerate(values):
            if isinstance(value, str):
                sheet.write_string(r + 1, c, value)
            elif value is not None:
                sheet.write_number(r + 1, c, value)
        words.write_row(c + 1, 0, [name, label])
    sheet.set_column(0, len(columns) - 1, 18)
    sheet.freeze_panes(1, 1)
    sheet.autofilter(0, 0, df.height, len(columns) - 1)
    words.write_row(0, 0, ["Variable", "Etiqueta"], head)
    words.set_column(0, 1, 40)
    book.close()
    return buffer.getvalue()


def spss_base(q: service.Query) -> bytes:
    """Una fila por encuesta, para el equipo: incluye comentarios. Nunca se publica al cliente."""
    ds = service.dataset(q.study)
    df = _rows(q)
    columns = _spss_synthetic(ds, df) if ds.synthetic else spss.stack([real.processed(q.study, w) for w in df["wave"].unique(maintain_order=True)])
    if not columns or any(len(c.values) != df.height for c in columns):
        raise ValueError("La base de la ola no coincide con los casos calculados. Vuelva a generar el entregable.")
    return spss.write([*columns, *spss.derived(ds, df, _hidden(ds))], f"Base procesada, {period_title(q.wave, q.period)}")


def _spss_synthetic(ds: Dataset, df: pl.DataFrame) -> list[spss.Column]:
    states = {float(NO_ANSWER): "No sabe o no responde", float(NOT_APPLICABLE): "No aplica", float(NOT_ASKED): "No se preguntó"}
    out = [spss.Column("ID", "Identificador", df["id"].cast(pl.String))]
    for v in ds.variables:
        x = df[v.column]
        if v.kind == "text":
            out.append(spss.Column(v.name, v.label, pl.Series([None if t is None else hide_contacts(t) for t in x.to_list()], dtype=pl.String)))
        elif v.kind == "cat" and x.dtype == pl.String:
            codes = {t: i + 1.0 for i, t in enumerate(dict.fromkeys([*ds.options.get(v.column, []), *x.unique().drop_nulls().sort().to_list()]))}
            out.append(spss.Column(v.name, v.label, x.replace_strict(codes, default=None, return_dtype=pl.Float64), {i: t for t, i in codes.items()}))
        else:
            out.append(spss.Column(v.name, v.label, x.cast(pl.Float64), states, list(states)))
    return out


def _rgb(color: str) -> RGBColor:
    return RGBColor.from_string(color[1:].upper())


def _text(slide, x, y, w, h, text: str, size: int, bold=False, color="#151a3d") -> None:
    frame = slide.shapes.add_textbox(Pt(x * .75), Pt(y * .75), Pt(w * .75), Pt(h * .75)).text_frame
    frame.word_wrap = True
    for i, line in enumerate(text.split("\n")):
        p = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
        run = p.add_run()
        run.text, run.font.size, run.font.bold, run.font.name = line, Pt(size * .75), bold, "IBM Plex Sans"
        run.font.color.rgb = _rgb(color)


def _rect(slide, x, y, w, h, color: str) -> None:
    shape = slide.shapes.add_shape(1, Pt(x * .75), Pt(y * .75), Pt(w * .75), Pt(h * .75))
    shape.fill.solid()
    shape.fill.fore_color.rgb = _rgb(color)
    shape.line.fill.background()


def _chart(slide, kind, data, box, colors: list[str], point: tuple[int, str] | None = None):
    chart = slide.shapes.add_chart(kind, *(Pt(v * .75) for v in box), data).chart
    chart.has_legend = len(colors) > 1
    if chart.has_legend:
        chart.legend.position, chart.legend.include_in_layout = XL_LEGEND_POSITION.BOTTOM, False
        chart.legend.font.size = Pt(13)
    chart.value_axis.visible = chart.value_axis.has_major_gridlines = False
    chart.category_axis.tick_labels.font.size = Pt(14)
    plot = chart.plots[0]
    plot.gap_width, plot.has_data_labels = 60, True
    plot.data_labels.number_format, plot.data_labels.number_format_is_linked = "0.0", False
    plot.data_labels.font.size, plot.data_labels.font.bold = Pt(14), True
    plot.data_labels.position = XL_LABEL_POSITION.OUTSIDE_END
    for series, color in zip(plot.series, colors):
        series.format.fill.solid()
        series.format.fill.fore_color.rgb = _rgb(color)
        series.invert_if_negative = False
    if point:
        fill = plot.series[0].points[point[0]].format.fill
        fill.solid()
        fill.fore_color.rgb = _rgb(point[1])
    return chart


def powerpoint(q: service.Query) -> bytes:
    deck = Presentation()
    deck.slide_width, deck.slide_height = Pt(960), Pt(540)
    module = service.dataset(q.study).module
    (_cex_slides if module == "CEX" else _bht_slides)(deck, q)
    buffer = io.BytesIO()
    deck.save(buffer)
    return buffer.getvalue()


def indicators(ds: Dataset) -> list[tuple[str, str, str, str]]:
    """Clave, nombre, medida y unidad de los indicadores que el estudio puede calcular."""
    out = []
    if "nps" in ds.cuts:
        out.append(("nps", "NPS", "net", ""))
    if "sat" in ds.cuts:
        low, high = ds.cuts["sat"].top
        out += [("csat", f"CSAT, Top {high - low + 1} Box", "top", "%"), ("net", "Satisfacción neta", "net", "")]
    if "ces" in ds.cuts:
        out.append(("ces", "CES, favorable", "top", "%"))
    return out


def _cex_slides(deck, q: service.Query) -> None:
    ds = service.dataset(q.study)
    d = service.cex_dashboard(q)
    cards, shown = d["cards"], indicators(ds)
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    _rect(slide, 0, 0, 1280, 12, NAVY)
    key = "nps" if "nps" in cards else shown[0][0]
    _, name, field, unit = next(i for i in shown if i[0] == key)
    lead, change = cards[key], cards[key].get("delta")
    if lead["suppressed"]:
        _text(slide, 56, 48, 1160, 60, f"Base insuficiente para mostrar {name}", 34, True)
    else:
        where = month(q.wave) if q.period == "wave" else period_title(q.wave, q.period)
        headline = f"El {name} llega a {es(lead[field])}{unit} en {where}" if key != "net" else f"La satisfacción neta llega a {es(lead[field])}"
        if change:
            headline += f", {es(abs(change['difference']))} puntos {'más' if change['difference'] >= 0 else 'menos'} que en {'la ola anterior' if q.period == 'wave' else 'el periodo anterior'}"
        _text(slide, 56, 48, 1160, 100, headline, 34, True)
        series = "nps" if key == "nps" else "top"
        last = [t for t in d["trend"] if t[series] is not None][-6:]
        if last and key != "ces":
            data = CategoryChartData(number_format="0.0")
            data.categories = [month(t["wave"]) for t in last]
            data.add_series(name, [t[series] for t in last])
            _chart(slide, XL_CHART_TYPE.COLUMN_CLUSTERED, data, (56, 160, 760, 470), [CONTEXT], (len(last) - 1, BLUE))
        levels = {95: "La diferencia es significativa al 95%.", 90: "La diferencia es significativa al 90% y no al 95%.", 0: "La diferencia no es significativa."}
        cut = ds.cuts["nps" if key == "nps" else "ces" if key == "ces" else "sat"]
        blocks = [(f"{es(lead['top'])}%", f"{'Promotores, notas' if key == 'nps' else 'Notas'} {cut.text(cut.top)}")]
        if key != "ces":
            blocks.append((f"{es(lead['bottom'])}%", f"{'Detractores, notas' if key == 'nps' else 'Notas'} {cut.text(cut.bottom)}"))
        blocks.append(("", levels[change["level"]] if change else "Sin periodo anterior para comparar."))
        for i, (big, small) in enumerate(blocks):
            y = 220 + i * 120
            _rect(slide, 864, y, 360, 2, TEAL)
            if big:
                _text(slide, 856, y + 8, 368, 44, big, 32, True)
            _text(slide, 856, y + (52 if big else 8), 368, 50, small, 18, color=MUTED if big else "#151a3d")
        origin = "Datos sintéticos ponderados. " if ds.synthetic else ""
        _text(slide, 56, 650, 1160, 40, f"Base: {es(d['cases'], 0)} casos, efectiva {es(d['effective'], 0)}. {origin}Texto automático en borrador.", 16, color=MUTED)
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    _rect(slide, 0, 0, 1280, 12, NAVY)
    _text(slide, 56, 48, 1160, 60, f"Indicadores de {'la ' if q.period == 'wave' else ''}{period_title(q.wave, q.period)}", 34, True)
    for i, (key, name, field, unit) in enumerate(shown):
        c = cards[key]
        _rect(slide, 56 + i * 295, 220, 270, 2, TEAL)
        _text(slide, 48 + i * 295, 230, 280, 40, name, 18, color=MUTED)
        _text(slide, 48 + i * 295, 270, 280, 70, "*" if c["suppressed"] else es(c[field]) + unit, 44, True)


def _bht_slides(deck, q: service.Query) -> None:
    d = service.bht_dashboard(q)
    rows = [a for a in d["awareness"] if not a["suppressed"]]
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    _rect(slide, 0, 0, 360, 720, NAVY)
    if not rows:
        _text(slide, 400, 48, 800, 60, "Base insuficiente", 32, True)
        return
    leader = max(rows, key=lambda r: r["tom"])
    _text(slide, 36, 48, 290, 260, f"{leader['brand']} es la más nombrada en primer lugar: {es(leader['tom'])}%", 32, True, "#ffffff")
    data = CategoryChartData(number_format="0.0")
    data.categories = [r["brand"] for r in reversed(rows)]
    data.add_series("Conocimiento espontáneo", [r["spont"] for r in reversed(rows)])
    data.add_series("Top of Mind", [r["tom"] for r in reversed(rows)])
    _chart(slide, XL_CHART_TYPE.BAR_CLUSTERED, data, (400, 40, 840, 580), ["#8f9adb", BLUE])
    _text(slide, 400, 650, 840, 50, f"Base: {es(d['cases'], 0)} casos. El espontáneo incluye Top of Mind. Datos sintéticos. Texto automático en borrador.", 16, color=MUTED)


def html_offline(q: service.Query) -> bytes:
    """Un archivo sin internet. Solo combinaciones ya calculadas y con supresión; ninguna respuesta individual."""
    ds = service.dataset(q.study)
    if ds.module != "CEX":
        raise ValueError("El dashboard sin conexión de BHT corresponde a la fase 6.")
    shown = indicators(ds)
    channels, zones = service.filter_options(ds, "channel"), service.filter_options(ds, "zone")
    combos: dict[str, Any] = {}
    for channel, zone, n, c, attributes in service.cex_combinations(q, [None, *channels], [None, *zones]):
        hidden = n < q.rules.min_base or any(c[k]["suppressed"] for k, *_ in shown)
        combos[f"{channel or 'Todos'}|{zone or 'Todas'}"] = None if hidden else {
            "n": n, "low": n < q.rules.warn_base, "k": [es(c[k][f]) + u for k, _, f, u in shown],
            "a": [[a["name"], None if a["suppressed"] else round(a["top"], 1)] for a in attributes]}
    payload = json.dumps(combos, ensure_ascii=False).replace("</", "<\\/")
    options = lambda xs: "".join(f"<option>{escape(x)}</option>" for x in xs)  # noqa: E731
    cards = "".join(f'<div class="c"><b>{n}</b><span class="v"></span></div>' for _, n, *_ in shown)
    return f"""<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Dashboard sin conexión</title><style>
body{{margin:0;font:15px/22px system-ui,sans-serif;color:#151a3d;background:#f4f6fa}}header{{background:{NAVY};color:#fff;padding:14px 24px;font-weight:600}}main{{max-width:1100px;margin:auto;padding:24px;display:grid;gap:16px}}
.g{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:16px}}.c{{background:#fff;border:1px solid #d6dbe8;border-radius:6px;padding:16px}}.c b{{display:block;color:#0b7a78;font-size:12px;text-transform:uppercase}}.v{{font-size:40px;line-height:52px;font-weight:600}}
.r{{display:grid;grid-template-columns:minmax(110px,260px) 1fr 60px;gap:12px;align-items:center;margin:8px 0}}.r i{{display:block;height:16px;background:{BLUE};border-radius:0 4px 4px 0}}select{{font:inherit;padding:6px;margin-right:16px}}[hidden]{{display:none!important}}</style></head><body>
<header>ProcesamientoDeDatos · {period_title(q.wave, q.period).capitalize()}{" · Datos sintéticos" if ds.synthetic else ""}</header><main><div class="c"><label>Canal <select id="c">{options(["Todos", *channels])}</select></label><label>Zona <select id="z">{options(["Todas", *zones])}</select></label></div>
<p id="n"></p><div id="ok"><div class="g">{cards}</div><div class="c" style="margin-top:16px" id="a"></div></div><p class="c" id="no" hidden>Muy pocos casos para mostrar este resultado. Quite un filtro.</p><p>Generado el {date.today():%d-%m-%Y}. Bases sin ponderar.</p></main>
<script type="application/json" id="data">{payload}</script><script>
const D=JSON.parse(document.getElementById('data').textContent),$=i=>document.getElementById(i);
function draw(){{const d=D[$('c').value+'|'+$('z').value];$('ok').hidden=!d;$('no').hidden=!!d;$('n').textContent=d?'Base: '+d.n.toLocaleString('es-CL')+' casos'+(d.low?' (!) interprete con cautela':''):'';if(!d)return;
document.querySelectorAll('.v').forEach((e,i)=>e.textContent=d.k[i]);$('a').replaceChildren(...d.a.map(([n,v])=>{{const r=document.createElement('div'),s=document.createElement('span'),t=document.createElement('span'),i=document.createElement('i'),b=document.createElement('strong');r.className='r';s.textContent=n;i.style.width=(v||0)+'%';t.append(i);b.textContent=v===null?'*':v.toFixed(1).replace('.',',')+'%';r.append(s,t,b);return r}}))}}
$('c').onchange=$('z').onchange=draw;draw();</script></body></html>""".encode()


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
EXPORTERS: dict[str, tuple[Callable[[service.TablesRequest], bytes], str, str]] = {
    "excel_tables": (excel_tables, XLSX, "tablas.xlsx"),
    "excel_client": (excel_client, XLSX, "base_cliente.xlsx"),
    "spss": (spss_base, "application/x-spss-sav", "base_procesada.sav"),
    "html": (html_offline, "text/html; charset=utf-8", "dashboard.html"),
    "pptx": (powerpoint, "application/vnd.openxmlformats-officedocument.presentationml.presentation", "presentacion.pptx"),
}


def consistency(files: dict[str, bytes], q: service.Query) -> list[dict[str, Any]]:
    """Lee cada archivo ya generado y compara los valores visibles con un decimal."""
    ds = service.dataset(q.study)
    if ds.module != "CEX":
        return []
    shown = indicators(ds)
    found: dict[str, dict[str, str]] = {k: {} for k in ("excel", "spss", "html", "pptx")}
    if "excel_tables" in files:
        book = load_workbook(io.BytesIO(files["excel_tables"]), read_only=True, data_only=True)
        wanted: dict[tuple[str, str], str] = {}
        for column, rows in (("nps", [("NPS", "nps")]), ("sat", [("top", "csat"), ("Satisfacción neta", "net")]), ("ces", [("top", "ces")])):
            if column in ds.cuts and (v := ds.variable(column)):
                for label, key in rows:
                    wanted[sheet_name(1, v.name)[3:], box_label("Top", ds.cuts[column].top) if label == "top" else label] = key
        for sheet in book.worksheets[1:]:
            for row in sheet.iter_rows(min_row=7, max_col=2, values_only=True):
                key = wanted.get((sheet.title.split(" ", 1)[1], row[0]))
                if key and isinstance(row[1], int | float):
                    found["excel"][key] = es(row[1])
    if "spss" in files:
        filters = {v.name if v else "": value for column, value in q.filters.items() for v in [ds.variable(column)]}
        found["spss"] = {k: es(v) for k, v in spss.indicators(files["spss"], filters, q.rules.min_base).items()}
    if "html" in files:
        text = files["html"].decode()
        combo = json.loads(text.split('id="data">', 1)[1].split("</script>", 1)[0]).get("Todos|Todas")
        if combo:
            found["html"] = {k: v.rstrip("%") for (k, *_), v in zip(shown, combo["k"])}
    if "pptx" in files:
        deck = Presentation(io.BytesIO(files["pptx"]))
        if len(deck.slides) > 1:
            texts = [s.text_frame.text for s in deck.slides[1].shapes if s.has_text_frame and s.text_frame.text]
            found["pptx"] = {k: texts[texts.index(n) + 1].rstrip("%") for k, n, *_ in shown if n in texts}
    out = []
    for key, name, _, unit in shown:
        values = {o: found[o].get(key) for o in found}
        present = {v for v in values.values() if v is not None}
        out.append(dict(name=name, unit=unit, **values, match=len(present) == 1, complete=None not in values.values()))
    return out


def coding_export(rows: list[dict[str, Any]], version: int) -> bytes:
    buffer = io.BytesIO()
    book = xlsxwriter.Workbook(buffer, {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False})
    sheet = book.add_worksheet("Codificación")
    sheet.write_row(0, 0, ["Grupo", "Respuestas", "Casos", "Códigos", "Versión del libro"])
    for i, r in enumerate(rows):
        sheet.write_row(i + 1, 0, [r["id"], " / ".join(r["texts"]), r["cases"], ", ".join(map(str, r["codes"])), version])
    sheet.set_column(1, 1, 70)
    book.close()
    return buffer.getvalue()


def coding_import(content: bytes, groups: set[str], codes: set[int], version: int) -> dict[str, Any]:
    """Valida identificador, códigos y versión antes de guardar. Con un error no se guarda nada."""
    try:
        rows = list(load_workbook(io.BytesIO(content), read_only=True, data_only=True).worksheets[0].iter_rows(min_row=2, max_col=5, values_only=True))
    except Exception as e:
        raise ValueError("El archivo no es un Excel válido.") from e
    errors, assigned, seen = [], {}, set()
    for i, row in enumerate(rows, 2):
        if not row or all(c is None for c in row):
            continue
        key, _, _, raw, ver = (*row, *[None] * 5)[:5]
        if key not in groups:
            errors.append(f"Fila {i}: el grupo «{key}» no existe.")
        if key in seen:
            errors.append(f"Fila {i}: el grupo «{key}» está repetido.")
        seen.add(key)
        if str(ver) != str(version):
            errors.append(f"Fila {i}: usa el libro v{ver} y el vigente es v{version}.")
        parts = [p.strip() for p in str(raw if raw is not None else "").split(",") if p.strip()]
        bad = [p for p in parts if not p.isdigit() or int(p) not in codes]
        if bad:
            errors.append(f"Fila {i}: códigos inexistentes: {', '.join(bad)}.")
        elif parts:
            assigned[key] = [int(p) for p in parts]
    return dict(errors=errors[:20], assigned={} if errors else assigned)
