using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Security.Cryptography;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Options;

namespace Platform.Infrastructure;

/// <summary>
/// Inicia el motor junto con la aplicación, en un puerto libre de este equipo y con una clave nueva cada vez. Lo reinicia si se detiene.
/// El motor termina solo cuando se cierra su entrada estándar: así no queda huérfano si la aplicación cae.
/// </summary>
public sealed class EngineHost(IOptions<EngineOptions> options, ILogger<EngineHost> logger) : BackgroundService
{
    private readonly Queue<string> _recent = new();

    /// <summary>Lo último que informó el arranque, para mostrarlo en el equipo de quien prueba.</summary>
    public IReadOnlyList<string> Recent { get { lock (_recent) return [.. _recent]; } }

    private void Note(string text)
    {
        lock (_recent)
        {
            _recent.Enqueue($"{DateTime.Now:HH:mm:ss} {text}");
            while (_recent.Count > 15) _recent.Dequeue();
        }
    }

    public static void Prepare(EngineOptions o)
    {
        if (!o.Managed) return;
        if (o.Command == "uv") o.Command = FindUv();
        using var probe = new TcpListener(IPAddress.Loopback, 0);
        probe.Start();
        o.Url = $"http://127.0.0.1:{((IPEndPoint)probe.LocalEndpoint).Port}";
        o.Key = Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(32));
    }

    /// <summary>El instalador de uv lo deja en la carpeta de la persona; un Visual Studio ya abierto no ve el PATH nuevo.</summary>
    private static string FindUv()
    {
        var file = OperatingSystem.IsWindows() ? "uv.exe" : "uv";
        var home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        IEnumerable<string> folders = [.. (Environment.GetEnvironmentVariable("PATH") ?? "").Split(Path.PathSeparator, StringSplitOptions.RemoveEmptyEntries), Path.Combine(home, ".local", "bin"), Path.Combine(home, ".cargo", "bin"),
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Microsoft", "WinGet", "Links")];
        return folders.Select(f => Path.Combine(f, file)).FirstOrDefault(File.Exists) ?? "uv";
    }

    protected override async Task ExecuteAsync(CancellationToken stopping)
    {
        var o = options.Value;
        if (!o.Managed) return;
        await Task.Yield();
        for (var wait = 1; !stopping.IsCancellationRequested; wait = Math.Min(wait * 2, 60))
        {
            var started = Stopwatch.StartNew();
            try
            {
                await RunOnce(o, stopping);
            }
            catch (OperationCanceledException) { return; }
            catch (Exception e) when (e is System.ComponentModel.Win32Exception or InvalidOperationException)
            {
                Note($"No se pudo iniciar «{o.Command}»: {e.Message}. Instale uv y vuelva a abrir Visual Studio.");
                logger.LogError("No se pudo iniciar el motor con «{Comando}»: {Motivo}. Instale uv (https://docs.astral.sh/uv/) y cierre y abra de nuevo Visual Studio, o revise Engine:Command.", o.Command, e.Message);
            }
            if (started.Elapsed > TimeSpan.FromMinutes(1)) wait = 1;
            try { await Task.Delay(TimeSpan.FromSeconds(wait), stopping); } catch (OperationCanceledException) { return; }
        }
    }

    private async Task RunOnce(EngineOptions o, CancellationToken stopping)
    {
        var start = new ProcessStartInfo(o.Command) { RedirectStandardInput = true, RedirectStandardError = true, UseShellExecute = false, CreateNoWindow = true, StandardErrorEncoding = System.Text.Encoding.UTF8 };
        foreach (var a in o.Arguments.Split(' ', StringSplitOptions.RemoveEmptyEntries).Concat(["serve", "--port", new Uri(o.Url).Port.ToString(), "--with-parent"])) start.ArgumentList.Add(a);
        start.Environment["ENGINE_KEY"] = o.Key;
        start.Environment["PYTHONUTF8"] = "1";
        // Las redes de empresa suelen revisar HTTPS con un certificado propio, que solo está en el almacén del sistema.
        start.Environment.TryAdd("UV_SYSTEM_CERTS", "1");
        // Las carpetas sincronizadas, como OneDrive, no admiten los enlaces que uv usa por defecto.
        start.Environment.TryAdd("UV_LINK_MODE", "copy");
        if (o.DataRoot.Length > 0) start.Environment["ENGINE_DATA"] = o.DataRoot;
        using var process = Process.Start(start) ?? throw new InvalidOperationException("El proceso no se inició.");
        Note($"Iniciando el motor con «{o.Command}»");
        logger.LogInformation("Motor iniciado en {Url}", o.Url);
        process.ErrorDataReceived += (_, e) => { if (!string.IsNullOrWhiteSpace(e.Data)) { Note(e.Data); logger.LogWarning("Motor: {Texto}", e.Data); } };
        process.BeginErrorReadLine();
        try
        {
            await process.WaitForExitAsync(stopping);
            Note($"El motor terminó con el código {process.ExitCode}. Se reinicia.");
            logger.LogError("El motor terminó con el código {Codigo}. Se reinicia.", process.ExitCode);
        }
        finally
        {
            if (!process.HasExited) process.Kill(entireProcessTree: true);
        }
    }
}
