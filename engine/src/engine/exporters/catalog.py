"""Catálogo de exportadores por nombre. Un formato nuevo es una entrada más."""

import io
import json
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
from ..core.states import NO_ANSWER, NOT_APPLICABLE
from ..readers.synthetic import data as syn

NAVY, TEAL, BLUE, CONTEXT, MUTED = "#121b5a", "#14a19e", "#3346b8", "#a3a9c2", "#585f7d"
MONTHS = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"]


def es(value: float, digits: int = 1) -> str:
    text = f"{abs(value):,.{digits}f}".translate(str.maketrans(",.", ".,"))
    return ("−" if round(value, digits) < 0 else "") + text


def month(wave: str) -> str:
    return f"{MONTHS[int(wave[4:]) - 1]} {wave[:4]}"


def excel_tables(req: service.TablesRequest) -> bytes:
    return write_tables(service.banner_tables(req)["tables"], req.wave)


def write_tables(tables: list[dict[str, Any]], wave: str) -> bytes:
    buffer = io.BytesIO()
    book = xlsxwriter.Workbook(buffer, {"in_memory": True})
    head = book.add_format({"bold": True, "bg_color": NAVY, "font_color": "white", "text_wrap": True, "align": "center", "valign": "vcenter"})
    base, bold = book.add_format({"num_format": "#,##0", "font_color": MUTED}), book.add_format({"bold": True})
    title = book.add_format({"bold": True, "font_size": 14, "font_color": NAVY})
    marks = book.add_format({"font_color": "#0b7a78", "font_size": 9})
    number = {(d, b): book.add_format({"num_format": "0.0" if d == 1 else "0.00", "bold": b}) for d in (1, 2) for b in (True, False)}
    index = book.add_worksheet("Índice")
    index.set_column(0, 0, 60)
    index.write(0, 0, f"Tablas de banner · ola {wave[:4]}-{wave[4:]} · datos sintéticos", title)
    for i, table in enumerate(tables):
        name = f"T{i + 1} {table['id']}"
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


def excel_client(q: service.Query) -> bytes:
    """Una fila por encuestado, sin datos personales. Requiere permiso por publicación."""
    ds = service.dataset(q.study)
    df = service.responses(q).filter(pl.col("wave") == q.wave)
    variables = [v for v in syn.variables(ds.spec.module) if v["name"] not in syn.PII]
    buffer = io.BytesIO()
    book = xlsxwriter.Workbook(buffer, {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False})
    head = book.add_format({"bold": True, "bg_color": NAVY, "font_color": "white", "text_wrap": True})
    sheet, words = book.add_worksheet("Base"), book.add_worksheet("Diccionario")
    texts = {NO_ANSWER: "No sabe o no responde", NOT_APPLICABLE: "No aplica"}
    columns = [("ID", "Identificador", "id"), ("OLA", "Ola", "wave"), *[(v["name"], v["label"], v["column"]) for v in variables], ("PESO", "Peso rim", "weight")]
    for c, (name, label, col) in enumerate(columns):
        sheet.write(0, c, f"{label} ({name})", head)
        for r, value in enumerate(df[col].to_list()):
            sheet.write(r + 1, c, texts.get(value, value) if isinstance(value, int) else value)
        words.write_row(c + 1, 0, [name, label])
    sheet.set_column(0, len(columns) - 1, 18)
    sheet.freeze_panes(1, 1)
    sheet.autofilter(0, 0, df.height, len(columns) - 1)
    words.write_row(0, 0, ["Variable", "Etiqueta"], head)
    words.set_column(0, 1, 40)
    book.close()
    return buffer.getvalue()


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
    module = service.dataset(q.study).spec.module
    (_cex_slides if module == "CEX" else _bht_slides)(deck, q)
    buffer = io.BytesIO()
    deck.save(buffer)
    return buffer.getvalue()


