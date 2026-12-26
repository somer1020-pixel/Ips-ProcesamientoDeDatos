using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Text.RegularExpressions;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Xunit;

namespace Platform.Tests;

public static class Engine
{
    public const string Key = "clave-solo-para-pruebas";
    public static readonly string Root = FindRoot();
    public static readonly string Python = Path.Combine(Root, "engine", ".venv", OperatingSystem.IsWindows() ? "Scripts/python.exe" : "bin/python");

    private static string FindRoot()
    {
        var d = new DirectoryInfo(AppContext.BaseDirectory);
        while (d is not null && !File.Exists(Path.Combine(d.FullName, "ProcesamientoDeDatos.slnx"))) d = d.Parent;
        return d?.FullName ?? throw new InvalidOperationException("No se encontró la raíz del repositorio.");
    }

    public static Process Start(params string[] args)
    {
        if (!File.Exists(Python)) throw new InvalidOperationException("Falta el entorno del motor. Ejecute antes: uv sync --project engine");
        var info = new ProcessStartInfo(Python) { RedirectStandardOutput = true, UseShellExecute = false };
        info.Environment["ENGINE_KEY"] = Key;
        foreach (var a in new[] { "-m", "engine.cli" }.Concat(args)) info.ArgumentList.Add(a);
        return Process.Start(info)!;
    }

    public static (int Code, string Output) Run(params string[] args)
    {
        using var p = Start(args);
        var output = p.StandardOutput.ReadToEnd();
        p.WaitForExit();
        return (p.ExitCode, output);
    }
}

/// <summary>Aplicación completa contra el motor real, en un puerto libre.</summary>
public sealed class App : WebApplicationFactory<Program>, IAsyncLifetime
{
    private readonly int _port = FreePort();
    private readonly string _work = Directory.CreateTempSubdirectory("pdd").FullName;
    private Process? _engine;
    public string EngineUrl => $"http://127.0.0.1:{_port}";

    protected override void ConfigureWebHost(IWebHostBuilder builder)
    {
        builder.UseEnvironment("Development");
        foreach (var (key, value) in new Dictionary<string, string>
        {
            ["Engine:Managed"] = "false", ["Engine:Url"] = EngineUrl, ["Engine:Key"] = Engine.Key, ["Engine:Command"] = Engine.Python, ["Engine:Arguments"] = "-m engine.cli", ["Engine:WorkFolder"] = _work,
        }) builder.UseSetting(key, value);
    }

    public async ValueTask InitializeAsync()
    {
        _engine = Engine.Start("serve", "--port", $"{_port}");
        using var http = new HttpClient(new SocketsHttpHandler { UseProxy = false });
        for (var i = 0; i < 150; i++)
        {
            try { if ((await http.GetAsync(EngineUrl + "/health")).StatusCode == HttpStatusCode.Unauthorized) return; }
            catch (HttpRequestException) { }
            await Task.Delay(200);
        }
        throw new TimeoutException("El motor no respondió.");
    }

    public override async ValueTask DisposeAsync()
    {
        await base.DisposeAsync();
        _engine?.Kill(entireProcessTree: true);
        Directory.Delete(_work, recursive: true);
    }

    public async Task<Browser> Login(string email)
    {
        var b = new Browser(CreateClient(new WebApplicationFactoryClientOptions { HandleCookies = true }));
        await b.Post("/ingresar", "/ingresar", new() { ["correo"] = email, ["clave"] = "Demo-2026" });
        await b.Post("/ingresar/codigo", "/ingresar/codigo", new() { ["codigo"] = "202611" });
        return b;
    }

    private static int FreePort()
    {
        using var l = new TcpListener(IPAddress.Loopback, 0);
        l.Start();
        return ((IPEndPoint)l.LocalEndpoint).Port;
    }
}

/// <summary>Cliente con el token de formulario incluido, como lo haría la página.</summary>
public sealed partial class Browser(HttpClient http)
{
    public HttpClient Http => http;
    [GeneratedRegex("name=\"__RequestVerificationToken\"[^>]*value=\"([^\"]+)\"")] private static partial Regex Token();

    public async Task<string> Html(string url)
    {
        var r = await http.GetAsync(url);
        Assert.True(r.IsSuccessStatusCode, $"{url}: {(int)r.StatusCode}");
        return WebUtility.HtmlDecode(await r.Content.ReadAsStringAsync());
    }

    public async Task<HttpStatusCode> Status(string url) => (await http.GetAsync(url)).StatusCode;

    public async Task<string> TokenOf(string page) => Token().Match(await (await http.GetAsync(page)).Content.ReadAsStringAsync()).Groups[1].Value;

    public Task<HttpResponseMessage> Post(string page, string url, Dictionary<string, string> fields) => PostMany(page, url, fields);

    public async Task<HttpResponseMessage> PostMany(string page, string url, IEnumerable<KeyValuePair<string, string>> fields) =>
        await http.PostAsync(url, new FormUrlEncodedContent([.. fields, new("__RequestVerificationToken", await TokenOf(page))]));
}
