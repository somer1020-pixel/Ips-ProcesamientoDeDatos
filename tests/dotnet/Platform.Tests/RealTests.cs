using System.Net;
using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.AspNetCore.TestHost;
using Microsoft.Data.SqlClient;
using Microsoft.Extensions.DependencyInjection;
using Platform.Domain;
using Platform.Infrastructure;
using Xunit;

namespace Platform.Tests;

/// <summary>Aplicación con casos reales: SQL Server verdadero, motor iniciado por la aplicación y archivos SPSS inventados.</summary>
public sealed class RealApp(string connection, string root) : WebApplicationFactory<Program>
{
    protected override void ConfigureWebHost(IWebHostBuilder builder)
    {
        builder.UseEnvironment("Local");
        foreach (var (key, value) in new Dictionary<string, string>
        {
            ["ConnectionStrings:Platform"] = connection, ["Storage:Root"] = root, ["Engine:Command"] = Engine.Python, ["Engine:Arguments"] = "-m engine.cli",
        }) builder.UseSetting(key, value);
    }

    public Browser Open() => new(CreateClient(new WebApplicationFactoryClientOptions { HandleCookies = true }));

    public async Task WaitEngine()
    {
        var http = CreateClient();
        for (var i = 0; i < 150; i++)
        {
            if (await (await http.GetAsync("/salud")).Content.ReadAsStringAsync() == "ok") return;
            await Task.Delay(200);
        }
        throw new TimeoutException("El motor administrado no respondió.");
    }
}

public sealed partial class RealTests : IAsyncLifetime
{
    private static readonly string? Server = Environment.GetEnvironmentVariable("PDD_SQL");
    private const string Admin = "administracion@prueba.invalid", Password = "Clave-Inventada-2026";
    private readonly string _root = Directory.CreateTempSubdirectory("pdd-real").FullName, _database = "Pdd_" + Guid.NewGuid().ToString("N");
    private string Connection => new SqlConnectionStringBuilder(Server) { InitialCatalog = _database }.ConnectionString;

    public ValueTask InitializeAsync() => ValueTask.CompletedTask;

    public async ValueTask DisposeAsync()
    {
        if (Server is not null)
        {
            SqlConnection.ClearAllPools();
            await Execute(Server, $"IF DB_ID('{_database}') IS NOT NULL BEGIN ALTER DATABASE [{_database}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE [{_database}] END");
        }
        foreach (var f in Directory.EnumerateFiles(_root, "*", SearchOption.AllDirectories)) File.SetAttributes(f, FileAttributes.Normal);
        Directory.Delete(_root, recursive: true);
    }

    private static async Task<object?> Execute(string connection, string sql)
    {
        await using var c = new SqlConnection(connection);
        await c.OpenAsync(TestContext.Current.CancellationToken);
        await using var command = new SqlCommand(sql, c);
        return await command.ExecuteScalarAsync(TestContext.Current.CancellationToken);
    }

    /// <summary>Código TOTP de RFC 6238, calculado sin usar la aplicación.</summary>
    public static string Totp(string key)
    {
        var bits = string.Concat(key.Select(c => Convert.ToString("ABCDEFGHIJKLMNOPQRSTUVWXYZ234567".IndexOf(c), 2).PadLeft(5, '0')));
        var secret = Enumerable.Range(0, bits.Length / 8).Select(i => Convert.ToByte(bits.Substring(i * 8, 8), 2)).ToArray();
        var counter = BitConverter.GetBytes(DateTimeOffset.UtcNow.ToUnixTimeSeconds() / 30);
        if (BitConverter.IsLittleEndian) Array.Reverse(counter);
        var hash = HMACSHA1.HashData(secret, counter);
        var o = hash[^1] & 15;
        return (((hash[o] & 127) << 24 | hash[o + 1] << 16 | hash[o + 2] << 8 | hash[o + 3]) % 1_000_000).ToString("D6");
    }

    [GeneratedRegex("id=\"clave-manual\"[^>]*>([A-Z2-7]+)<")] private static partial Regex Key();
    [GeneratedRegex("id=\"clave-temporal\"[^>]*>([^<]+)<")] private static partial Regex Temporary();

    private static async Task<(Browser Browser, string Key)> Enroll(RealApp app, string email, string password, string? change = null)
    {
        var b = app.Open();
        var html = await (await b.Post("/ingresar", "/ingresar", new() { ["correo"] = email, ["clave"] = password })).Content.ReadAsStringAsync();
        if (change is not null) html = await (await b.Post("/ingresar/nueva-clave", "/ingresar/nueva-clave", new() { ["clave"] = change, ["repetir"] = change })).Content.ReadAsStringAsync();
        var key = Key().Match(html).Groups[1].Value;
        Assert.NotEmpty(key);
        await b.Post("/ingresar/activar", "/ingresar/codigo", new() { ["codigo"] = Totp(key) });
        return (b, key);
    }

    private static async Task<string> Upload(Browser b, string study, string month, string file, bool replace = false, string? second = null)
    {
        var page = $"/estudios/{study}/nueva-ola";
        using var form = new MultipartFormDataContent { { new StringContent(await b.TokenOf(page)), "__RequestVerificationToken" }, { new StringContent(month), "mes" } };
        if (replace) form.Add(new StringContent("true"), "reemplazar");
        foreach (var f in new[] { file, second }.OfType<string>())
        {
            var content = new ByteArrayContent(await File.ReadAllBytesAsync(f, TestContext.Current.CancellationToken));
            content.Headers.ContentType = new MediaTypeHeaderValue("application/octet-stream");
            form.Add(content, "archivo", Path.GetFileName(f));
        }
        var r = await b.Http.PostAsync(page, form, TestContext.Current.CancellationToken);
        Assert.True(r.IsSuccessStatusCode, $"{(int)r.StatusCode}");
        return WebUtility.HtmlDecode(await r.Content.ReadAsStringAsync(TestContext.Current.CancellationToken));
    }

