// Recorrido en navegador de todas las pantallas. Requiere la aplicación recién iniciada (scripts/iniciar.*) y el paquete playwright.
// Uso: node tests/e2e/recorrido.cjs [carpeta-de-capturas]
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const base = process.env.APP_URL ?? 'http://localhost:5080';
const shots = process.argv[2];
if (shots) fs.mkdirSync(shots, { recursive: true });
const banco = '/estudios/e7k3m9qd', retail = '/estudios/r4w8x2hn', wave = '/olas/2026-11';
const problems = [];

async function login(browser, email, options = {}) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, ...options });
  const page = await context.newPage();
  page.on('console', (m) => { if (['error', 'warning'].includes(m.type())) problems.push(`${page.url()} consola: ${m.text()}`); });
  page.on('pageerror', (e) => problems.push(`${page.url()} excepción: ${e.message}`));
  page.on('dialog', (d) => d.accept());
  await page.goto(base + '/ingresar');
  await page.fill('#correo', email); await page.fill('#clave', 'Demo-2026'); await page.click('text=Continuar');
  await page.fill('#codigo', '202611'); await page.click('form .btn:has-text("Ingresar")');
  await page.waitForURL(/estudios|portal/);
  return page;
}

async function visit(page, url, name) {
  const r = await page.goto(base + url, { waitUntil: 'networkidle' });
  assert.equal(r.status(), 200, url);
  const seen = await page.evaluate(() => ({
    overflow: document.documentElement.scrollWidth - innerWidth,
    empty: [...document.querySelectorAll('[data-chart]')].filter((e) => !e.querySelector('svg path')).length,
    unlabeled: [...document.querySelectorAll('input:not([type=hidden]),select')].filter((e) => !e.labels?.length && !e.getAttribute('aria-label')).map((e) => e.name),
    repeated: [...document.querySelectorAll('[id]')].map((e) => e.id).filter((id, i, all) => all.indexOf(id) !== i),
  }));
  if (seen.overflow > 0) problems.push(`${name}: desborda ${seen.overflow} px`);
  if (seen.empty) problems.push(`${name}: ${seen.empty} gráficos vacíos`);
  if (seen.unlabeled.length) problems.push(`${name}: campos sin etiqueta ${seen.unlabeled}`);
  if (seen.repeated.length) problems.push(`${name}: id repetidos ${seen.repeated}`);
  if (shots) await page.screenshot({ path: `${shots}/${name}.png`, fullPage: true });
}

const internal = {
  estudios: '/estudios', carga: banco + wave + '/carga', mapeo: banco + wave + '/mapeo', cambios: retail + wave + '/cambios', ponderacion: banco + wave + '/ponderacion',
  abiertas: banco + wave + '/abiertas/P14', tablas: banco + '/tablas/estandar', drivers: banco + '/drivers', cex: banco + '/cex', bht: retail + '/bht',
  entregables: banco + wave + '/entregables', administracion: '/administracion', 'tablas-bht': retail + '/tablas/estandar',
};

async function screens(browser, suffix, options) {
  const [page, client] = await Promise.all([login(browser, 'a.fuentes@demo.example', options), login(browser, 'm.soto@bancodemo.example', options)]);
  for (const [name, url] of Object.entries(internal)) await visit(page, url, name + suffix);
  await visit(client, '/portal', 'portal' + suffix);
  const dashboard = await client.getAttribute('a:has-text("Abrir dashboard")', 'href');
  await visit(client, dashboard, 'portal-dashboard' + suffix);
  await client.click('button.chip:has-text("App")');
  await client.waitForSelector('text=Muy pocos casos');
  await client.click('text=Quitar filtros');
  await client.waitForSelector('.kpi');
  await page.context().close(); await client.context().close();
}

