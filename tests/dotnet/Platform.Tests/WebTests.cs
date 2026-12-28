using System.Net;
using System.Text.RegularExpressions;
using Microsoft.AspNetCore.Mvc.Testing;
using Xunit;

namespace Platform.Tests;

public class AccessTests(App app) : IClassFixture<App>
{
    private const string Banco = "/estudios/e7k3m9qd", Bebidas = "/estudios/b9f2j7ys", Telco = "/estudios/t6p1v5zc";

    [Theory]
    [InlineData("/estudios")]
    [InlineData("/administracion")]
    [InlineData("/portal")]
    [InlineData(Banco + "/cex")]
    [InlineData("/trabajos")]
    public async Task PagesRequireLogin(string url)
    {
        using var http = app.CreateClient(new WebApplicationFactoryClientOptions { AllowAutoRedirect = false });
        var r = await http.GetAsync(url, TestContext.Current.CancellationToken);
        Assert.Equal(HttpStatusCode.Redirect, r.StatusCode);
        Assert.Contains("/ingresar", r.Headers.Location!.ToString());
    }

    [Fact]
    public async Task PasswordAloneIsNotEnough()
    {
        var b = new Browser(app.CreateClient());
        await b.Post("/ingresar", "/ingresar", new() { ["correo"] = "a.fuentes@demo.example", ["clave"] = "Demo-2026" });
        Assert.Contains("Ingresar", await b.Html("/estudios"));
        Assert.DoesNotContain("Nuevo estudio", await b.Html("/estudios"));
    }

    [Fact]
    public async Task WrongPasswordLocksOnlyThatAccount()
    {
        var b = new Browser(app.CreateClient());
        for (var i = 0; i < 5; i++)
            Assert.Equal(HttpStatusCode.Unauthorized, (await b.Post("/ingresar", "/ingresar", new() { ["correo"] = "j.vidal@telcodemo.example", ["clave"] = "mala" })).StatusCode);
        Assert.Equal(HttpStatusCode.Unauthorized, (await b.Post("/ingresar", "/ingresar", new() { ["correo"] = "j.vidal@telcodemo.example", ["clave"] = "Demo-2026" })).StatusCode);
        Assert.Contains("Mis estudios", await (await app.Login("m.soto@bancodemo.example")).Html("/portal"));
    }

    [Fact]
    public async Task ReturnUrlNeverLeavesTheSite()
    {
        using var http = app.CreateClient(new WebApplicationFactoryClientOptions { AllowAutoRedirect = false });
        var b = new Browser(http);
        await b.Post("/ingresar", "/ingresar", new() { ["correo"] = "a.fuentes@demo.example", ["clave"] = "Demo-2026" });
        var r = await b.Post("/ingresar/codigo", "/ingresar/codigo", new() { ["codigo"] = "202611", ["volver"] = "https://otro.example/" });
        Assert.Equal("/estudios", r.Headers.Location!.ToString());
    }

    [Theory]
    [InlineData("c.rojas@demo.example", "/administracion", HttpStatusCode.Forbidden)]
    [InlineData("c.rojas@demo.example", Banco + "/olas/2026-10/entregables", HttpStatusCode.Forbidden)]
    [InlineData("c.rojas@demo.example", Bebidas + "/bht", HttpStatusCode.NotFound)]
    [InlineData("l.perez@demo.example", Banco + "/olas/2026-10/carga", HttpStatusCode.Forbidden)]
    [InlineData("l.perez@demo.example", Telco + "/cex", HttpStatusCode.NotFound)]
    [InlineData("m.soto@bancodemo.example", Banco + "/cex", HttpStatusCode.Forbidden)]
    [InlineData("m.soto@bancodemo.example", "/portal/no-existe/dashboard", HttpStatusCode.NotFound)]
    [InlineData("m.soto@bancodemo.example", "/descargas/no-existe", HttpStatusCode.NotFound)]
    [InlineData("a.fuentes@demo.example", "/estudios/no-existe/cex", HttpStatusCode.NotFound)]
    [InlineData("a.fuentes@demo.example", Banco + "/olas/1900-01/carga", HttpStatusCode.NotFound)]
    [InlineData("a.fuentes@demo.example", "/estudios/a3n6g8lu/cex", HttpStatusCode.UnprocessableEntity)]
    public async Task RoleAndScopeAreEnforced(string user, string url, HttpStatusCode expected) => Assert.Equal(expected, await (await app.Login(user)).Status(url));

    [Fact]
    public async Task FormsWithoutTokenAreRejected()
    {
        var b = await app.Login("a.fuentes@demo.example");
        var r = await b.Http.PostAsync("/administracion/reglas/csat", new FormUrlEncodedContent([new("accion", "confirmar")]), TestContext.Current.CancellationToken);
        Assert.Equal(HttpStatusCode.BadRequest, r.StatusCode);
    }

