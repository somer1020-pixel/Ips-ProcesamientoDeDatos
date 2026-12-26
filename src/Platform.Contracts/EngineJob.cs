using System.Text.Json;
using System.Text.Json.Serialization;

namespace Platform.Contracts;

/// <summary>Contrato con «engine run job.json». El esquema lo genera «engine schema» y una prueba lo compara con este tipo.</summary>
public sealed record EngineJob(string JobId, string Type, EngineDataset Dataset, int MappingVersion, string WeightVersion, int RuleSetVersion, JsonElement Request, string Output)
{
    public static readonly JsonSerializerOptions Json = new() { PropertyNamingPolicy = JsonNamingPolicy.CamelCase };
}

public sealed record EngineDataset(string StudyKey, IReadOnlyList<string> Waves, int DataVersion);

public sealed record EngineEvent(
    [property: JsonPropertyName("type")] string Type,
    [property: JsonPropertyName("done")] int Done = 0,
    [property: JsonPropertyName("total")] int Total = 0,
    [property: JsonPropertyName("message")] string? Message = null,
    [property: JsonPropertyName("path")] string? Path = null,
    [property: JsonPropertyName("sha256")] string? Sha256 = null);

public static class EngineExit
{
    public const int Ok = 0, TechnicalError = 1, DataError = 2, MaxAttempts = 3;
}