def _cex_slides(deck, q: service.Query) -> None:
    d = service.cex_dashboard(q)
    cards = d["cards"]
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    _rect(slide, 0, 0, 1280, 12, NAVY)
    nps, change = cards["nps"], cards["nps"].get("delta")
    if nps["suppressed"]:
        _text(slide, 56, 48, 1160, 60, "Base insuficiente para mostrar el NPS", 34, True)
        return
    headline = f"El NPS llega a {es(nps['net'])} en {month(q.wave)}"
    if change:
        headline += f", {es(abs(change['difference']))} puntos {'más' if change['difference'] >= 0 else 'menos'} que en la ola anterior"
    _text(slide, 56, 48, 1160, 100, headline, 34, True)
    last = [t for t in d["trend"] if t["nps"] is not None][-6:]
    data = CategoryChartData(number_format="0.0")
    data.categories = [month(t["wave"]) for t in last]
    data.add_series("NPS", [t["nps"] for t in last])
    _chart(slide, XL_CHART_TYPE.COLUMN_CLUSTERED, data, (56, 160, 760, 470), [CONTEXT], (len(last) - 1, BLUE))
    levels = {95: "La diferencia es significativa al 95%.", 90: "La diferencia es significativa al 90% y no al 95%.", 0: "La diferencia no es significativa."}
    blocks = [(f"{es(nps['top'])}%", "Promotores, notas 9 y 10"), (f"{es(nps['bottom'])}%", "Detractores, notas 0 a 6"), ("", levels[change["level"]] if change else "Sin ola anterior.")]
    for i, (big, small) in enumerate(blocks):
        y = 220 + i * 120
        _rect(slide, 864, y, 360, 2, TEAL)
        if big:
            _text(slide, 856, y + 8, 368, 44, big, 32, True)
        _text(slide, 856, y + (52 if big else 8), 368, 50, small, 18, color=MUTED if big else "#151a3d")
    _text(slide, 56, 650, 1160, 40, f"Base: {es(d['cases'], 0)} casos, efectiva {es(d['effective'], 0)}. Datos sintéticos ponderados. Texto automático en borrador.", 16, color=MUTED)
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    _rect(slide, 0, 0, 1280, 12, NAVY)
    _text(slide, 56, 48, 1160, 60, "Indicadores de la ola", 34, True)
    for i, (key, name, field, unit) in enumerate(INDICATORS):
        c = cards[key]
        _rect(slide, 56 + i * 295, 220, 270, 2, TEAL)
        _text(slide, 48 + i * 295, 230, 280, 40, name, 18, color=MUTED)
        _text(slide, 48 + i * 295, 270, 280, 70, "*" if c["suppressed"] else es(c[field]) + unit, 44, True)


