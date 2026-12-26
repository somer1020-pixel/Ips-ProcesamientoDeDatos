namespace Platform.Contracts;

public enum VariableKind { SingleCategorical, MultipleCategorical, Numeric, Text, Date }

/// <summary>Loop es el nombre de la grilla o loop que contiene la variable; null si está al nivel del caso.</summary>
public sealed record VariableInfo(string Name, string Label, VariableKind Kind, IReadOnlyDictionary<string, string> Categories, string? Loop = null);

/// <summary>Los valores son string, string[] (múltiple), double, DateTime o null.</summary>
public sealed record CaseRow(string CaseId, IReadOnlyDictionary<string, object?> Values);

public sealed record LoopRow(string CaseId, string Iteration, IReadOnlyDictionary<string, object?> Values);

/// <summary>
/// Lectura de un estudio de origen. Conserva la jerarquía de grillas y loops además de la vista plana.
/// Las implementaciones trabajan sobre una copia: nunca abren el archivo original.
/// </summary>
public interface ICaseReader : IDisposable
{
    IReadOnlyList<VariableInfo> ReadVariables();
    IEnumerable<CaseRow> ReadCases(CancellationToken cancellation = default);
    IEnumerable<LoopRow> ReadLoop(string loop, CancellationToken cancellation = default);
}

public sealed record ExtractManifest(string Reader, DateTimeOffset CreatedAt, int Cases, IReadOnlyList<VariableInfo> Variables, IReadOnlyList<ExtractFile> Files);

public sealed record ExtractFile(string Name, int Rows, string Sha256);