    [Fact]
    public async Task ClientNeverSeesAnotherClientsPublication()
    {
        var banco = await app.Login("m.soto@bancodemo.example");
        var id = Regex.Match(await banco.Html("/portal"), "/portal/([0-9a-f]+)/dashboard").Groups[1].Value;
        var link = await banco.Post("/portal", $"/portal/{id}/descargas/html", []);
        Assert.Equal(HttpStatusCode.OK, link.StatusCode);
        var download = link.RequestMessage!.RequestUri!.PathAndQuery;
        Assert.StartsWith("/descargas/", download);

        await using var other = new App(); // otra instancia: la cuenta de Telco puede estar bloqueada por otra prueba
        await other.InitializeAsync();
        var telco = await other.Login("j.vidal@telcodemo.example");
        var own = await telco.Html("/portal");
        Assert.DoesNotContain("Experiencia Sucursales", own);
        var bank = await other.Login("m.soto@bancodemo.example");
        var bankId = Regex.Match(await bank.Html("/portal"), "/portal/([0-9a-f]+)/dashboard").Groups[1].Value;
        var bankLink = (await bank.Post("/portal", $"/portal/{bankId}/descargas/html", [])).RequestMessage!.RequestUri!.PathAndQuery;
        Assert.Equal(HttpStatusCode.NotFound, await telco.Status($"/portal/{bankId}/dashboard"));
        Assert.Equal(HttpStatusCode.NotFound, await telco.Status($"/portal?publicacion={bankId}"));
        Assert.Equal(HttpStatusCode.NotFound, await telco.Status(bankLink));
        Assert.Equal(HttpStatusCode.OK, await bank.Status(bankLink));
    }

    [Fact]
    public async Task SuppressedResultIsNotInThePage()
    {
        var b = await app.Login("m.soto@bancodemo.example");
        var id = Regex.Match(await b.Html("/portal"), "/portal/([0-9a-f]+)/dashboard").Groups[1].Value;
        var html = await b.Html($"/portal/{id}/dashboard?canal=App");
        Assert.Contains("Muy pocos casos", html);
        Assert.DoesNotContain("class=\"kpi\"", html);
        Assert.DoesNotContain("data-chart", html);
    }
}

public class WorkflowTests(App app) : IClassFixture<App>
{
    private const string Wave = "/estudios/e7k3m9qd/olas/2026-11";

    /// <summary>Recorrido completo: duplicados, mapeo, reglas, entregables, revisión, publicación y retiro.</summary>
    [Fact]
    public async Task FromLoadToPublication()
    {
        var a = await app.Login("a.fuentes@demo.example");
        Assert.Contains("La ola 2026-11 todavía no se puede calcular", await a.Html("/estudios/e7k3m9qd/cex"));
        var early = await a.Post($"{Wave}/entregables", $"{Wave}/entregables/generar", []);
        Assert.Contains("La ola no está lista", WebUtility.HtmlDecode(await early.Content.ReadAsStringAsync(TestContext.Current.CancellationToken)));

        await a.Post($"{Wave}/carga", $"{Wave}/carga/duplicados", []);
        var mapping = await a.Html($"{Wave}/mapeo?estado=Suggested");
        foreach (var name in Regex.Matches(mapping, "<a href=\"[^\"]*variable=([^&\"]+)[^\"]*\"").Select(m => m.Groups[1].Value).Distinct().ToList())
            await a.Post($"{Wave}/mapeo?variable={name}", $"{Wave}/mapeo/{name}", new() { ["decision"] = "aprobar", ["concepto"] = Regex.Match(await a.Html($"{Wave}/mapeo?variable={name}"), "<option value=\"([^\"]*)\" selected=\"selected\">[^<]*·").Groups[1].Value });
        Assert.Contains("0 sugeridas", await a.Html($"{Wave}/mapeo"));
        Assert.DoesNotContain("todavía no se puede calcular", await a.Html("/estudios/e7k3m9qd/cex"));

        await a.Post($"{Wave}/entregables", $"{Wave}/entregables/generar", []);
        var page = await a.Html($"{Wave}/entregables");
        Assert.Contains("4 de 4 indicadores", page);
        string[] kinds = ["excel_tables", "html", "pptx"];
        foreach (var k in kinds) await a.Post($"{Wave}/entregables", $"{Wave}/entregables/revision", new() { ["tipo"] = k, ["estado"] = "Approved" });

        // Con una regla por confirmar no se publica, aunque se envíe el formulario a mano.
        var fields = new Dictionary<string, string> { ["sel"] = "html", ["horas"] = "24" };
        await a.Post($"{Wave}/entregables", $"{Wave}/entregables/publicar", fields);
        var client = await app.Login("m.soto@bancodemo.example");
        Assert.DoesNotContain("Ola 2026-11", await client.Html("/portal"));

        var pending = Regex.Match(await a.Html($"{Wave}/entregables"), "Faltan \\d+ reglas por confirmar");
        Assert.True(pending.Success);
        foreach (var (key, x, y, z) in new[] { ("csat", "", "", ""), ("min_base", "30", "", ""), ("warn_base", "49", "", ""), ("ces", "", "", ""), ("weights", "0,3", "3", "0,000001") })
            await a.Post("/administracion", $"/administracion/reglas/{key}", new() { ["accion"] = "confirmar", ["a"] = x, ["b"] = y, ["c"] = z });
        Assert.DoesNotContain("por confirmar:", await a.Html($"{Wave}/entregables?sel=html"));

        await a.Post($"{Wave}/entregables", $"{Wave}/entregables/publicar", fields);
        var portal = await client.Html("/portal");
        Assert.Contains("Ola 2026-11", portal);
        Assert.DoesNotContain("SPSS", portal);
        Assert.DoesNotContain("Base cliente en Excel", portal[portal.IndexOf("Archivos de la ola", StringComparison.Ordinal)..portal.IndexOf("Otras olas", StringComparison.Ordinal)]);
        var id = Regex.Match(portal, "/portal/([0-9a-f]+)/dashboard").Groups[1].Value;

        // El trimestre se publica aparte: el cliente ve los dos.
        await a.Post($"{Wave}/entregables?periodo=q", $"{Wave}/entregables/generar?periodo=q", []);
        foreach (var k in kinds) await a.Post($"{Wave}/entregables?periodo=q", $"{Wave}/entregables/revision?periodo=q", new() { ["tipo"] = k, ["estado"] = "Approved" });
        await a.Post($"{Wave}/entregables?periodo=q", $"{Wave}/entregables/publicar?periodo=q", fields);
        portal = await client.Html("/portal");
        Assert.Contains("Ola 2026-11", portal);
        Assert.Contains("T4 2026", portal);
        var whole = Regex.Match(portal, "publicacion=([0-9a-f]+)\">").Groups[1].Value;
        Assert.Contains("Encuestas de T4 2026", await client.Html($"/portal/{whole}/dashboard"));

        // Cambiar el plan vence las tablas aprobadas.
        await a.Post("/estudios/e7k3m9qd/tablas/estandar", "/estudios/e7k3m9qd/tablas/estandar", new() { ["quitar"] = "P3", ["ponderado"] = "true", ["s95"] = "true" });
        Assert.Contains("Falta aprobar: Tablas en Excel", await a.Html($"{Wave}/entregables?sel=excel_tables"));

        await a.Post($"{Wave}/entregables", $"{Wave}/entregables/despublicar", new() { ["publicacion"] = id });
        Assert.Equal(HttpStatusCode.NotFound, await client.Status($"/portal/{id}/dashboard"));
        Assert.Contains("Despublicó la ola 2026-11", await a.Html("/administracion"));
    }