    private static async Task<string> SendFile(Browser b, string page, string url, string file)
    {
        using var form = new MultipartFormDataContent { { new StringContent(await b.TokenOf(page)), "__RequestVerificationToken" } };
        form.Add(new ByteArrayContent(await File.ReadAllBytesAsync(file, TestContext.Current.CancellationToken)), "archivo", Path.GetFileName(file));
        var r = await b.Http.PostAsync(url, form, TestContext.Current.CancellationToken);
        Assert.True(r.IsSuccessStatusCode, $"{url}: {(int)r.StatusCode}");
        return WebUtility.HtmlDecode(await r.Content.ReadAsStringAsync(TestContext.Current.CancellationToken));
    }

    private static async Task<string> Send(Browser b, string page, string url, Dictionary<string, string> fields)
    {
        var r = await b.Post(page, url, fields);
        Assert.True(r.IsSuccessStatusCode, $"{url}: {(int)r.StatusCode}");
        return WebUtility.HtmlDecode(await r.Content.ReadAsStringAsync());
    }

    [Fact]
    public void Ningun_controlador_ni_vista_usa_la_base_directamente()
    {
        var web = Path.Combine(Engine.Root, "src/Platform.Web");
        var files = Directory.EnumerateFiles(Path.Combine(web, "Controllers"), "*.cs").Concat(Directory.EnumerateFiles(Path.Combine(web, "Views"), "*.cshtml", SearchOption.AllDirectories));
        Assert.DoesNotContain(files, f => File.ReadAllText(f) is var t && (t.Contains("PlatformDb") || t.Contains("SqlStorage")));
    }

