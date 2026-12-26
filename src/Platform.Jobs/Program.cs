// Ejecuta un trabajo del motor fuera de la web y muestra sus eventos.
// En la fase 1 este proyecto pasa a ser el servicio Windows que hospeda Hangfire con SQL Server.
using System.Text.Json;
using Microsoft.Extensions.Options;
using Platform.Contracts;
using Platform.Infrastructure;

if (args.Length < 1)
{
    Console.Error.WriteLine("Uso: Platform.Jobs <trabajo.json> [ejecutable del motor]");
    return EngineExit.DataError;
}

EngineJob job;
try
{
    job = JsonSerializer.Deserialize<EngineJob>(File.ReadAllText(args[0]), EngineJob.Json) ?? throw new JsonException("El archivo está vacío.");
}
catch (Exception e) when (e is IOException or JsonException)
{
    Console.Error.WriteLine($"No se pudo leer el trabajo: {e.Message}");
    return EngineExit.DataError;
}

using var cancel = new CancellationTokenSource();
Console.CancelKeyPress += (_, e) => { e.Cancel = true; cancel.Cancel(); };
var engine = new EngineProcess(Options.Create(new EngineOptions { Command = args.Length > 1 ? args[1] : "engine" }));
try
{
    var (code, last) = await engine.Run(job, e => Console.WriteLine(JsonSerializer.Serialize(e)), cancel.Token);
    if (code != EngineExit.Ok) Console.Error.WriteLine(last?.Message);
    return code;
}
catch (OperationCanceledException)
{
    Console.Error.WriteLine("Cancelado.");
    return EngineExit.TechnicalError;
}
