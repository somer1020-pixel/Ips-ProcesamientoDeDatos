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
}

public sealed record RuleSetting(string Key, string Name, string Value, string Modules, bool Editable, RuleStatus Status, string? ConfirmedBy = null, DateTimeOffset? ConfirmedAt = null)
{
    /// <summary>Un entregable que depende de esta regla no se publica mientras no esté confirmada.</summary>
    public bool BlocksPublishing { get; init; }
}

public sealed record AuditEvent(DateTimeOffset At, string User, string Action);

public sealed record Code(int Number, string Label, int? Parent);

public sealed record GroupCoding(IReadOnlyList<int> Codes, CodingStatus Status);

public sealed record Artifact(string Kind, byte[] Content, string MediaType, string FileName, string Sha256, DateTimeOffset CreatedAt, string RunKey);

public sealed record Publication(string Id, string StudyId, string Wave, DateTimeOffset At, string By, IReadOnlyDictionary<string, Artifact?> Files, bool Verbatims, TimeSpan LinkLifetime)
{
    /// <summary>Reglas y pesos congelados: el portal muestra lo que se aprobó, aunque después cambie la configuración.</summary>
    public required object Snapshot { get; init; }
    public IReadOnlyList<string> Quotes { get; init; } = [];
}
