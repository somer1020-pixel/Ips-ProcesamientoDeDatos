using System.Diagnostics;
using System.Text.Json;
using Microsoft.Extensions.Options;
using Platform.Contracts;

namespace Platform.Infrastructure;

/// <summary>Procesos largos: lanza «engine run job.json» y lee un evento JSON por línea. Cancelar termina el proceso.</summary>
public sealed class EngineProcess(IOptions<EngineOptions> options)
{
    public async Task<(int ExitCode, EngineEvent? Last)> Run(EngineJob job, Action<EngineEvent> onEvent, CancellationToken ct)
    {
        var folder = Directory.CreateDirectory(Path.Combine(Path.GetFullPath(options.Value.WorkFolder), "jobs"));
        var file = Path.Combine(folder.FullName, $"{job.JobId}.json");
        await File.WriteAllTextAsync(file, JsonSerializer.Serialize(job, EngineJob.Json), ct);
        try
        {
            var start = new ProcessStartInfo(options.Value.Command)
            {
                RedirectStandardOutput = true, RedirectStandardError = true, UseShellExecute = false,
                StandardOutputEncoding = System.Text.Encoding.UTF8, StandardErrorEncoding = System.Text.Encoding.UTF8,
            };
            start.Environment["PYTHONUTF8"] = "1";
            if (options.Value.DataRoot.Length > 0) start.Environment["ENGINE_DATA"] = options.Value.DataRoot;
            foreach (var a in options.Value.Arguments.Split(' ', StringSplitOptions.RemoveEmptyEntries)) start.ArgumentList.Add(a);
            start.ArgumentList.Add("run");
            start.ArgumentList.Add(file);
            Process process;
            try
            {
                process = Process.Start(start) ?? throw new InvalidOperationException("El proceso no se inició.");
            }
            catch (Exception e) when (e is System.ComponentModel.Win32Exception or InvalidOperationException)
            {
                return (EngineExit.TechnicalError, new EngineEvent("error", Message: $"No se pudo iniciar el motor: {e.Message}"));
            }
            using (process)
            {
                var errors = process.StandardError.ReadToEndAsync(CancellationToken.None);
                EngineEvent? last = null;
                try
                {
                    while (await process.StandardOutput.ReadLineAsync(ct) is { } line)
                    {
                        if (Parse(line) is not { } e) continue;
                        last = e;
                        onEvent(e);
                    }
                    await process.WaitForExitAsync(ct);
                }
                catch (OperationCanceledException)
                {
                    process.Kill(entireProcessTree: true);
                    await process.WaitForExitAsync(CancellationToken.None);
                    if (Directory.Exists(job.Output + ".tmp")) Directory.Delete(job.Output + ".tmp", recursive: true);
                    throw;
                }
                var stderr = await errors;
                if (process.ExitCode != 0 && last?.Type != "error")
                    last = new EngineEvent("error", Message: stderr.Trim().Split('\n')[^1]);
                return (process.ExitCode, last);
            }
        }
        finally
        {
            File.Delete(file);
        }
    }

    public static EngineEvent? Parse(string line)
    {
        try { return JsonSerializer.Deserialize<EngineEvent>(line); }
        catch (JsonException) { return null; }
    }
}
