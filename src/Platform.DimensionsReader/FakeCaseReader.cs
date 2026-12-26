using Platform.Contracts;

namespace Platform.DimensionsReader;

/// <summary>Datos sintéticos con los siete tipos que exige la aprobación. No reemplaza la prueba con Dimensions.</summary>
public sealed class FakeCaseReader(int cases = 200, int seed = 20261225) : ICaseReader
{
    private static readonly Dictionary<string, string> YesNo = new() { ["yes"] = "Sí", ["no"] = "No" };
    private static readonly Dictionary<string, string> Channels = new() { ["caja"] = "Caja", ["app"] = "Aplicación", ["web"] = "Sitio web" };
    private static readonly Dictionary<string, string> Scale = Enumerable.Range(1, 7).ToDictionary(i => $"n{i}", i => i.ToString());
    private static readonly string[] Items = ["espera", "trato", "claridad"];
    private static readonly string[] Words = ["Buena atención", "Mucha espera", "Ningún problema, volveré", "¿Por qué tan lento?"];

    public IReadOnlyList<VariableInfo> ReadVariables() =>
    [
        new("Recontacto", "¿Acepta ser recontactado?", VariableKind.SingleCategorical, YesNo),
        new("Canales", "Canales utilizados", VariableKind.MultipleCategorical, Channels),
        new("Edad", "Edad en años", VariableKind.Numeric, new Dictionary<string, string>()),
        new("Comentario", "Comentario", VariableKind.Text, new Dictionary<string, string>()),
        new("Fecha", "Fecha de la entrevista", VariableKind.Date, new Dictionary<string, string>()),
        new("Nota", "Satisfacción con cada aspecto", VariableKind.SingleCategorical, Scale, "Aspectos"),
        new("Minutos", "Duración de cada visita", VariableKind.Numeric, new Dictionary<string, string>(), "Visitas"),
    ];

    public IEnumerable<CaseRow> ReadCases(CancellationToken cancellation = default)
    {
        var random = new Random(seed);
        for (var i = 1; i <= cases; i++)
        {
            cancellation.ThrowIfCancellationRequested();
            yield return new CaseRow($"F-{i:00000}", new Dictionary<string, object?>
            {
                ["Recontacto"] = random.NextDouble() < 0.6 ? "yes" : "no",
                ["Canales"] = Channels.Keys.Where(_ => random.NextDouble() < 0.5).ToArray(),
                ["Edad"] = random.NextDouble() < 0.05 ? null : (double)random.Next(18, 80),
                ["Comentario"] = Words[random.Next(Words.Length)],
                ["Fecha"] = new DateTime(2026, 11, random.Next(1, 29)),
            });
        }
    }

    public IEnumerable<LoopRow> ReadLoop(string loop, CancellationToken cancellation = default)
    {
        var random = new Random(seed + 1);
        for (var i = 1; i <= cases; i++)
        {
            cancellation.ThrowIfCancellationRequested();
            var iterations = loop switch
            {
                "Aspectos" => Items,
                "Visitas" => [.. Enumerable.Range(1, random.Next(0, 4)).Select(v => v.ToString())],
                _ => throw new ArgumentException($"No existe el loop «{loop}».", nameof(loop)),
            };
            foreach (var iteration in iterations)
                yield return new LoopRow($"F-{i:00000}", iteration, loop == "Aspectos"
                    ? new Dictionary<string, object?> { ["Nota"] = $"n{random.Next(1, 8)}" }
                    : new Dictionary<string, object?> { ["Minutos"] = (double)random.Next(2, 60) });
        }
    }

    public void Dispose() { }
}