    [Fact]
    public async Task Un_estudio_de_Dimensions_se_carga_desde_su_MDD_y_su_DDF()
    {
        Assert.SkipWhen(Server is null, "Defina PDD_SQL con la conexión a un SQL Server de pruebas.");
        var files = Path.Combine(_root, "origen");
        using (var p = System.Diagnostics.Process.Start(Engine.Python, [Path.Combine(Engine.Root, "tests/fixtures/crear_dimensions.py"), files])) { await p.WaitForExitAsync(TestContext.Current.CancellationToken); Assert.Equal(0, p.ExitCode); }
        string mdd = Path.Combine(files, "ola-2026-10.mdd"), ddf = Path.Combine(files, "ola-2026-10.ddf");
        await using var app = new RealApp(Connection, _root);
        await app.WaitEngine();
        Assert.Null(await app.Services.GetRequiredService<AccountDirectory>().CreateFirst(Admin, "Persona de Prueba", Password));
        var (admin, _) = await Enroll(app, Admin, Password);
        var store = app.Services.GetRequiredService<PlatformStore>();
        await Send(admin, "/administracion", "/administracion/clientes", new() { ["nombre"] = "Cliente inventado" });
        await Send(admin, "/estudios", "/estudios", new() { ["nombre"] = "Dimensions", ["cliente"] = store.Clients[0].Id, ["modulo"] = "CEX", ["origen"] = "MDD/DDF" });
        var user = store.Users.Single();
        Study Study() => store.StudiesFor(user).Single();
        var id = Study().Id;

        Assert.Contains("Falta el archivo DDF", await Upload(admin, id, "2026-10", mdd));
        Assert.Contains("nombres distintos", await Upload(admin, id, "2026-10", mdd, second: Path.Combine(files, "ola-2026-11.ddf")));
        var fake = Path.Combine(files, "falso", "ola-2026-10.ddf");
        Directory.CreateDirectory(Path.GetDirectoryName(fake)!);
        await File.WriteAllTextAsync(fake, "esto no es una base de casos", TestContext.Current.CancellationToken);
        Assert.Contains("DDF de Dimensions", await Upload(admin, id, "2026-10", mdd, second: fake));
        Assert.Empty(store.State(Study()).Files);
        Assert.Contains("300 casos", await Upload(admin, id, "2026-10", ddf, second: mdd));
        // El orden en que se eligen los archivos no cambia la huella.
        Assert.Contains("huella es idéntica", await Upload(admin, id, "2026-09", mdd, second: ddf));

        var page = $"/estudios/{id}/olas/2026-10/mapeo";
        await Send(admin, page, page + "/aprobar-sugeridas", []);
        foreach (var m in store.State(Study()).Mapping.Where(m => m.Status == MappingStatus.Suggested).ToList())
            await Send(admin, page, page + "-real", new() { ["variable"] = m.Name, ["decision"] = "aprobar", ["concepto"] = m.Concept!, ["nombre"] = m.Alias, ["escala"] = m.Scale ?? "", ["especiales"] = m.Special });
        Assert.Empty(store.Blockers(Study()));
        Assert.Contains("El tiempo de espera", await admin.Html($"{page}?variable={Uri.EscapeDataString("P4[{espera}].nota")}"));
        // Las mismas cifras que el SPSS con los mismos casos.
        var dashboard = await admin.Html($"/estudios/{id}/cex");
        Assert.Contains("63,2%", dashboard);
        Assert.Contains("22,2", dashboard);
        Assert.Contains("Correspondencia MDD y DDF", await admin.Html($"/estudios/{id}/olas/2026-10/carga"));

        // Procesos: la ficha comercial propone tablas y banners, y el Excel sale con esa forma.
        using (var p = System.Diagnostics.Process.Start(Engine.Python, [Path.Combine(Engine.Root, "tests/fixtures/crear_ficha.py"), files])) { await p.WaitForExitAsync(TestContext.Current.CancellationToken); Assert.Equal(0, p.ExitCode); }
        var processes = $"/estudios/{id}/procesos";
        Assert.Contains("Todavía no hay procesos", await admin.Html(processes));
        Assert.Contains("no es un Excel válido", await SendFile(admin, processes, processes + "/ficha", mdd));
        Assert.Empty(store.State(Study()).Processes);
        var read = await SendFile(admin, processes, processes + "/ficha", Path.Combine(files, "ficha.xlsx"));
        Assert.Contains("3 procesos y 14 tablas", read);
        Assert.Contains("Banner «PLANETA»", read);
        Assert.Equal("990001234", store.State(Study()).ProcessCode);
        Assert.Contains("3 códigos de P9_COD", await SendFile(admin, processes, processes + "/temas", Path.Combine(files, "proceso-anterior.xlsx")));
        var total = store.State(Study()).Processes[0];
        var detail = await admin.Html($"{processes}/{total.Id}");
        Assert.Contains("Sat Neta (6+7) - (1a4)", detail);
        Assert.Contains("010.POSITIVOS.ATENCIÓN", detail);
        Assert.Contains("Filtro: Notas de 6 a 7", detail);
        ProcessPlan Plan() => store.State(Study()).Processes.Single(p => p.Id == total.Id);
        await Send(admin, processes, $"{processes}/{total.Id}", new() { ["agregarBanner"] = "CANAL", ["conBase"] = "Clasificacion.D1" });
        Assert.Equal([new("Clasificacion.D1", true), new("Clasificacion.D2", false), new("CANAL", true)], Plan().Banners);
        await Send(admin, processes, $"{processes}/{total.Id}", new() { ["subir"] = "1" });
        await Send(admin, processes, $"{processes}/{total.Id}", new() { ["quitarTabla"] = "10", ["quitarBanner"] = "CANAL" });
        Assert.Equal(("P9_COD", "P1", 10, 2), (Plan().Tables[0].Question, Plan().Tables[1].Question, Plan().Tables.Count, Plan().Banners.Count));
        Assert.Contains("desde y hasta qué nota", await Send(admin, processes, $"{processes}/{total.Id}/tabla/1", new() { ["filtro"] = "P1", ["desde"] = "5" }));
        await Send(admin, processes, $"{processes}/{total.Id}/tabla/1", new() { ["titulo"] = "Título propio", ["filtro"] = "P1", ["desde"] = "5", ["hasta"] = "5" });
        Assert.Equal(("Título propio", "Notas 5", "P1", 5), (Plan().Tables[1].Title, Plan().Tables[1].Name, Plan().Tables[1].Filter, Plan().Tables[1].Low));
        Assert.Equal(HttpStatusCode.NotFound, (await admin.Post(processes, $"{processes}/{total.Id}/tabla/99", [])).StatusCode);
        foreach (var file in new[] { "excel?archivo=Proceso%20cruces", "excel?archivo=Proceso%20total&periodo=q", "abiertas" })
            Assert.Equal((byte)'P', (await admin.Http.GetByteArrayAsync($"{processes}/{file}", TestContext.Current.CancellationToken))[0]);
        Assert.Equal(HttpStatusCode.NotFound, await admin.Status($"{processes}/excel?archivo=otro"));
        Assert.Equal(HttpStatusCode.NotFound, await admin.Status($"{processes}/noexiste"));
        Assert.Contains("Proceso cruces", await admin.Html($"/estudios/{id}/olas/2026-10/entregables"));
        await Send(admin, processes, processes + "/temas/editar", new() { ["pregunta"] = "P9_COD", ["codigo"] = "Es caro", ["tema"] = "020.PRECIO" });
        Assert.Equal("020.PRECIO", Assert.Single(store.State(Study()).Themes["P9_COD"]).Value);
        // Una variable que se excluye deja el proceso avisado, no roto.
        await app.Services.GetRequiredService<StudyWorkflow>().Change(Study(), x => x.Mapping = [.. x.Mapping.Select(m => m.Name == "Clasificacion.D1" ? m with { Status = MappingStatus.Rejected } : m)], TestContext.Current.CancellationToken);
        Assert.Contains("ya no están en el estudio", await admin.Html($"{processes}/{total.Id}"));
        await app.Services.GetRequiredService<StudyWorkflow>().Change(Study(), x => x.Mapping = [.. x.Mapping.Select(m => m.Name == "Clasificacion.D1" ? m with { Status = MappingStatus.Approved } : m)], TestContext.Current.CancellationToken);
        await Send(admin, processes, $"{processes}/{store.State(Study()).Processes[1].Id}/eliminar", []);
        store.Reload(Study().Id);
        Assert.Equal(["Total", "Cruce 2"], store.State(Study()).Processes.Select(p => p.Name));

        // El informe nombra las primeras y despliega la lista completa, también en la descarga.
        var report = await app.Services.GetRequiredService<EngineClient>().Validation(Study().DatasetKey!, "202610", false, TestContext.Current.CancellationToken);
        var empty = report.Checks.Single(c => c.Name == "Variables vacías").Items!;
        Assert.Equal(store.State(Study()).Mapping.Where(m => m.Empty).Select(m => m.Name).Order(), empty.Order());
        Assert.Contains($"Ver las {empty.Count}", await admin.Html($"/estudios/{id}/olas/2026-10/carga"));
        Assert.Contains(string.Join(", ", empty), await admin.Html($"/estudios/{id}/olas/2026-10/carga/informe"));

        // Volver a leer el mismo archivo propone la escala que antes no se reconocía y conserva lo aprobado.
        await app.Services.GetRequiredService<StudyWorkflow>().Change(Study(), x => x.Mapping = [.. x.Mapping.Select(m => m.Name == "P2" ? m with { Concept = null, Scale = null, Status = MappingStatus.Unmapped } : m)], TestContext.Current.CancellationToken);
        Assert.Contains("Ola 2026-10 reemplazada", await Upload(admin, id, "2026-10", mdd, replace: true, second: ddf));
        var mapping = store.State(Study()).Mapping.ToDictionary(m => m.Name);
        Assert.Equal(("cex.nps", "0 a 10", MappingStatus.Suggested), (mapping["P2"].Concept, mapping["P2"].Scale, mapping["P2"].Status));
        Assert.Equal(("cex.satisfaction_overall", MappingStatus.Approved), (mapping["P1"].Concept, mapping["P1"].Status));

        // Una ola leída con una versión anterior del lector se actualiza sin subir el archivo.
        Assert.False(store.State(Study()).Files.Single().Outdated);
        Assert.DoesNotContain("Volver a leer", await admin.Html(page));
        await app.Services.GetRequiredService<StudyWorkflow>().Change(Study(), x =>
        {
            x.Mapping = [.. x.Mapping.Select(m => m.Name == "P2" ? m with { Concept = null, Scale = null, Status = MappingStatus.Unmapped, Options = [new("_0", "_0")] } : m)];
            x.Files = [.. x.Files.Select(f => f with { Reader = 0 })];
        }, TestContext.Current.CancellationToken);
        var old = store.State(Study()).Files.Single();
        Assert.Contains("Volver a leer", await admin.Html(page));
        // Si el original guardado no es el que se cargó, no cambia nada.
        var original = Path.Combine(_root, "studies", id, "files", old.FileId, "original.mdd");
        var bytes = await File.ReadAllBytesAsync(original, TestContext.Current.CancellationToken);
        File.SetAttributes(original, FileAttributes.Normal);
        await File.AppendAllTextAsync(original, " ", TestContext.Current.CancellationToken);
        Assert.Contains("no coincide con su huella", await Send(admin, page, $"/estudios/{id}/olas/2026-10/carga/releer", []));
        Assert.Equal(old, store.State(Study()).Files.Single());
        await File.WriteAllBytesAsync(original, bytes, TestContext.Current.CancellationToken);
        Assert.Contains("leído otra vez", await Send(admin, page, $"/estudios/{id}/olas/2026-10/carga/releer", []));
        var now = store.State(Study());
        Assert.False(now.Files.Single().Outdated);
        Assert.NotEqual(old.FileId, now.Files.Single().FileId);
        Assert.Equal(("cex.nps", "0 a 10", MappingStatus.Suggested), now.Mapping.Where(m => m.Name == "P2").Select(m => (m.Concept, m.Scale, m.Status)).Single());
        Assert.Equal(MappingStatus.Approved, now.Mapping.Single(m => m.Name == "P1").Status);
    }