async function interactions(browser) {
  const page = await login(browser, 'a.fuentes@demo.example');
  const go = (url) => page.goto(base + url, { waitUntil: 'networkidle' });
  const says = (text) => page.waitForSelector(`text=${text}`, { timeout: 15000 });

  await go('/estudios');
  await page.fill('#buscar', 'retail'); await page.press('#buscar', 'Enter');
  await page.waitForFunction(() => document.querySelectorAll('tbody tr').length === 1);
  await page.click('.seg button:has-text("CEX")');
  await page.waitForFunction(() => /modulo=CEX/.test(location.search));
  await go('/estudios');
  await page.click('text=Nuevo estudio'); assert.ok(await page.isVisible('#nuevo[open]'));
  await page.fill('#nombre', 'Estudio de prueba'); await page.click('#nuevo button:has-text("Crear estudio")');
  await says('Se creó el estudio');

  // Filtros sin recargar la página, dirección compartible y botón Atrás.
  await go(banco + '/cex');
  await page.evaluate(() => { window.same = true; });
  const before = await page.textContent('.kpi');
  await page.selectOption('#zona', 'Sur');
  await page.waitForFunction((b) => document.querySelector('.kpi').textContent !== b, before);
  assert.match(page.url(), /zona=Sur/); assert.ok(await page.evaluate(() => window.same));
  await page.waitForSelector('.grafico svg path', { state: 'attached' }); // el gráfico se vuelve a dibujar
  await page.goBack(); await page.waitForFunction((b) => document.querySelector('.kpi')?.textContent === b, before);
  await page.selectOption('#periodo', 'm12'); await says('una sola base con 12 olas');
  await page.selectOption('#periodo', 'q'); await says('NPS por trimestre'); assert.match(page.url(), /periodo=q/);
  const quarters = await page.locator('#ola option').allTextContents(); assert.ok(quarters.every((t) => /^T[1-4] \d{4}$/.test(t)) && new Set(quarters).size === quarters.length, 'un trimestre por opción');
  await page.selectOption('#ola', { index: 1 }); await says('Se compara con T');

  await go(banco + '/drivers'); await page.click('button:has-text("Johnson")'); await page.waitForURL(/metodo=johnson/);

  await go(retail + '/bht'); await page.selectOption('#comparar', 'promedio');
  await page.waitForSelector('th:has-text("Promedio de categoría")');

  await go(banco + '/tablas/estandar');
  await page.selectOption('#agregarFila', 'P5'); await page.waitForSelector('th:has-text("P5. Motivo de la visita")');
  await page.selectOption('#porcentaje', 'row'); await says('Porcentajes por fila');
  await page.selectOption('#porcentaje', 'column'); await says('Porcentajes por columna');
  const [excel] = await Promise.all([page.waitForEvent('download'), page.click('text=Descargar Excel')]);
  assert.match(excel.suggestedFilename(), /\.xlsx$/);
  await page.click('button:has-text("Procesar 4 tablas")');
  await go('/estudios'); await page.waitForSelector('#trabajos >> text=Terminado', { timeout: 30000 });

  await go(banco + wave + '/ponderacion'); await page.click('button:has-text("Celdas")'); await says('Vista previa');
  await page.click('button:has-text("Usar este peso")'); await says('en uso en los cálculos');

  await go(banco + wave + '/carga'); await page.click('button:has-text("Resolver duplicados")');
  await page.waitForSelector('a:has-text("Continuar al mapeo")');
  await go(banco + wave + '/mapeo?estado=Suggested');
  for (let left = await page.locator('tbody .fila .barra').count(); left > 0; left--) {
    await page.click('button:has-text("Aprobar asociación")');
    await page.waitForFunction((n) => document.querySelectorAll('tbody .fila .barra').length < n, left);
  }
  await go(banco + wave + '/mapeo'); await says('0 sugeridas');

  await go(banco + wave + '/abiertas/P14');
  const rows = page.locator('input[name=grupos]');
  await rows.nth(1).check(); await rows.nth(2).check(); await page.click('text=Confirmar sugerencia');
  await page.waitForSelector('td >> text=Codificada');
  await rows.nth(1).check(); await rows.nth(2).check(); await page.click('text=Marcar como revisada');
  await page.waitForSelector('td >> text=Revisada');
  await go(banco + '/cex'); await page.waitForSelector('#verbatims blockquote');

  await go(retail + wave + '/cambios');
  for (let i = 0; i < 7; i++) { await page.locator('tbody tr').nth(i).locator('button:has-text("Nueva")').click(); await says(`${i + 1} de 7 cambios resueltos`); }
  await page.click('text=Aplicar y continuar');
  await go(retail + '/bht'); assert.match(await page.textContent('.sub'), /2026-11/);

  await go(banco + wave + '/entregables'); await page.click('text=Generar todos'); await says('4 de 4 indicadores');
  await page.click('text=Salir'); await page.waitForURL(/ingresar/);
  await page.goto(base + '/estudios'); assert.match(page.url(), /ingresar/);
  await page.context().close();
}

(async () => {
  const browser = await chromium.launch();
  try {
    await Promise.all([
      screens(browser, '', {}),
      screens(browser, '-movil', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }),
      screens(browser, '-oscuro', { colorScheme: 'dark' }),
    ]);
    await interactions(browser);
  } finally { await browser.close(); }
  if (problems.length) { console.error([...new Set(problems)].join('\n')); process.exitCode = 1; } else console.log('Recorrido completo sin errores.');
})().catch((e) => { console.error(e); console.error(problems.join('\n')); process.exit(1); });
