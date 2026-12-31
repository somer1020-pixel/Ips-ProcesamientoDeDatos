namespace Platform.Domain;

public static class Roles
{
    public const string Admin = "Administrador";
    public const string Processing = "Procesamiento";
    public const string Analyst = "Analista";
    public const string Client = "Cliente";
    public const string Internal = Admin + "," + Processing + "," + Analyst;
    public const string CanProcess = Admin + "," + Processing;
    public const string CanDeliver = Admin + "," + Analyst;
}

public enum StudyModule { CEX, BHT }

public enum MappingStatus { Suggested, Approved, Rejected, Unmapped }

public enum Resolution { Equivalent, Recode, New, Discontinued }

public enum CodingStatus { Pending, Suggested, Coded, Reviewed }

public enum ReviewStatus { Missing, Draft, InReview, Approved }

public enum RuleStatus { Unconfirmed, Confirmed }

public sealed record Client(string Id, string Name);

public sealed record UserAccount(string Id, string Name, string Initials, string Email, string Role, string? ClientId, IReadOnlyList<string> StudyKeys, string Scope, string SecondFactor)
{
    public bool Active { get; init; } = true;
    /// <summary>Cambia con la contraseña, el rol o el alcance: cierra las sesiones abiertas.</summary>
    public string Stamp { get; init; } = "";
    public DateTimeOffset? LastLogin { get; set; }
}

/// <summary>Id público no secuencial. DatasetKey es el identificador que conoce el motor.</summary>
public sealed record Study(string Id, string Name, string ClientId, string ClientName, StudyModule Module, string Source, string? DatasetKey)
{
    public IReadOnlyList<WaveInfo> Waves { get; set; } = [];
    public string? LastWave => Waves.Count > 0 ? Waves[^1].Wave : null;
}

public sealed record WaveInfo(string Wave, int Cases, double Effective);

public sealed record MappingItem(string Name, string Label, string? Concept, int Confidence, MappingStatus Status, string? Scale)
{
    public string Direction { get; init; } = "Valor alto = más favorable";
    public string Filter { get; init; } = "";
    public string Base { get; init; } = "Casos que pasan el filtro";
    // Solo en estudios reales.
    public const string Reversed = "Valor bajo = más favorable";
    public string Alias { get; init; } = "";
    public string Top { get; init; } = "";
    public string Bottom { get; init; } = "";
    /// <summary>Códigos que cuentan como «no sabe o no responde», separados por coma.</summary>
    public string Special { get; init; } = "";
    public string Battery { get; init; } = "";
    /// <summary>Parece un dato personal. Es solo un aviso para la regla de autorización: no protege la variable.</summary>
    public bool Personal { get; init; }
    public bool Empty { get; init; }
    public IReadOnlyList<ValueOption> Options { get; init; } = [];
}

public sealed record ValueOption(string Code, string Label);

public sealed record RuleSetting(string Key, string Name, string Value, string Modules, bool Editable, RuleStatus Status, string? ConfirmedBy = null, DateTimeOffset? ConfirmedAt = null)
{
    /// <summary>Un entregable que depende de esta regla no se publica mientras no esté confirmada.</summary>
    public bool BlocksPublishing { get; init; }
}

public sealed record AuditEvent(DateTimeOffset At, string User, string Action);

public sealed record Code(int Number, string Label, int? Parent);

public sealed record GroupCoding(IReadOnlyList<int> Codes, CodingStatus Status);

/// <summary>En producción el contenido se lee del disco solo al pedirlo.</summary>
public sealed record Artifact(string Kind, byte[]? Bytes, string MediaType, string FileName, string Sha256, DateTimeOffset CreatedAt, string RunKey)
{
    public string Id { get; init; } = "";
    public string? Path { get; init; }
    public long Size { get; init; } = Bytes?.Length ?? 0;
    public byte[] Content => Bytes ?? File.ReadAllBytes(Path!);
}

public sealed record Publication(string Id, string StudyId, string Wave, DateTimeOffset At, string By, IReadOnlyDictionary<string, Artifact?> Files, bool Verbatims, TimeSpan LinkLifetime)
{
    /// <summary>Reglas y pesos congelados: el portal muestra lo que se aprobó, aunque después cambie la configuración.</summary>
    public required object Snapshot { get; init; }
    public IReadOnlyList<string> Quotes { get; init; } = [];
}
