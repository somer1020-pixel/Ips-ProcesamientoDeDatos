using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.Json.Serialization;
using Parquet;
using Parquet.Schema;
using Platform.Contracts;

namespace Platform.DimensionsReader;

/// <summary>Escribe Parquet, frecuencias y manifiesto en una carpeta temporal y la renombra al terminar.</summary>
public static class Extraction
{
    public const string FrequenciesFile = "frecuencias.csv";
    private static readonly JsonSerializerOptions Json = new()
    {
        WriteIndented = true, Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping, Converters = { new JsonStringEnumConverter() },
    };

    public static async Task<ExtractManifest> Run(ICaseReader reader, string output, CancellationToken ct = default)
    {
        output = Path.GetFullPath(output);
        if (Directory.Exists(output)) throw new IOException($"La carpeta de salida ya existe: {output}");
        var temporary = output + ".tmp";
        if (Directory.Exists(temporary)) Directory.Delete(temporary, recursive: true);
        Directory.CreateDirectory(temporary);
        try
        {
            var variables = reader.ReadVariables();
            var frequencies = new Frequencies();
            var files = new List<ExtractFile>();
            var flat = variables.Where(v => v.Loop is null).ToList();
            var cases = reader.ReadCases(ct).ToList();
            frequencies.Cases = cases.Count;
            frequencies.Add(flat, cases.Select(c => c.Values));
            files.Add(await Write(temporary, "responses.parquet", flat, [("CaseId", cases.Select(c => c.CaseId).ToList())], cases.Select(c => c.Values).ToList(), ct));
            foreach (var loop in variables.Where(v => v.Loop is not null).GroupBy(v => v.Loop!))
            {
                var rows = reader.ReadLoop(loop.Key, ct).ToList();
                frequencies.Add([.. loop], rows.Select(r => r.Values));
                Directory.CreateDirectory(Path.Combine(temporary, "loops"));
                files.Add(await Write(temporary, $"loops/{SafeName(loop.Key)}.parquet", [.. loop],
                    [("CaseId", rows.Select(r => r.CaseId).ToList()), ("Iteration", rows.Select(r => r.Iteration).ToList())], rows.Select(r => r.Values).ToList(), ct));
            }
            await File.WriteAllTextAsync(Path.Combine(temporary, FrequenciesFile), frequencies.ToCsv(), new UTF8Encoding(true), ct);
            var manifest = new ExtractManifest(reader.GetType().Name, DateTimeOffset.UtcNow, cases.Count, variables, files);
            await File.WriteAllTextAsync(Path.Combine(temporary, "manifest.json"), JsonSerializer.Serialize(manifest, Json), ct);
            Directory.Move(temporary, output);
            return manifest;
        }
        catch
        {
            Directory.Delete(temporary, recursive: true);
            throw;
        }
    }

    private static string SafeName(string name) => string.Concat(name.Select(c => char.IsLetterOrDigit(c) || c is '_' or '-' ? c : '_'));

    private static async Task<ExtractFile> Write(string folder, string name, List<VariableInfo> variables, (string Name, List<string> Values)[] keys,
        List<IReadOnlyDictionary<string, object?>> rows, CancellationToken ct)
    {
        var keyFields = keys.Select(k => new DataField(k.Name, typeof(string))).ToArray();
        var fields = variables.Select(v => new DataField(v.Name, v.Kind == VariableKind.Numeric ? typeof(double?) : typeof(string))).ToArray();
        var path = Path.Combine(folder, name);
        await using (var stream = File.Create(path))
        await using (var writer = await ParquetWriter.CreateAsync(new ParquetSchema([.. keyFields, .. fields]), stream, cancellationToken: ct))
        {
            using var group = writer.CreateRowGroup();
            for (var i = 0; i < keys.Length; i++) await group.WriteAsync(keyFields[i], keys[i].Values);
            for (var i = 0; i < fields.Length; i++)
            {
                var values = rows.Select(r => r.GetValueOrDefault(variables[i].Name));
                if (variables[i].Kind == VariableKind.Numeric)
                    await group.WriteAsync<double>(fields[i], values.Select(v => (double?)v).ToArray().AsMemory(), cancellationToken: ct);
                else
                    await group.WriteAsync(fields[i], values.Select(Text).ToList()!);
            }
            group.CompleteValidate();
        }
        await using var written = File.OpenRead(path);
        return new ExtractFile(name, rows.Count, Convert.ToHexStringLower(await SHA256.HashDataAsync(written, ct)));
    }

    internal static string? Text(object? value) => value switch
    {
        null => null,
        string[] many => string.Join(';', many),
        DateTime d => d.ToString("yyyy-MM-ddTHH:mm:ss", CultureInfo.InvariantCulture),
        double n => n.ToString("R", CultureInfo.InvariantCulture),
        _ => value.ToString(),
    };
}