    [Fact]
    public async Task Un_archivo_con_varias_olas_se_separa_por_una_variable_o_por_una_fecha()
    {
        Assert.SkipWhen(Server is null, "Defina PDD_SQL con la conexión a un SQL Server de pruebas.");
        var ct = TestContext.Current.CancellationToken;
        var files = Path.Combine(_root, "origen");
        using (var p = System.Diagnostics.Process.Start(Engine.Python, [Path.Combine(Engine.Root, "tests/fixtures/crear_sav.py"), files])) { await p.WaitForExitAsync(ct); Assert.Equal(0, p.ExitCode); }
        await using var app = new RealApp(Connection, _root);
        await app.WaitEngine();
        Assert.Null(await app.Services.GetRequiredService<AccountDirectory>().CreateFirst(Admin, "Persona de Prueba", Password));
        var (admin, _) = await Enroll(app, Admin, Password);
        var store = app.Services.GetRequiredService<PlatformStore>();
        await Send(admin, "/administracion", "/administracion/clientes", new() { ["nombre"] = "Cliente inventado" });
        await Send(admin, "/estudios", "/estudios", new() { ["nombre"] = "Acumulado", ["cliente"] = store.Clients[0].Id, ["modulo"] = "CEX", ["origen"] = "SPSS" });
        var user = store.Users.Single();
        Study Study() => store.StudiesFor(user).Single();
        int[] Cases() => [.. Study().Waves.Select(w => w.Cases)];
        var id = Study().Id;

        // Agosto ya existe con otro archivo.
        await Upload(admin, id, "2026-08", Path.Combine(files, "ola-2026-11.sav"));
        // Un archivo con varias olas queda en espera, aunque se haya escrito un mes: el histórico no cambia.
        var chosen = await Upload(admin, id, "2026-10", Path.Combine(files, "acumulado.sav"));
        Assert.Contains("Trae más de una ola", chosen);
        Assert.Equal([301], Cases());
        var file = Assert.Single(store.State(Study()).Waiting).FileId;
        var page = $"/estudios/{id}/archivos/{file}/olas";
        Assert.Contains("Medición AGOSTO 2026", chosen);
        Assert.Contains("1 encuesta no tiene valor en OLA", chosen);
        // Propone la más reciente que falta. Agosto ya está, de otro archivo.
        Assert.Contains("value=\"2\" checked", chosen);
        Assert.Single(Regex.Matches(chosen, "name=\"procesar\" value=\"\\d+\" checked"));
        Assert.Contains("En el histórico, de otro archivo", chosen);
        // El mismo archivo no se guarda dos veces.
        Assert.Contains("ya estaba cargado", await Upload(admin, id, "", Path.Combine(files, "acumulado.sav")));
        Assert.Equal(file, Assert.Single(store.State(Study()).Waiting).FileId);
        // Se puede mirar antes de procesar, y descartar.
        Assert.Contains("900 registros", await admin.Html($"/estudios/{id}/base?fuente=archivo-{file}"));
        await Send(admin, page, $"/estudios/{id}/archivos/{file}/descartar", []);
        Assert.Empty(store.State(Study()).Waiting);
        Assert.Equal(HttpStatusCode.NotFound, await admin.Status(page));

        await Upload(admin, id, "", Path.Combine(files, "acumulado.sav"));
        file = Assert.Single(store.State(Study()).Waiting).FileId;
        page = $"/estudios/{id}/archivos/{file}/olas";
        await Send(admin, page, page, new() { ["accion"] = "todo", ["mes"] = "2026-10" });
        Assert.Equal([301, 900], Cases());
        await Send(admin, $"/estudios/{id}/olas/2026-10/mapeo", $"/estudios/{id}/olas/2026-10/mapeo/aprobar-sugeridas", []);
        Assert.Contains("encuestas de otros meses", await admin.Html($"/estudios/{id}/olas/2026-10/carga"));

        Task<HttpResponseMessage> Apply(string mode, string variable, bool replace, params (string Value, string Month)[] rows) => admin.PostMany(page, page,
            [new("accion", "aplicar"), new("modo", mode), new("variable", variable), new("reemplazar", replace ? "true" : "false"), .. rows.SelectMany((r, i) => new KeyValuePair<string, string>[] { new("procesar", $"{i}"), new("valor", r.Value), new("mes", r.Month) })]);
        (string, string)[] all = [("Medición AGOSTO 2026", "2026-08"), ("Medición septiembre 2026", "2026-09"), ("Medición Octubre 2026", "2026-10")];
        // Solo octubre: el resto del archivo se descarta. Septiembre se suma después, y octubre sigue igual.
        await Apply("variable", "OLA", false, all[2]);
        Assert.Equal([301, 300], Cases());
        await Apply("variable", "OLA", false, all[1]);
        Assert.Equal([301, 300, 300], Cases());
        // Lo que ya está no cambia si no se pide.
        Assert.Contains("ya está en el histórico", WebUtility.HtmlDecode(await (await Apply("variable", "OLA", false, all[0])).Content.ReadAsStringAsync(ct)));
        Assert.Contains("Marque la ola", await Send(admin, page, page, new() { ["accion"] = "aplicar", ["modo"] = "variable", ["variable"] = "OLA", ["valor"] = "Medición Octubre 2026", ["mes"] = "2026-10" }));
        await Send(admin, $"/estudios/{id}/olas/2026-10/mapeo", $"/estudios/{id}/olas/2026-10/mapeo/aprobar-sugeridas", []);
        Assert.True((await Apply("variable", "OLA", false, all)).IsSuccessStatusCode);
        Assert.Equal([301, 300, 300], Cases());
        Assert.NotEqual(file, store.State(Study()).File("202608")!.FileId);
        Assert.Equal(["Medición septiembre 2026"], store.State(Study()).File("202609")!.Select!.Values);

        // Con «Reemplazar» sí cambian; por fecha, cinco entrevistas pasan a octubre.
        await Apply("variable", "OLA", true, all);
        Assert.Equal([299, 300, 300], Cases());
        Task<HttpResponseMessage> Dates(string action, bool replace, params (string First, string Last, string Month)[] rows) => admin.PostMany(page, page,
            [new("accion", action), new("modo", "fecha"), new("variable", "FECHA"), new("reemplazar", replace ? "true" : "false"), .. rows.SelectMany((r, i) => new KeyValuePair<string, string>[] { new(r.Month == "" ? "otro" : "procesar", $"{i}"), new("inicio", r.First), new("termino", r.Last), new("mes", r.Month) })]);
        // Recalcular y agregar solo muestran.
        Assert.Contains("value=\"2026-10-29\"", await (await Dates("agregar", false, ("2026-09-01", "2026-10-28", "2026-09"))).Content.ReadAsStringAsync(ct));
        Assert.Equal([299, 300, 300], Cases());
        // Otro criterio sobre el mismo archivo podría repetir encuestas: no quita olas sin pedirlo.
        Assert.Contains("puede compartir encuestas", WebUtility.HtmlDecode(await (await Dates("aplicar", false, ("2026-11-01", "2026-11-30", "2026-11"))).Content.ReadAsStringAsync(ct)));
        Assert.Contains("se cruzan", WebUtility.HtmlDecode(await (await Dates("aplicar", true, ("2026-09-01", "2026-09-30", "2026-09"), ("2026-09-30", "2026-10-31", "2026-10"))).Content.ReadAsStringAsync(ct)));
        Assert.Contains("dos veces", WebUtility.HtmlDecode(await (await Dates("aplicar", true, ("2026-09-01", "2026-09-30", "2026-09"), ("2026-10-01", "2026-10-31", "2026-09"))).Content.ReadAsStringAsync(ct)));
        Assert.Equal([299, 300, 300], Cases());
        await Dates("aplicar", true, ("2026-08-01", "2026-08-31", ""), ("2026-09-01", "2026-09-30", "2026-09"), ("2026-10-01", "2026-10-31", "2026-10"));
        Assert.Equal([295, 305], Cases());
        Assert.Equal(["202609", "202610"], Study().Waves.Select(w => w.Wave));

        // Un mes mal escrito o un valor sin mes no cambian nada.
        await Apply("variable", "OLA", false, ("Medición Octubre 2026", "octubre"));
        await Apply("variable", "FONO", false, ("no existe", "2026-10"));
        Assert.Equal([295, 305], Cases());

        // Eliminar exige justificación, queda registrado y se puede restaurar.
        var records = $"/estudios/{id}/olas/2026-10/registros";
        Assert.Contains("305 registros en uso", await admin.Html(records));
        var six = new Dictionary<string, string> { ["variable"] = "P2", ["valor"] = "6", ["todos"] = "true", ["esperados"] = "61" };
        Assert.Contains("Escriba la justificación", await Send(admin, records, records + "/eliminar", new(six) { ["motivo"] = "porque sí" }));
        const string why = "Entrevistas anuladas por supervisión en la revisión de audios";
        Assert.Contains("Los resultados cambiaron", await Send(admin, records, records + "/eliminar", new(six) { ["motivo"] = why, ["esperados"] = "7" }));
        Assert.Contains("busque primero", await Send(admin, records, records + "/eliminar", new() { ["todos"] = "true", ["esperados"] = "305", ["motivo"] = why }));
        Assert.Equal([295, 305], Cases());
        var total = int.Parse(Regex.Match(await admin.Html(records + "?variable=P2&valor=6"), "name=\"esperados\" value=\"(\\d+)\"").Groups[1].Value);
        Assert.Contains("registros eliminados", await Send(admin, records, records + "/eliminar", new(six) { ["motivo"] = why, ["esperados"] = $"{total}" }));
        Assert.Equal([295, 305 - total], Cases());
        await Send(admin, records, records + "/eliminar", new() { ["ids"] = "10001", ["fila"] = "601", ["motivo"] = "=El encuestado pidió retirar sus respuestas" });
        Assert.Equal([295, 304 - total], Cases());
        // Una fila que no es de esta ola no se elimina.
        await Send(admin, records, records + "/eliminar", new() { ["fila"] = "310", ["motivo"] = why });
        Assert.Equal([295, 304 - total], Cases());
        var csv = await admin.Html(records + "/descargar");
        Assert.Contains($"\"10001\";\"602\";\"2026-10\";\"Eliminado\";\"'=El encuestado", csv);
        Assert.Contains(why, csv);
        Assert.Contains(store.Audit(50), a => a.Action.Contains("Eliminó") && a.Action.Contains(why));
        await Send(admin, records, records + "/restaurar", new() { ["eliminacion"] = store.State(Study()).Removals[0].Id });
        Assert.Equal([295, 304], Cases());
        Assert.Contains("Restaurado", await admin.Html(records));

        // La base se puede mirar: la ola sin los eliminados y el archivo completo, y ninguna variable está protegida.
        var data = $"/estudios/{id}/base";
        Assert.Contains("304 registros", await admin.Html($"{data}?fuente=ola-202610"));
        var whole = await admin.Html($"{data}?fuente=archivo-{file}&registro=10001");
        Assert.Contains("900 registros", whole);
        Assert.Contains("10001", whole);
        var listed = await admin.Html($"{data}?fuente=archivo-{file}&vista=variables&variable=P2");
        Assert.DoesNotContain("volver a leer", listed);
        Assert.Contains("vista=registros&buscar=&variable=P2&valor=6", listed);
        foreach (var url in new[] { "&vista=variables&variable=FONO", "&variable=FONO", "&buscar=FONO" })
            Assert.Matches(@"\b9\d{8}\b", await admin.Html($"{data}?fuente=archivo-{file}{url}"));
        Assert.Equal(HttpStatusCode.NotFound, await admin.Status($"{data}?fuente=archivo-otro"));

        // La autorización: una respuesta decide en qué registros se ocultan las variables elegidas.
        var consent = $"/estudios/{id}/olas/2026-10/autorizacion";
        var offered = await admin.Html(consent);
        Assert.Matches("value=\"AUTORIZA\" selected", offered);  // se propone sola
        Assert.Matches("name=\"ocultar\" value=\"FONO\" checked", offered);
        Assert.Null(store.State(Study()).Consent);
        Assert.Contains("al menos una respuesta", await Send(admin, consent, consent, new() { ["variable"] = "AUTORIZA", ["ocultar"] = "FONO" }));
        Assert.Contains("al menos una variable", await Send(admin, consent, consent, new() { ["variable"] = "AUTORIZA", ["valores"] = "2" }));
        Assert.Contains("al menos una variable", await Send(admin, consent, consent, new() { ["variable"] = "AUTORIZA", ["valores"] = "2", ["ocultar"] = "FOLIO" }));
        Assert.Null(store.State(Study()).Consent);
        var free = Study().DatasetKey;
        Assert.Contains("Regla vigente", await Send(admin, consent, consent, new() { ["variable"] = "AUTORIZA", ["valores"] = "2", ["ocultar"] = "FONO" }));
        Assert.Equal(("AUTORIZA", "2", "FONO"), (store.State(Study()).Consent!.Variable, store.State(Study()).Consent!.Values.Single(), store.State(Study()).Consent!.Hide.Single()));
        Assert.NotEqual(free, Study().DatasetKey);  // los entregables anteriores quedan vencidos
        Assert.Contains(store.Audit(20), a => a.Action.Contains("según AUTORIZA se ocultan 1 variables: FONO"));
        Assert.DoesNotMatch(@"<td>\s*9\d{8}\b", await admin.Html($"{data}?fuente=archivo-{file}&buscar=FONO&variable=FONO&valor=No autoriza"));
        Assert.Contains("90 encontrados", await admin.Html($"{data}?fuente=archivo-{file}&variable=FONO&valor=No autoriza"));
        Assert.Contains("810 encontrados", await admin.Html($"{data}?fuente=archivo-{file}&variable=AUTORIZA&valor=1"));
        Assert.Matches(@"<td>\s*9\d{8}\b", await admin.Html($"{data}?fuente=archivo-{file}&buscar=FONO&variable=AUTORIZA&valor=1"));
        Assert.Equal(HttpStatusCode.NotFound, await admin.Status("/estudios/otro/olas/2026-10/autorizacion"));
        await Send(admin, consent, consent + "/quitar", []);
        Assert.Null(store.State(Study()).Consent);
        Assert.Equal(free, Study().DatasetKey);

        // Releer conserva la separación, los eliminados y guarda una sola copia nueva.
        await app.Services.GetRequiredService<StudyWorkflow>().Change(Study(), x => x.Files = [.. x.Files.Select(f => f with { Reader = 0 })], ct);
        await Send(admin, $"/estudios/{id}/olas/2026-10/mapeo", $"/estudios/{id}/olas/2026-10/carga/releer", []);
        Assert.Equal([295, 304], Cases());
        Assert.NotEqual(file, Assert.Single(store.State(Study()).Files.Select(f => f.FileId).Distinct()));
    }

