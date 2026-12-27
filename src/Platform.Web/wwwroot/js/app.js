// Comportamiento mínimo. Los datos llegan en atributos data-*; no hay código en línea (CSP).
(() => {
  'use strict';
  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const number = (v, d = 1) => (Math.sign(+v.toFixed(d)) < 0 ? '−' : '') + Math.abs(v).toFixed(d).replace('.', ',').replace(/\B(?=(\d{3})+(?!\d))/g, '.');
  const font = 'IBM Plex Sans, system-ui, sans-serif';

  function base() {
    const muted = css('--ink-muted'), line = css('--border');
    return {
      animation: false, textStyle: { fontFamily: font }, grid: { left: 44, right: 150, top: 16, bottom: 28 },
      tooltip: { trigger: 'axis', backgroundColor: css('--surface-200'), borderColor: line, textStyle: { color: css('--ink'), fontFamily: font } },
      xAxis: { type: 'category', axisLabel: { color: muted, fontSize: 12 }, axisLine: { lineStyle: { color: line } }, axisTick: { show: false } },
      yAxis: { type: 'value', axisLabel: { color: muted, fontSize: 12 }, splitLine: { lineStyle: { color: line } } },
    };
  }

  const builders = {
    line(d) {
      const o = base(), unit = d.unit || '';
      const colors = [1, 2, 3, 4].map((i) => css('--serie-' + i));
      Object.assign(o.xAxis, { data: d.labels, boundaryGap: false });
      Object.assign(o.yAxis, { min: d.min, max: d.max });
      o.yAxis.axisLabel.formatter = (v) => number(v, 0) + unit;
      o.tooltip.valueFormatter = (v) => (v == null ? 'No disponible' : number(v) + unit);
      o.series = d.series.map((s, i) => ({
        name: s.name, type: 'line', data: s.values, symbol: 'circle', symbolSize: 8, showAllSymbol: true, connectNulls: false,
        color: colors[s.color ?? i], lineStyle: { width: 2 }, itemStyle: { borderColor: css('--surface-200'), borderWidth: 1.5 },
        endLabel: { show: s.label !== false, formatter: (p) => (p.value == null ? s.name : `${s.name} {b|${number(p.value)}${unit}}`), rich: { b: { fontWeight: 600, fontSize: 13, color: css('--ink') } }, color: css('--ink'), fontSize: 13 },
        labelLayout: { moveOverlap: 'shiftY' },
        markLine: i === 0 && d.breaks?.length ? { silent: true, symbol: 'none', lineStyle: { color: css('--warning'), type: 'dashed', width: 1.5 }, label: { formatter: d.breakLabel, color: css('--warning'), position: 'insideEndTop', rotate: 0, fontSize: 12, align: 'right' }, data: d.breaks.map((b) => ({ xAxis: b })) } : undefined,
      }));
      return o;
    },
    bars(d) {
      const o = base();
      o.grid = { left: 8, right: 8, top: 24, bottom: 28 };
      Object.assign(o.xAxis, { data: d.labels });
      o.yAxis.show = false;
      o.tooltip.valueFormatter = (v) => number(v, 0) + ' casos';
      o.series = [{ name: 'Casos', type: 'bar', data: d.values, barCategoryGap: '6%', color: css('--serie-1'), itemStyle: { borderRadius: [2, 2, 0, 0] }, label: { show: true, position: 'top', color: css('--ink'), fontSize: 12, formatter: (p) => (p.value ? number(p.value, 0) : '') } }];
      return o;
    },
    quadrant(d, el) {
      const o = base(), mx = d.points.reduce((a, p) => a + p.x, 0) / d.points.length, my = d.points.reduce((a, p) => a + p.y, 0) / d.points.length;
      const round = (v, s, f) => f(v / s) * s;
      const xs = d.points.map((p) => p.x), ys = d.points.map((p) => p.y);
      const x0 = Math.max(0, round(Math.min(...xs) - 5, 10, Math.floor)), x1 = Math.min(100, round(Math.max(...xs) + 8, 10, Math.ceil)), y0 = 0, y1 = round(Math.max(...ys) + 3, 5, Math.ceil);
      o.grid = { left: 48, right: 20, top: 16, bottom: 44 };
      o.tooltip = { ...o.tooltip, trigger: 'item', formatter: (p) => `${p.name}: importancia ${number(p.value[1])}%, desempeño ${number(p.value[0])}%` };
      o.xAxis = { ...o.xAxis, type: 'value', min: x0, max: x1, name: 'Desempeño, Top 2 Box', nameLocation: 'middle', nameGap: 28, nameTextStyle: { color: css('--ink-muted') }, splitLine: { show: false } };
      o.xAxis.axisLabel = { ...o.xAxis.axisLabel, formatter: (v) => number(v, 0) + '%' };
      Object.assign(o.yAxis, { min: y0, max: y1, splitLine: { show: false } });
      o.yAxis.axisLabel.formatter = (v) => number(v, 0) + '%';
      const tag = (name, x, y, position) => ({ name, coord: [x, y], symbolSize: 0, label: { show: true, formatter: name, color: css('--ink-muted'), fontWeight: 600, fontSize: 13, position } });
      // Cada etiqueta toma el primer lado libre: no se encima con otra ni con un punto.
      const w = el.clientWidth - o.grid.left - o.grid.right, h = el.clientHeight - o.grid.top - o.grid.bottom;
      const px = d.points.map((p) => [(p.x - x0) / (x1 - x0) * w, (1 - (p.y - y0) / (y1 - y0)) * h]);
      const taken = px.map(([x, y]) => [x - 7, y - 7, x + 7, y + 7]);
      const side = [];
      // Primero las más largas, que tienen menos lugares posibles.
      d.points.map((p, i) => [p, i]).sort((m, n) => n[0].name.length - m[0].name.length).forEach(([p, i]) => {
        const [x, y] = px[i], t = p.name.length * 7;
        const boxes = { right: [x + 8, y - 9, x + 10 + t, y + 9], left: [x - 10 - t, y - 9, x - 8, y + 9], top: [x - t / 2, y - 27, x + t / 2, y - 8], bottom: [x - t / 2, y + 8, x + t / 2, y + 27] };
        const free = (b) => b[0] >= 2 && b[2] <= w + 20 && b[1] >= 0 && b[3] <= h && taken.every((q) => b[2] < q[0] || b[0] > q[2] || b[3] < q[1] || b[1] > q[3]);
        const best = Object.keys(boxes).find((k) => free(boxes[k])) ?? 'top';
        taken.push(boxes[best]);
        side[i] = best;
      });
      o.series = [{
        type: 'scatter', symbolSize: 12, color: css('--serie-1'), data: d.points.map((p, i) => ({ name: p.name, value: [p.x, p.y], label: { position: side[i] } })),
        label: { show: true, formatter: (p) => p.name, color: css('--ink'), fontSize: 13 },
        markLine: { silent: true, symbol: 'none', label: { show: false }, lineStyle: { type: 'dashed', color: css('--ink-muted') }, data: [{ xAxis: mx }, { yAxis: my }] },
        markArea: { silent: true, itemStyle: { color: css('--warning-50') }, data: [[{ coord: [x0, my] }, { coord: [mx, y1] }]] },
        markPoint: { silent: true, data: [tag('Priorizar', x0, y1, 'insideTopLeft'), tag('Mantener', x1, y1, 'insideTopRight'), tag('Observar', x0, y0, 'insideBottomLeft'), tag('Conservar', x1, y0, 'insideBottomRight')].map((t) => ({ ...t, label: { ...t.label, position: t.label.position.includes('Left') ? 'right' : 'left', offset: [0, t.label.position.includes('Top') ? 10 : -10] } })) },
      }];
      return o;
    },
  };

  function draw(root = document) {
    for (const el of root.querySelectorAll('[data-chart]')) {
      const spec = JSON.parse(el.dataset.chart);
      echarts.getInstanceByDom(el)?.dispose();
      echarts.init(el, null, { renderer: 'svg' }).setOption(builders[spec.type](spec, el));
    }
  }
  const resize = () => document.querySelectorAll('[data-chart]').forEach((el) => echarts.getInstanceByDom(el)?.resize());

  document.addEventListener('DOMContentLoaded', () => draw());
  document.addEventListener('htmx:beforeSwap', (e) => e.target.querySelectorAll?.('[data-chart]').forEach((el) => echarts.getInstanceByDom(el)?.dispose()));
  document.addEventListener('htmx:afterSettle', () => draw());
  // htmx no registra el botón que está fuera de su formulario (atributo form): se agrega su nombre y valor.
  document.addEventListener('htmx:configRequest', (e) => {
    const b = e.detail.triggeringEvent?.submitter;
    if (b?.name && !(b.name in e.detail.parameters)) e.detail.parameters[b.name] = b.value;
  });
  addEventListener('resize', resize);
  matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => draw());

  document.addEventListener('click', (e) => {
    const open = e.target.closest('[data-open]');
    if (open) document.getElementById(open.dataset.open)?.showModal();
    if (e.target.closest('[data-close]')) e.target.closest('dialog')?.close();
    const pick = e.target.closest('[data-pick]');
    if (pick) document.getElementById(pick.dataset.pick)?.click();
  });
  // Un selector con data-auto envía su formulario al cambiar.
  document.addEventListener('change', (e) => {
    if (e.target.matches('[data-auto]:not([data-auto=no])')) e.target.form.requestSubmit();
  });
  // Se pide confirmación antes de que htmx o el navegador envíen el formulario.
  document.addEventListener('submit', (e) => {
    const text = e.submitter?.dataset.confirm ?? e.target.dataset.confirm;
    if (text && !confirm(text)) { e.preventDefault(); e.stopImmediatePropagation(); }
  }, true);
  for (const type of ['dragover', 'dragleave', 'drop']) {
    document.addEventListener(type, (e) => {
      const zone = e.target.closest?.('.zona-carga');
      if (!zone) return;
      e.preventDefault();
      zone.classList.toggle('sobre', type === 'dragover');
      if (type === 'drop' && e.dataTransfer.files.length) {
        const input = zone.querySelector('input[type=file]');
        input.files = e.dataTransfer.files;
        input.dispatchEvent(new Event('change', { bubbles: true }));
      }
    });
  }
})();
