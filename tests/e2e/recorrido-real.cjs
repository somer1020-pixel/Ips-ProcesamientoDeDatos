// Recorrido en navegador con casos reales, desde una base vacía: primera cuenta, cliente, estudio, dos olas SPSS inventadas y entregables.
// Uso: node tests/e2e/recorrido-real.cjs carpeta-con-las-olas [carpeta-de-capturas]     (las olas se crean con tests/fixtures/crear_sav.py)
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const base = process.env.APP_URL ?? 'http://localhost:5080';
const [files, shots] = process.argv.slice(2);
if (shots) fs.mkdirSync(shots, { recursive: true });
const problems = [];
const password = 'Clave-Inventada-2026', email = 'administracion@prueba.invalid';

function totp(key) {
  const bits = [...key].map((c) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'.indexOf(c).toString(2).padStart(5, '0')).join('');
  const secret = Buffer.from(bits.match(/.{8}/g).map((b) => parseInt(b, 2)));
  const counter = Buffer.alloc(8); counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30000)));
  const h = crypto.createHmac('sha1', secret).update(counter).digest(), o = h[19] & 15;
  return String((h.readUInt32BE(o) & 0x7fffffff) % 1e6).padStart(6, '0');
}

(async () => {
  const browser = await chromium.launch();
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
  page.setDefaultTimeout(20000);
  page.on('console', (m) => { if (['error', 'warning'].includes(m.type())) problems.push(`${page.url()} consola: ${m.text()}`); });
  page.on('pageerror', (e) => problems.push(`${page.url()} excepción: ${e.message}`));
  page.on('dialog', (d) => d.accept());

  async function check(name) {
    await page.waitForLoadState('networkidle');
    const seen = await page.evaluate(() => ({
      overflow: document.documentElement.scrollWidth - innerWidth,
      empty: [...document.querySelectorAll('[data-chart]')].filter((e) => !e.querySelector('svg path')).length,
      unlabeled: [...document.querySelectorAll('input:not([type=hidden]),select')].filter((e) => !e.labels?.length && !e.getAttribute('aria-label')).map((e) => e.name),
      synthetic: document.body.innerText.includes('sintétic'),
      heading: document.querySelectorAll('h1').length,
    }));
    if (seen.overflow > 0) problems.push(`${name}: desborda ${seen.overflow} px`);
    if (seen.empty) problems.push(`${name}: ${seen.empty} gráficos vacíos`);
    if (seen.unlabeled.length) problems.push(`${name}: campos sin etiqueta ${seen.unlabeled}`);
    if (seen.synthetic) problems.push(`${name}: menciona datos sintéticos`);
    if (seen.heading !== 1) problems.push(`${name}: ${seen.heading} títulos h1`);
    if (shots) await page.screenshot({ path: `${shots}/${name}.png`, fullPage: true });
  }
  const visit = async (url, name) => { assert.equal((await page.goto(base + url)).status(), 200, url); await check(name); };

  // Cuenta
  await page.goto(base + '/ingresar'); await page.waitForURL(/configurar/);
  await check('01-configurar');
  await page.fill('#nombre', 'Persona de Prueba'); await page.fill('#correo', email); await page.fill('#clave', password); await page.fill('#repetir', password);
  await page.click('text=Crear cuenta'); await page.waitForURL(/ingresar/);
  await page.fill('#correo', email); await page.fill('#clave', password); await page.click('text=Continuar'); await page.waitForURL(/activar/);
  await check('02-segundo-factor');
  const key = (await page.locator('#clave-manual').textContent()).trim();
  await page.fill('#codigo', totp(key)); await page.click('text=Activar e ingresar'); await page.waitForURL(/estudios/);
  await check('03-sin-estudios');

  // Cliente y estudio
  await page.goto(base + '/administracion');
  await page.click('[data-open="nuevo-cliente"]'); await page.fill('#nc-nombre', 'Cliente inventado'); await page.click('dialog[open] .btn:not(.sec)'); await page.waitForLoadState('networkidle');
  await page.goto(base + '/estudios');
  await page.click('button:has-text("Nuevo estudio")'); await page.fill('dialog[open] input[name=nombre]', 'Experiencia de atención');
  if (shots) await page.screenshot({ path: `${shots}/04-nuevo-estudio.png` });
  await page.click('dialog[open] .btn:has-text("Crear estudio")'); await page.waitForURL(/nueva-ola/);
  await check('05-nueva-ola');
  const study = page.url().match(/estudios\/([0-9a-f]+)/)[1], one = `/estudios/${study}/olas/2026-10`, two = `/estudios/${study}/olas/2026-11`;

  // Primera ola y mapeo
  await page.fill('#mes', '2026-10'); await page.setInputFiles('#archivo', `${files}/ola-2026-10.sav`); await page.click('button:has-text("Cargar ola")'); await page.waitForURL(/mapeo/);
  await check('06-mapeo');
  await page.click('text=Aprobar sugeridas desde 90%'); await page.waitForSelector('text=asociaciones aprobadas');
  for (let i = 0; i < 20; i++) {
    await page.goto(`${base}${one}/mapeo?estado=Suggested`); await page.waitForLoadState('networkidle');
    if (!(await page.locator('tbody th.mono').count())) break;
    const group = page.locator('button[value=bateria]');
    await ((await group.count()) ? group : page.locator('button[value=aprobar]')).click();
    await page.waitForLoadState('networkidle'); await page.waitForTimeout(300);
  }
  await visit(`${one}/mapeo?variable=P1`, '07-mapeo-listo');
  await visit(`${one}/carga`, '08-carga');
  await visit(`/estudios/${study}/cex`, '09-dashboard-una-ola');
  assert.ok((await page.innerText('main')).includes('63,2%'), 'Top 2 Box calculado a mano');

  // Segunda ola
  await page.goto(`${base}/estudios/${study}/nueva-ola`);
  await page.fill('#mes', '2026-11'); await page.setInputFiles('#archivo', `${files}/ola-2026-11.sav`); await page.click('button:has-text("Cargar ola")'); await page.waitForURL(/2026-11\/carga/);
  await check('10-carga-con-duplicados');
  await page.click('text=Conservar el primero'); await page.waitForSelector('text=Duplicados resueltos');
  await visit(`${two}/cambios`, '11-cambios');
  const total = await page.locator('input[name=cambio]').count();
  for (let i = 0; i < total; i++) { await page.locator('button[value=Equivalent]:not([disabled])').nth(i).click(); await page.waitForSelector(`text=${i + 1} de ${total} cambios resueltos`); }
  await page.click('text=Aplicar y continuar'); await page.waitForURL(/ponderacion/);
  await check('12-ponderacion');
  await page.click('button[name=metodo][value=rim]'); await page.waitForSelector('input[aria-label="Meta de Sexo: Hombre"]');
  await page.fill('input[aria-label="Meta de Sexo: Hombre"]', '40'); await page.fill('input[aria-label="Meta de Sexo: Mujer"]', '60');
  await page.click('button:has-text("Recalcular")'); await page.waitForSelector('text=Metas frente a resultados');
  await check('13-ponderacion-metas');
  await page.click('button:has-text("Usar este peso")'); await page.waitForSelector('text=peso_v1');
  await visit('/estudios', '14-estudios');
  await visit(`/estudios/${study}/cex`, '15-dashboard');
  await visit(`/estudios/${study}/tablas/estandar`, '16-tablas');
  await visit(`/estudios/${study}/drivers`, '17-drivers');
  await visit(`${two}/abiertas/P14`, '18-abiertas');
  await page.goto(`${base}${two}/entregables`);
  await page.click('button:has-text("Generar todo")'); await page.waitForSelector('text=Generado con las versiones');
  await check('19-entregables');
  const text = await page.innerText('main');
  assert.ok(text.includes('NOMBRE_CLIENTE') && !text.includes('Persona inventada'), 'datos personales protegidos');
  await visit('/administracion', '20-administracion');
  await page.setViewportSize({ width: 390, height: 844 });
  for (const [url, name] of [[`${two}/mapeo?variable=P1`, '21-movil-mapeo'], [`/estudios/${study}/cex`, '22-movil-dashboard'], [`/estudios/${study}/nueva-ola`, '23-movil-nueva-ola'], [`${two}/ponderacion`, '24-movil-peso']]) await visit(url, name);
  await browser.close();
  if (problems.length) { console.error(problems.join('\n')); process.exit(1); }
  console.log('Recorrido con casos reales: sin errores.');
})().catch((e) => { console.error(e, problems); process.exit(1); });