    [Fact]
    public async Task Un_estudio_real_se_carga_se_calcula_y_sobrevive_a_un_reinicio()
    {
        Assert.SkipWhen(Server is null, "Defina PDD_SQL con la conexión a un SQL Server de pruebas.");
        var files = Path.Combine(_root, "origen");
        using (var p = System.Diagnostics.Process.Start(Engine.Python, [Path.Combine(Engine.Root, "tests/fixtures/crear_sav.py"), files])) { await p.WaitForExitAsync(TestContext.Current.CancellationToken); Assert.Equal(0, p.ExitCode); }
        string id, key;
        const string wave1 = "/olas/2026-10", wave2 = "/olas/2026-11";

        await using (var app = new RealApp(Connection, _root))
        {
            await app.WaitEngine();
            // La primera cuenta no se puede crear desde otro equipo.
            Assert.Contains("mismo servidor", await app.Open().Html("/configurar"));
            var accounts = app.Services.GetRequiredService<AccountDirectory>();
            Assert.NotNull(await accounts.CreateFirst(Admin, "Persona de Prueba", "corta"));
            Assert.Null(await accounts.CreateFirst(Admin, "Persona de Prueba", Password));
            Assert.NotNull(await accounts.CreateFirst("otra@prueba.invalid", "Otra", Password));

            var wrong = await app.Open().Post("/ingresar", "/ingresar", new() { ["correo"] = Admin, ["clave"] = "Demo-2026" });
            Assert.Equal(HttpStatusCode.Unauthorized, wrong.StatusCode);
            (var admin, key) = await Enroll(app, Admin, Password);

            var store = app.Services.GetRequiredService<PlatformStore>();
            Assert.Empty(store.Clients);
            await Send(admin, "/administracion", "/administracion/clientes", new() { ["nombre"] = "Cliente inventado" });
            await Send(admin, "/estudios", "/estudios", new() { ["nombre"] = "Atención", ["cliente"] = store.Clients[0].Id, ["modulo"] = "CEX", ["origen"] = "SPSS" });
            var user = store.Users.Single();
            id = store.StudiesFor(user).Single().Id;
            Study Study() => store.StudiesFor(user).Single();

            Assert.Contains("300 casos", await Upload(admin, id, "2026-10", Path.Combine(files, "ola-2026-10.sav")));
            Assert.Contains("huella es idéntica", await Upload(admin, id, "2026-09", Path.Combine(files, "ola-2026-10.sav")));
            var mapping = await admin.Html($"/estudios/{id}{wave1}/mapeo");
            Assert.DoesNotContain("Protegida", mapping);
            Assert.DoesNotContain("912345", mapping);

            await Send(admin, $"/estudios/{id}{wave1}/mapeo", $"/estudios/{id}{wave1}/mapeo/aprobar-sugeridas", []);
            foreach (var m in store.State(Study()).Mapping.Where(m => m.Status == MappingStatus.Suggested).ToList())
                await Send(admin, $"/estudios/{id}{wave1}/mapeo", $"/estudios/{id}{wave1}/mapeo-real", new() { ["variable"] = m.Name, ["decision"] = "aprobar", ["concepto"] = m.Concept!, ["nombre"] = m.Alias, ["escala"] = m.Scale ?? "", ["especiales"] = m.Special });
            Assert.Empty(store.Blockers(Study()));
            // Cifras calculadas a mano en crear_sav.py.
            var dashboard = await admin.Html($"/estudios/{id}/cex");
            Assert.Contains("63,2%", dashboard);
            Assert.Contains("22,2", dashboard);

            // Un corte imposible no cambia nada.
            var version = store.State(Study()).MappingVersion;
            await Send(admin, $"/estudios/{id}{wave1}/mapeo", $"/estudios/{id}{wave1}/mapeo-real", new() { ["variable"] = "P1", ["decision"] = "aprobar", ["concepto"] = "cex.satisfaction_overall", ["nombre"] = "Satisfacción", ["escala"] = "1 a 7", ["favorables"] = "5-7", ["desfavorables"] = "1-5" });
            Assert.Equal(version, store.State(Study()).MappingVersion);

            // Segunda ola: un ID repetido bloquea hasta decidir.
            await Upload(admin, id, "2026-11", Path.Combine(files, "ola-2026-11.sav"));
            Assert.Contains(store.Blockers(Study()), b => b.Contains("error"));
            Assert.Equal(["202610"], store.CalculableWaves(Study()));
            await Send(admin, $"/estudios/{id}{wave2}/carga", $"/estudios/{id}{wave2}/carga/duplicados", []);
            Assert.Equal(300, Study().Waves[^1].Cases);

            // Cambio de cuestionario: la zona nueva.
            var changes = store.State(Study()).ChangeKeys.Count;
            Assert.True(changes > 0);
            for (var i = 0; i < changes; i++) await Send(admin, $"/estudios/{id}{wave2}/cambios", $"/estudios/{id}{wave2}/cambios", new() { ["cambio"] = $"{i}", ["resolucion"] = "Equivalent" });
            await Send(admin, $"/estudios/{id}{wave2}/cambios", $"/estudios/{id}{wave2}/cambios/aplicar", []);
            Assert.Equal(["202610", "202611"], store.CalculableWaves(Study()));
            foreach (var url in new[] { $"{wave2}/carga", $"{wave2}/mapeo", $"{wave2}/mapeo?variable=P1", $"{wave2}/cambios", $"{wave2}/ponderacion", $"{wave2}/ponderacion?metodo=rim", $"{wave2}/abiertas/P14", "/tablas/estandar", "/cex", "/drivers", $"{wave2}/entregables" })
                await admin.Html($"/estudios/{id}{url}");

            // Peso por metas y entregable.
            var fields = new List<KeyValuePair<string, string>> { new("metodo", "rim"), new("minimo", "0,2"), new("maximo", "5"), new("iteraciones", "100"), new("convergencia", "0,0001"), new("cat", "Sexo|Hombre"), new("meta", "40"), new("cat", "Sexo|Mujer"), new("meta", "60") };
            var weighted = await admin.PostMany($"/estudios/{id}{wave2}/ponderacion", $"/estudios/{id}{wave2}/ponderacion", fields);
            Assert.True(weighted.IsSuccessStatusCode);
            Assert.Equal("peso_v1", store.State(Study()).WeightName);
            await Send(admin, $"/estudios/{id}{wave2}/entregables", $"/estudios/{id}{wave2}/entregables/generar", new() { ["tipo"] = "excel_client" });
            Assert.Single(store.State(Study()).Artifacts);

            // La base SPSS se descarga, queda en la auditoría y no se puede aprobar ni publicar.
            await Send(admin, $"/estudios/{id}{wave2}/entregables", $"/estudios/{id}{wave2}/entregables/generar", new() { ["tipo"] = "spss" });
            var sav = await admin.Http.GetAsync($"/estudios/{id}{wave2}/entregables/archivo/spss", TestContext.Current.CancellationToken);
            Assert.Equal("2026-11_base_procesada.sav", sav.Content.Headers.ContentDisposition!.FileName!.Trim('"'));
            Assert.Equal("$FL2"u8.ToArray(), (await sav.Content.ReadAsByteArrayAsync(TestContext.Current.CancellationToken))[..4]);
            Assert.Contains(store.Audit(5), a => a.Action.StartsWith("Descargó Base procesada en SPSS"));
            Assert.Equal(HttpStatusCode.NotFound, (await admin.Post($"/estudios/{id}{wave2}/entregables", $"/estudios/{id}{wave2}/entregables/revision", new() { ["tipo"] = "spss", ["estado"] = "Approved" })).StatusCode);
            Assert.Contains("Seleccione al menos un entregable", await Send(admin, $"/estudios/{id}{wave2}/entregables", $"/estudios/{id}{wave2}/entregables/publicar", new() { ["sel"] = "spss", ["horas"] = "24" }));
            Assert.Empty(store.PublicationsOf(id));

            // El trimestre es una sola base con las dos olas y tiene su propio peso. La ola conserva el suyo.
            var quarter = $"/estudios/{id}{wave2}/ponderacion?periodo=q";
            Assert.Contains("Peso de su ola, en uso", await admin.Html(quarter));
            var before = await admin.Html($"/estudios/{id}/cex?periodo=q");
            Assert.Contains("una sola base con 2 olas, 2026-10, 2026-11", before);
            Assert.Contains("600 casos", before);
            Assert.Contains("Sin datos de 2026-12", before);
            await admin.PostMany(quarter, $"/estudios/{id}{wave2}/ponderacion", [.. fields, new("periodo", "q")]);
            Assert.Equal(["2026T4", "202611"], store.State(Study()).Weights.Keys.Order(StringComparer.Ordinal).Reverse());
            Assert.Contains("Usa su propia ponderación (peso_2026-T4_v1)", await admin.Html($"/estudios/{id}/cex?periodo=q"));
            Assert.Equal("peso_v1", store.State(Study()).WeightName);
            Assert.NotNull(store.Deliverable(Study(), "202611", "excel_client").File); // lo de la ola sigue vigente
            Assert.Contains("cada encuesta conserva el peso de su ola", await admin.Html($"/estudios/{id}/cex?periodo=m3"));
            foreach (var url in new[] { "/tablas/estandar?periodo=q", "/drivers?periodo=ytd", $"{wave2}/entregables?periodo=q", $"{wave2}/ponderacion?periodo=ytd", $"{wave2}/ponderacion?periodo=q&metodo=cells" })
                await admin.Html($"/estudios/{id}{url}");

            // Entregables del trimestre: aparte de los de la ola, los mismos desde cualquiera de sus olas.
            var deliver = $"/estudios/{id}{wave2}/entregables?periodo=q";
            await Send(admin, deliver, $"/estudios/{id}{wave2}/entregables/generar?periodo=q", []);
            Assert.Contains("3 de 3 indicadores", await admin.Html(deliver));
            Assert.Contains("3 de 3 indicadores", await admin.Html($"/estudios/{id}/olas/2026-10/entregables?periodo=q"));
            sav = await admin.Http.GetAsync($"/estudios/{id}{wave2}/entregables/archivo/spss?periodo=q", TestContext.Current.CancellationToken);
            Assert.Equal("2026-T4_base_procesada.sav", sav.Content.Headers.ContentDisposition!.FileName!.Trim('"'));

            // Volver al peso de cada ola quita el del trimestre. Se elige otra vez para comprobar que se conserva al reiniciar.
            await admin.Post(quarter, $"/estudios/{id}{wave2}/ponderacion", new() { ["periodo"] = "q", ["metodo"] = "waves", ["minimo"] = "0,2", ["maximo"] = "5", ["iteraciones"] = "100", ["convergencia"] = "0,0001" });
            Assert.Equal(["202611"], store.State(Study()).Weights.Keys);
            Assert.Null(store.Deliverable(Study(), "2026T4", "excel_client").File);
            await admin.PostMany(quarter, $"/estudios/{id}{wave2}/ponderacion", [.. fields, new("periodo", "q")]);

            // Quien no tiene acceso recibe 404; con acceso, entra. Restablecer cierra la sesión.
            var created = await admin.Post("/administracion", "/administracion/usuarios", new() { ["nombre"] = "Ana Inventada", ["correo"] = "ana@prueba.invalid", ["rol"] = Roles.Analyst });
            var temporary = Temporary().Match(await created.Content.ReadAsStringAsync(TestContext.Current.CancellationToken)).Groups[1].Value;
            var (analyst, _) = await Enroll(app, "ana@prueba.invalid", temporary, "Otra-Clave-Inventada-1");
            Assert.Equal(HttpStatusCode.NotFound, await analyst.Status($"/estudios/{id}/cex"));
            var ana = store.Users.Single(u => u.Email.StartsWith("ana"));
            await Send(admin, "/administracion", $"/administracion/usuarios/{ana.Id}/estudios", new() { ["estudios"] = id });
            Assert.Equal(HttpStatusCode.OK, await analyst.Status($"/estudios/{id}/cex"));
            // El rol Analista elimina registros de sus estudios, aunque no entra a Carga.
            Assert.Equal(HttpStatusCode.OK, await analyst.Status($"/estudios/{id}{wave2}/registros"));
            Assert.Equal(HttpStatusCode.OK, await analyst.Status($"/estudios/{id}/base"));
            Assert.NotEqual(HttpStatusCode.OK, await analyst.Status($"/estudios/{id}{wave2}/carga"));
            var cases = Study().Waves[^1].Cases;
            Assert.Contains("Un registro eliminado", await Send(analyst, $"/estudios/{id}{wave2}/registros", $"/estudios/{id}{wave2}/registros/eliminar", new() { ["fila"] = "5", ["motivo"] = "Entrevista anulada por supervisión" }));
            Assert.Equal((cases - 1, "Ana Inventada"), (Study().Waves[^1].Cases, store.State(Study()).Removals.Single().User));
            Assert.True(store.State(Study()).Weights.ContainsKey("202611"));
            await Send(admin, $"/estudios/{id}{wave2}/registros", $"/estudios/{id}{wave2}/registros/restaurar", new() { ["eliminacion"] = store.State(Study()).Removals.Single().Id });
            Assert.Equal(cases, Study().Waves[^1].Cases);
            await Send(admin, "/administracion", $"/administracion/usuarios/{ana.Id}/restablecer", []);
            Assert.Contains("Contraseña", await analyst.Html("/estudios"));
        }

        await using (var app = new RealApp(Connection, _root))
        {
            await app.WaitEngine();
            var b = app.Open();
            await b.Post("/ingresar", "/ingresar", new() { ["correo"] = Admin, ["clave"] = Password });
            await b.Post("/ingresar/codigo", "/ingresar/codigo", new() { ["codigo"] = Totp(key) });
            Assert.Contains("63", await b.Html($"/estudios/{id}/cex"));
            var store = app.Services.GetRequiredService<PlatformStore>();
            var study = store.StudiesFor(store.Users.Single(u => u.Role == Roles.Admin)).Single();
            Assert.Equal(["202610", "202611"], store.CalculableWaves(study));
            Assert.Equal(("peso_v1", "peso_2026-T4_v2"), (store.State(study).WeightName, store.State(study).WeightLabel("2026T4")));
            Assert.NotEmpty(store.State(study).Artifacts[("202611", "excel_client")].Content);
            Assert.NotEmpty(store.State(study).Artifacts[("2026T4", "excel_client")].Content);
            Assert.Contains(store.Audit(), a => a.Action.Contains("Resolvió ID duplicados"));
        }
        // La auditoría no se puede modificar ni desde fuera de la aplicación.
        await Assert.ThrowsAsync<SqlException>(() => Execute(Connection, "DELETE FROM AuditEvent"));
        // Los valores de las encuestas no quedan en los archivos de estructura.
        Assert.DoesNotContain(Directory.EnumerateFiles(Path.Combine(_root, "studies"), "*.json", SearchOption.AllDirectories), f => File.ReadAllText(f).Contains("Persona inventada"));
    }

}