INDICATORS = [("nps", "NPS", "net", ""), ("csat", "CSAT, Top 2 Box", "top", "%"), ("net", "Satisfacción neta", "net", ""), ("ces", "CES, favorable", "top", "%")]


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
    if service.dataset(q.study).spec.module != "CEX":
        raise ValueError("El dashboard sin conexión de BHT corresponde a la fase 6.")
    combos: dict[str, Any] = {}
    for channel in ["Todos", *syn.CHANNEL]:
        for zone in ["Todas", *syn.ZONE]:
            filters = {k: v for k, v in (("channel", channel), ("zone", zone)) if v not in ("Todos", "Todas")}
            d = service.cex_dashboard(q.model_copy(update={"filters": filters}))
            c = d["cards"]
            hidden = d["cases"] < q.rules.min_base or any(c[k]["suppressed"] for k, *_ in INDICATORS)
            combos[f"{channel}|{zone}"] = None if hidden else {
                "n": d["cases"], "low": d["cases"] < q.rules.warn_base, "k": [es(c[k][f]) + u for k, _, f, u in INDICATORS],
                "a": [[a["name"], None if a["suppressed"] else round(a["top"], 1)] for a in d["attributes"]]}
    payload = json.dumps(combos, ensure_ascii=False).replace("</", "<\\/")
    options = lambda xs: "".join(f"<option>{escape(x)}</option>" for x in xs)  # noqa: E731
    cards = "".join(f'<div class="c"><b>{n}</b><span class="v"></span></div>' for _, n, *_ in INDICATORS)
    return f"""<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Dashboard sin conexión</title><style>
body{{margin:0;font:15px/22px system-ui,sans-serif;color:#151a3d;background:#f4f6fa}}header{{background:{NAVY};color:#fff;padding:14px 24px;font-weight:600}}main{{max-width:1100px;margin:auto;padding:24px;display:grid;gap:16px}}
.g{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:16px}}.c{{background:#fff;border:1px solid #d6dbe8;border-radius:6px;padding:16px}}.c b{{display:block;color:#0b7a78;font-size:12px;text-transform:uppercase}}.v{{font-size:40px;line-height:52px;font-weight:600}}
.r{{display:grid;grid-template-columns:minmax(110px,260px) 1fr 60px;gap:12px;align-items:center;margin:8px 0}}.r i{{display:block;height:16px;background:{BLUE};border-radius:0 4px 4px 0}}select{{font:inherit;padding:6px;margin-right:16px}}[hidden]{{display:none!important}}</style></head><body>
<header>ProcesamientoDeDatos · Ola {q.wave[:4]}-{q.wave[4:]} · Datos sintéticos</header><main><div class="c"><label>Canal <select id="c">{options(["Todos", *syn.CHANNEL])}</select></label><label>Zona <select id="z">{options(["Todas", *syn.ZONE])}</select></label></div>
<p id="n"></p><div id="ok"><div class="g">{cards}</div><div class="c" style="margin-top:16px" id="a"></div></div><p class="c" id="no" hidden>Muy pocos casos para mostrar este resultado. Quite un filtro.</p><p>Generado el {date.today():%d-%m-%Y}. Datos ponderados, bases sin ponderar.</p></main>
<script type="application/json" id="data">{payload}</script><script>
const D=JSON.parse(document.getElementById('data').textContent),$=i=>document.getElementById(i);
function draw(){{const d=D[$('c').value+'|'+$('z').value];$('ok').hidden=!d;$('no').hidden=!!d;$('n').textContent=d?'Base: '+d.n.toLocaleString('es-CL')+' casos'+(d.low?' (!) interprete con cautela':''):'';if(!d)return;
document.querySelectorAll('.v').forEach((e,i)=>e.textContent=d.k[i]);$('a').replaceChildren(...d.a.map(([n,v])=>{{const r=document.createElement('div'),s=document.createElement('span'),t=document.createElement('span'),i=document.createElement('i'),b=document.createElement('strong');r.className='r';s.textContent=n;i.style.width=(v||0)+'%';t.append(i);b.textContent=v===null?'*':v.toFixed(1).replace('.',',')+'%';r.append(s,t,b);return r}}))}}
$('c').onchange=$('z').onchange=draw;draw();</script></body></html>""".encode()


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
EXPORTERS: dict[str, tuple[Callable[[service.TablesRequest], bytes], str, str]] = {
    "excel_tables": (excel_tables, XLSX, "tablas.xlsx"),
    "excel_client": (excel_client, XLSX, "base_cliente.xlsx"),
    "html": (html_offline, "text/html; charset=utf-8", "dashboard.html"),
    "pptx": (powerpoint, "application/vnd.openxmlformats-officedocument.presentationml.presentation", "presentacion.pptx"),
}


def consistency(files: dict[str, bytes], q: service.Query) -> list[dict[str, Any]]:
    """Lee cada archivo ya generado y compara los valores visibles con un decimal."""
    if service.dataset(q.study).spec.module != "CEX":
        return []
    found: dict[str, dict[str, str]] = {k: {} for k in ("excel", "html", "pptx")}
    if "excel_tables" in files:
        book = load_workbook(io.BytesIO(files["excel_tables"]), read_only=True, data_only=True)
        wanted = {("P2", "NPS"): "nps", ("P1", "Top 2 Box (6-7)"): "csat", ("P1", "Satisfacción neta"): "net", ("P3", "Top 2 Box (6-7)"): "ces"}
        for sheet in book.worksheets[1:]:
            for row in sheet.iter_rows(min_row=7, max_col=2, values_only=True):
                key = wanted.get((sheet.title.split(" ", 1)[1], row[0]))
                if key and isinstance(row[1], int | float):
                    found["excel"][key] = es(row[1])
    if "html" in files:
        text = files["html"].decode()
        combo = json.loads(text.split('id="data">', 1)[1].split("</script>", 1)[0]).get("Todos|Todas")
        if combo:
            found["html"] = {k: v.rstrip("%") for (k, *_), v in zip(INDICATORS, combo["k"])}
    if "pptx" in files:
        deck = Presentation(io.BytesIO(files["pptx"]))
        if len(deck.slides) > 1:
            texts = [s.text_frame.text for s in deck.slides[1].shapes if s.has_text_frame and s.text_frame.text]
            found["pptx"] = {k: texts[texts.index(n) + 1].rstrip("%") for k, n, *_ in INDICATORS if n in texts}
    out = []
    for key, name, _, unit in INDICATORS:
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
