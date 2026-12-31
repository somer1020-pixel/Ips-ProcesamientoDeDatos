// Recorrido en navegador con casos reales, desde una base vacía: primera cuenta, cliente, estudio, dos olas SPSS inventadas y entregables.
// Uso: node tests/e2e/recorrido-real.cjs carpeta-con-las-olas [carpeta-de-capturas]     (las olas se crean con crear_sav.py y crear_dimensions.py, en tests/fixtures)
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const base = process.env.APP_URL ?? 'http://localhost:5080';
const [files, shots] = process.argv.slice(2);
if (shots) fs.mkdirSync(shots, { recursive: true });
const problems = [];
const open = new Map(); // peticiones sin terminar: explican una espera agotada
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
  page.on('request', (r) => open.set(r, Date.now())); for (const e of ['requestfinished', 'requestfailed']) page.on(e, (r) => open.delete(r));

  async function check(name) {
    await page.waitForLoadState('networkidle');
    await page.waitForFunction(() => [...document.querySelectorAll('[data-chart]')].every((e) => e.querySelector('svg path')), null, { timeout: 5000 }).catch(() => {});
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

  const approveRest = async (wave) => {
    for (let i = 0; i < 20; i++) {
      await page.goto(`${base}${wave}/mapeo?estado=Suggested`); await page.waitForLoadState('networkidle');
      if (!(await page.locator('tbody th.mono').count())) break;
      const group = page.locator('button[value=bateria]');
      await ((await group.count()) ? group : page.locator('button[value=aprobar]')).click();
      await page.waitForLoadState('networkidle'); await page.waitForTimeout(300);
    }
  };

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
  await page.fill('#mes', '2026-10'); await page.setInputFiles('#archivo', `${files}/ola-2026-10.sav`); await page.click('button:has-text("Cargar archivo")'); await page.waitForURL(/mapeo/);
  await check('06-mapeo');
  await page.click('text=Aprobar sugeridas desde 90%'); await page.waitForSelector('text=asociaciones aprobadas');
  await approveRest(one);
  await visit(`${one}/mapeo?variable=P1`, '07-mapeo-listo');
  await visit(`${one}/carga`, '08-carga');
  await visit(`/estudios/${study}/cex`, '09-dashboard-una-ola');
  assert.ok((await page.innerText('main')).includes('63,2%'), 'Top 2 Box calculado a mano');

  // Segunda ola
  await page.goto(`${base}/estudios/${study}/nueva-ola`);
  await page.fill('#mes', '2026-11'); await page.setInputFiles('#archivo', `${files}/ola-2026-11.sav`); await page.click('button:has-text("Cargar archivo")'); await page.waitForURL(/2026-11\/carga/);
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
  // El trimestre: una sola base con las dos olas y su propio peso.
  await page.selectOption('#periodo', 'q'); await page.waitForSelector('text=una sola base con 2 olas'); assert.match(page.url(), /ponderacion\?periodo=q/);
  await check('13b-ponderacion-trimestre');
  await page.click('button[name=metodo][value=rim]'); await page.waitForSelector('input[aria-label="Meta de Sexo: Hombre"]');
  await page.fill('input[aria-label="Meta de Sexo: Hombre"]', '50'); await page.fill('input[aria-label="Meta de Sexo: Mujer"]', '50');
  await page.click('button:has-text("Recalcular")'); await page.waitForSelector('text=Vista previa');
  await page.click('button:has-text("Usar este peso")'); await page.waitForSelector('text=Peso_2026-T4_v1, en uso en los cálculos de este periodo');
  await check('13c-peso-trimestre');
  await visit(`/estudios/${study}/cex?periodo=q`, '13d-dashboard-trimestre');
  await visit(`/estudios/${study}/tablas/estandar?periodo=q`, '13e-tablas-trimestre');
  await page.goto(`${base}${two}/entregables`); await page.selectOption('#periodo', 'q'); await page.waitForURL(/entregables\?periodo=q/);
  await page.click('button:has-text("Generar todos")'); await page.waitForSelector('text=Generado con las versiones'); await page.waitForSelector('text=3 de 3 indicadores');
  await check('13f-entregables-trimestre');
  await visit('/estudios', '14-estudios');
  await visit(`/estudios/${study}/cex`, '15-dashboard');
  await visit(`/estudios/${study}/tablas/estandar`, '16-tablas');
  await visit(`/estudios/${study}/drivers`, '17-drivers');
  await visit(`${two}/abiertas/P14`, '18-abiertas');
  await page.goto(`${base}${two}/entregables`);
  await page.click('button:has-text("Generar todos")'); await page.waitForSelector('text=Generado con las versiones');
  await check('19-entregables');
  const [sav] = await Promise.all([page.waitForEvent('download'), page.click('a[href$="/archivo/spss"]')]);
  assert.equal(sav.suggestedFilename(), '2026-11_base_procesada.sav'); assert.equal(await page.locator('text=Difiere o falta').count(), 0, 'mismas cifras en todas las salidas');
  const text = await page.innerText('main');
  assert.ok(text.includes('No hay una regla de autorización') && text.includes('NOMBRE_CLIENTE'), 'avisa que falta la regla');

  // Autorización de datos: se propone la pregunta y lo que parece personal; guardar vence los entregables.
  await visit(`${two}/autorizacion`, '19b-autorizacion');
  assert.equal(await page.inputValue('#pregunta'), 'AUTORIZA');
  assert.ok(await page.isChecked('input[value="NOMBRE_CLIENTE"]') && await page.isChecked('input[value="FONO"]') && !await page.isChecked('input[value="D1"]'), 'propuesta de la regla');
  await page.click('button:has-text("Guardar regla")'); await page.waitForSelector('text=Regla vigente');
  await check('19c-autorizacion-guardada');
  await visit(`/estudios/${study}/base?buscar=FONO&variable=AUTORIZA&valor=2`, '19d-base-oculta');
  assert.ok(await page.locator('td:has-text("No autoriza")').count() > 0, 'oculto en quien no autoriza');
  await page.goto(`${base}${two}/entregables`);
  await page.click('button:has-text("Generar todos")'); await page.waitForSelector('text=Generado con las versiones'); await check('19e-entregables-con-regla');
  await visit('/administracion', '20-administracion');

  // Publicación: reglas confirmadas, entregables aprobados y un cliente con su propia cuenta.
  for (const rule of ['csat', 'min_base', 'warn_base', 'ces', 'weights']) {
    const button = page.locator(`form[action="/administracion/reglas/${rule}"] button`);
    assert.equal(await button.count(), 1, `regla ${rule}`);
    await button.click(); await page.waitForLoadState('networkidle'); await page.goto(base + '/administracion');
  }
  await page.goto(`${base}${two}/entregables`); await page.click('text=/Regenerar todos|Generar todos/'); await page.waitForSelector('text=Generado con las versiones');
  for (const state of ['InReview', 'Approved']) for (let left = 3; left >= 0; left--) {
    const buttons = page.locator(`button[name=estado][value=${state}]`);
    await buttons.first().click();
    await page.waitForFunction(([v, n]) => document.querySelectorAll(`button[name=estado][value=${v}]`).length === n, [state, left]); // la respuesta ya llegó
  }
  await page.goto(`${base}${two}/entregables`); await page.waitForLoadState('networkidle');
  await check('25-listo-para-publicar');
  await page.click('button:text-is("Publicar")'); await page.waitForSelector('text=publicada para Cliente inventado');
  const account = async (name, mail, role, client) => {
    await page.goto(base + '/administracion'); await page.click('[data-open="nuevo-usuario"]');
    await page.fill('#nu-nombre', name); await page.fill('#nu-correo', mail); await page.selectOption('#nu-rol', role);
    if (client) await page.selectOption('#nu-cliente', { label: client });
    await page.click('dialog[open] .btn:has-text("Crear cuenta")'); await page.waitForSelector('#clave-temporal');
    const temporary = (await page.locator('#clave-temporal').textContent()).trim();
    const other = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
    other.on('pageerror', (e) => problems.push(`${other.url()} excepción: ${e.message}`));
    await other.goto(base + '/ingresar'); await other.fill('#correo', mail); await other.fill('#clave', temporary); await other.click('text=Continuar'); await other.waitForURL(/nueva-clave/);
    await other.fill('#clave', password + 'x'); await other.fill('#repetir', password + 'x'); await other.click('text=Continuar'); await other.waitForURL(/activar/);
    await other.fill('#codigo', totp((await other.locator('#clave-manual').textContent()).trim())); await other.click('text=Activar e ingresar'); await other.waitForURL(/portal|estudios/);
    return other;
  };
  await page.goto(base + '/administracion'); await page.click('[data-open="nuevo-cliente"]'); await page.fill('#nc-nombre', 'Otro cliente'); await page.click('dialog[open] .btn:not(.sec)'); await page.waitForLoadState('networkidle');
  const mine = await account('Cliente Propio', 'propio@prueba.invalid', 'Cliente', 'Cliente inventado');
  await mine.waitForLoadState('networkidle');
  assert.ok((await mine.innerText('main')).includes('Experiencia de atención'), 'el cliente ve su publicación');
  const dashboard = await mine.locator('a[href$="/dashboard"]').first().getAttribute('href');
  assert.equal((await mine.goto(base + dashboard)).status(), 200); await mine.waitForLoadState('networkidle');
  if (shots) await mine.screenshot({ path: `${shots}/26-portal.png`, fullPage: true });
  assert.equal((await mine.goto(`${base}/estudios/${study}/cex`)).status() < 300 && mine.url().endsWith('/cex'), false, 'el cliente no entra a las pantallas internas');
  await mine.goto(base + '/portal');
  const [file] = await Promise.all([mine.waitForEvent('download'), mine.locator('form[action*="/descargas/"] button').first().click()]);
  assert.ok(fs.statSync(await file.path()).size > 1000);
  const stranger = await account('Cliente Ajeno', 'ajeno@prueba.invalid', 'Cliente', 'Otro cliente');
  assert.ok(!(await stranger.innerText('body')).includes('Experiencia de atención'), 'otro cliente no ve la publicación');
  assert.equal((await stranger.goto(base + dashboard)).status(), 404, 'otro cliente recibe 404');

  // Un estudio de Dimensions con los mismos casos: MDD y DDF juntos.
  await page.goto(base + '/estudios');
  await page.click('button:has-text("Nuevo estudio")'); await page.fill('dialog[open] input[name=nombre]', 'Estudio de Dimensions'); await page.selectOption('dialog[open] #origen', 'MDD/DDF');
  await page.click('dialog[open] .btn:has-text("Crear estudio")'); await page.waitForURL(/nueva-ola/);
  const dimensions = `/estudios/${page.url().match(/estudios\/([0-9a-f]+)/)[1]}`;
  await page.fill('#mes', '2026-10'); await page.setInputFiles('#archivo', [`${files}/ola-2026-10.mdd`]); await page.click('button:has-text("Cargar archivo")'); await page.waitForSelector('text=Falta el archivo DDF');
  await check('27-falta-el-ddf');
  await page.fill('#mes', '2026-10'); await page.setInputFiles('#archivo', [`${files}/ola-2026-10.ddf`, `${files}/ola-2026-10.mdd`]); await page.click('button:has-text("Cargar archivo")'); await page.waitForURL(/mapeo/);
  await page.click('text=Aprobar sugeridas desde 90%'); await page.waitForSelector('text=asociaciones aprobadas');
  await approveRest(`${dimensions}/olas/2026-10`);
  await visit(`${dimensions}/olas/2026-10/mapeo?variable=${encodeURIComponent('P4[{espera}].nota')}`, '28-dimensions-mapeo');
  await visit(`${dimensions}/olas/2026-10/carga`, '29-dimensions-carga');
  await page.click('summary:has-text("Ver las 8")'); assert.ok(await page.locator('li:has-text("RESERVA8")').isVisible(), 'lista completa de variables vacías'); await check('29b-variables-vacias');
  await visit(`${dimensions}/cex`, '30-dimensions-dashboard');
  assert.ok((await page.innerText('main')).includes('63,2%'), 'mismo Top 2 Box que en SPSS');

  // Procesos: la ficha comercial propone las tablas; los temas vienen de un proceso anterior.
  await visit(`${dimensions}/procesos`, '45-procesos-vacio');
  await page.setInputFiles('#ficha', `${files}/ficha.xlsx`); await page.click('button:has-text("Leer ficha")'); await page.waitForSelector('text=3 procesos y 14 tablas'); await page.waitForSelector('text=PLANETA');
  await page.setInputFiles('#temas', `${files}/proceso-anterior.xlsx`); await page.click('button:has-text("Importar temas")'); await page.waitForSelector('text=3 códigos de P9_COD');
  await page.click('summary:has-text("P9_COD")'); await check('46-procesos');
  const [cross] = await Promise.all([page.waitForEvent('download'), page.click('section:has(h2:text-is("Proceso cruces")) a:has-text("Descargar Excel")')]);
  assert.ok(/^Proceso_cruces_.*\.xlsx$/.test(cross.suggestedFilename()) && fs.statSync(await cross.path()).size > 5000, 'Excel de los cruces');
  await page.click('main a:text-is("Total")'); await page.waitForSelector('text=010.POSITIVOS.ATENCIÓN'); await check('47-proceso-total');
  await page.selectOption('#agregarBanner', 'CANAL'); await page.waitForSelector('thead th:text-is("Sucursal")');
  await page.click('summary:has-text("1. P1")'); await page.selectOption('#filtro-0', 'P2'); await page.fill('#desde-0', '9'); await page.fill('#hasta-0', '10'); await check('48-proceso-editar');
  await page.click('details[open] button:has-text("Guardar tabla")'); await page.waitForSelector('text=Filtro: Notas de 9 a 10');
  await visit(`${dimensions}/olas/2026-10/entregables`, '49-entregables-procesos');

  // Un archivo que acumula tres olas: por fecha y por variable.
  await page.goto(base + '/estudios');
  await page.click('button:has-text("Nuevo estudio")'); await page.fill('dialog[open] input[name=nombre]', 'Estudio acumulado');
  await page.click('dialog[open] .btn:has-text("Crear estudio")'); await page.waitForURL(/nueva-ola/);
  const many = `/estudios/${page.url().match(/estudios\/([0-9a-f]+)/)[1]}`;
  await page.setInputFiles('#archivo', `${files}/acumulado.sav`); await page.click('button:has-text("Cargar archivo")'); await page.waitForURL(/archivos\/\w+\/olas/); await page.waitForSelector('text=Marque la ola');
  const choose = new URL(page.url()).pathname; assert.equal(await page.locator('[name=procesar]:checked').count(), 1, 'propone una sola ola');
  await check('31-separar-por-variable');
  await page.click('button:has-text("Por una fecha")'); await page.waitForSelector('#desde'); await page.selectOption('#variable', 'VISITA'); await page.fill('#desde', '2026-08-15'); await page.fill('#hasta', '2026-10-28'); await page.click('text=Ver olas'); await page.waitForURL(/variable=VISITA/);
  await page.waitForSelector('text=154 encuestas quedan fuera'); await page.fill('[name=termino] >> nth=0', '2026-08-20'); await page.click('text=Recalcular casos'); await page.waitForSelector('text=234 encuestas quedan fuera');
  await page.click('text=Agregar una ola'); await page.waitForFunction(() => document.querySelectorAll('[name=inicio]').length === 4); await check('32-separar-por-fecha');
  await page.click('button:has-text("Por una variable")'); await page.waitForSelector('text=septiembre 2026');
  await page.click('button:has-text("Procesar lo marcado")'); await page.waitForSelector('text=Ola 2026-10 procesada: 300 casos. El histórico tiene 1 ola.');
  await visit(choose, '33-ola-en-historico'); await page.uncheck('[name=procesar] >> nth=1'); await page.check('[name=procesar] >> nth=0');
  await page.click('button:has-text("Procesar lo marcado")'); await page.waitForSelector('text=Ola 2026-08 procesada: 299 casos. El histórico tiene 2 olas.');
  await approveRest(`${many}/olas/2026-10`);
  await visit(`${many}/cex`, '34-dashboard-separado');
  assert.ok((await page.innerText('main')).includes('63,2%'), 'Top 2 Box de octubre');
  await visit(`${many}/cex?ola=2026-08`, '35-dashboard-sin-pregunta');
  // Ver la base cargada: registros, variables y valores.
  await visit(`${many}/base`, '41-base-registros'); await page.selectOption('#fuente', { index: 2 }); await page.waitForSelector('text=900 registros');
  await page.click('text=Más variables'); await page.waitForSelector('text=Variables 13 a');
  await page.click('.seg >> text=Variables y valores'); await page.waitForSelector('main a:text-is("FONO")'); await page.click('main a:text-is("P2")'); await page.waitForSelector('#valores'); await check('42-base-valores');
  await page.click('#valores a:text("Ver registros") >> nth=0'); await page.waitForSelector('text=encontrados'); await check('43-base-filtrada');
  // Eliminar registros con justificación y restaurarlos.
  await visit(`${many}/olas/2026-10/registros`, '37-registros');
  await page.selectOption('#variable', 'P2'); await page.waitForSelector('#valor'); await page.selectOption('#valor', '6'); await page.waitForSelector('text=Eliminar los 60 encontrados');
  await page.check('text=Eliminar los 60 encontrados'); await page.fill('#motivo', 'Entrevistas anuladas por supervisión'); await check('38-registros-elegidos');
  await page.click('form button:has-text("Eliminar registros")'); await page.waitForSelector('text=60 registros eliminados'); await check('39-registros-eliminados');
  await page.goto(`${base}${many}/cex`); await page.waitForLoadState('networkidle'); assert.ok((await page.innerText('main')).includes('57,1'), 'NPS sin los eliminados: 120 de 210');
  await page.goto(`${base}${many}/olas/2026-10/registros`); await page.click('button:has-text("Restaurar")'); await page.waitForSelector('text=60 registros vuelven');
  await page.setViewportSize({ width: 390, height: 844 });
  await visit(choose, '36-movil-separar'); await visit(`${many}/base`, '44-movil-base'); await visit(`${dimensions}/procesos`, '50-movil-procesos'); await visit(`${many}/olas/2026-10/registros`, '40-movil-registros');
  for (const [url, name] of [[`${two}/mapeo?variable=P1`, '21-movil-mapeo'], [`/estudios/${study}/cex`, '22-movil-dashboard'], [`/estudios/${study}/nueva-ola`, '23-movil-nueva-ola'], [`${two}/ponderacion`, '24-movil-peso']]) await visit(url, name);
  await browser.close();
  if (problems.length) { console.error(problems.join('\n')); process.exit(1); }
  console.log('Recorrido con casos reales: sin errores.');
})().catch((e) => { console.error(e, problems, 'Sin terminar:', [...open].map(([r, t]) => `${r.method()} ${r.url()} ${Date.now() - t} ms`)); process.exit(1); });