    [Fact]
    public async Task TableJobRunsTheEngineAndDeliversTheFile()
    {
        var b = await app.Login("l.perez@demo.example");
        await b.Post("/estudios/r4w8x2hn/tablas/estandar", "/estudios/r4w8x2hn/tablas/estandar/procesar", []);
        Match link = Match.Empty;
        var html = "";
        for (var i = 0; i < 100 && !link.Success; i++)
        {
            await Task.Delay(200, TestContext.Current.CancellationToken);
            html = await b.Html("/trabajos");
            link = Regex.Match(html, "/trabajos/[0-9a-f]+/resultado");
        }
        Assert.True(link.Success, html);
        var file = await b.Http.GetByteArrayAsync(link.Value, TestContext.Current.CancellationToken);
        Assert.Equal("PK"u8.ToArray(), file[..2]);
    }

    [Fact]
    public async Task WaveChangesStopTheCalculationUntilResolved()
    {
        const string page = "/estudios/r4w8x2hn/olas/2026-11/cambios";
        var b = await app.Login("c.rojas@demo.example");
        await b.Post(page, page + "/aplicar", []);
        Assert.Contains("0 de 7 cambios resueltos", await b.Html(page));
        for (var i = 0; i < 7; i++) await b.Post(page, page, new() { ["cambio"] = $"{i}", ["resolucion"] = "New" });
        await b.Post(page, page + "/aplicar", []);
        Assert.Contains("Los cambios están aplicados", await b.Html(page));
        Assert.Contains("Ola 2026-11 ·", await b.Html("/estudios/r4w8x2hn/bht"));
    }

    [Theory]
    [InlineData("banco.sav", "no es un sav", false)]
    [InlineData("banco.exe", "$FL2", false)]
    public async Task InvalidUploadsAreRejected(string name, string content, bool accepted)
    {
        var a = await app.Login("a.fuentes@demo.example");
        var html = await a.Http.GetStringAsync($"{Wave}/carga", TestContext.Current.CancellationToken);
        var form = new MultipartFormDataContent
        {
            { new StringContent(Regex.Match(html, "name=\"__RequestVerificationToken\"[^>]*value=\"([^\"]+)\"").Groups[1].Value), "__RequestVerificationToken" },
            { new ByteArrayContent(System.Text.Encoding.ASCII.GetBytes(content)), "archivos", name },
        };
        var text = await (await a.Http.PostAsync($"{Wave}/carga", form, TestContext.Current.CancellationToken)).Content.ReadAsStringAsync(TestContext.Current.CancellationToken);
        Assert.Equal(accepted, !text.Contains("aviso danger\" role=\"alert\""));
    }
}
