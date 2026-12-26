using System.Collections.Concurrent;
using System.Security.Cryptography;
using Platform.Domain;

namespace Platform.Infrastructure;

public sealed record UploadInfo(string FileName, long Size, string Sha256, DateTimeOffset At, string User, string Note);

public sealed record TablePlan(List<string> Questions, List<string> Banners)
{
    public string Zone { get; init; } = "";
    public string Percent { get; init; } = "column";
    public bool Weighted { get; init; } = true;
    public bool Show95 { get; init; } = true;
    public bool Show90 { get; init; } = true;
    public bool Correct { get; init; }
    public string Reference { get; init; } = "";
}

public sealed class StudyState
{
    public object Sync { get; } = new();
    public int DataVersion { get; set; } = 1;
    public bool HasDuplicates { get; set; }
    public bool DuplicatesResolved { get; set; }
    public UploadInfo? Upload { get; set; }
    public HashSet<string> Hashes { get; } = [];
    public int MappingVersion { get; set; } = 1;
    public List<MappingItem> Mapping { get; set; } = [];
    public Dictionary<string, string> Concepts { get; set; } = [];
    public List<string> ChangeKeys { get; set; } = [];
    public Dictionary<string, (Resolution Value, string User)> Resolutions { get; } = [];
    public bool ChangesApplied { get; set; }
    public Dictionary<string, WeightChoice> Weights { get; } = [];
    public int WeightVersion { get; set; } = 1;
    public TablePlan Plan { get; set; } = new([], []);
    public int PlanVersion { get; set; } = 1;
    public int CodebookVersion { get; set; } = 1;
    public int CodingVersion { get; set; } = 1;
    public List<Code> Codes { get; set; } = [];
    public Dictionary<string, Dictionary<string, GroupCoding>> Coding { get; } = [];
    public Dictionary<(string Wave, string Kind), Artifact> Artifacts { get; } = [];
    public Dictionary<(string Wave, string Kind), ReviewStatus> Reviews { get; } = [];

    public int PendingMappings => Mapping.Count(m => m.Status == MappingStatus.Suggested);
    public int PendingChanges => ChangesApplied ? 0 : ChangeKeys.Count(k => !Resolutions.ContainsKey(k));
    public string WeightName => $"rim_v{WeightVersion}";
}

/// <summary>
/// Estado de la demostración, en memoria: se reinicia con la aplicación.
/// En la fase 1 lo reemplaza EF Core sobre SQL Server, con filtro global por ClientId.
/// </summary>
public sealed class PlatformStore(EngineClient engine)
{
    private readonly ConcurrentDictionary<string, Study> _studies = new();
    private readonly ConcurrentDictionary<string, StudyState> _states = new();
    private readonly ConcurrentQueue<AuditEvent> _audit = new();
    private readonly ConcurrentDictionary<string, Publication> _publications = new();
    private readonly ConcurrentDictionary<string, (string PublicationId, string Kind, string UserId, DateTimeOffset Expires)> _links = new();
    private readonly SemaphoreSlim _gate = new(1, 1);
    private readonly Lock _ruleLock = new();
    private List<RuleSetting> _rules = InitialRules();
    private volatile bool _ready;

    public string EngineVersion { get; private set; } = "";
    public int RuleSetVersion { get; private set; } = 1;
    public EngineRules Rules { get; private set; } = new();
    public IReadOnlyList<RuleSetting> RuleSettings => _rules;
    public IReadOnlyList<AuditEvent> Audit => [.. _audit.Reverse()];

    public static readonly IReadOnlyList<Client> Clients =
        [new("c_banco", "Banco Demo"), new("c_retail", "Retail Demo"), new("c_telco", "Telco Demo"), new("c_bebidas", "Bebidas Demo"), new("c_autos", "Autos Demo")];

    private static readonly Study[] Seeds =
    [
        new("e7k3m9qd", "Experiencia Sucursales", "c_banco", "Banco Demo", StudyModule.CEX, "SPSS", "banco"),
        new("r4w8x2hn", "Tracking de marca", "c_retail", "Retail Demo", StudyModule.BHT, "MDD/DDF", "retail"),
        new("t6p1v5zc", "Satisfacción Hogar", "c_telco", "Telco Demo", StudyModule.CEX, "SPSS", "telco"),
        new("b9f2j7ys", "Salud de marca Bebidas", "c_bebidas", "Bebidas Demo", StudyModule.BHT, "MDD/DDF", "bebidas"),
        new("a3n6g8lu", "Postventa Autos", "c_autos", "Autos Demo", StudyModule.CEX, "SPSS", "autos"),
    ];

    public static readonly IReadOnlyList<UserAccount> Users =
    [
        new("u1", "A. Fuentes", "AF", "a.fuentes@demo.example", Roles.Admin, null, [], "Todos los clientes", "Activo"),
        new("u2", "C. Rojas", "CR", "c.rojas@demo.example", Roles.Processing, null, ["e7k3m9qd", "r4w8x2hn", "t6p1v5zc"], "Banco, Retail y Telco Demo", "Activo"),
        new("u3", "L. Pérez", "LP", "l.perez@demo.example", Roles.Analyst, null, ["e7k3m9qd", "r4w8x2hn"], "Banco Demo y Retail Demo", "Activo"),
        new("u4", "M. Soto", "MS", "m.soto@bancodemo.example", Roles.Client, "c_banco", [], "Banco Demo, solo publicado", "Activo"),
        new("u5", "J. Vidal", "JV", "j.vidal@telcodemo.example", Roles.Client, "c_telco", [], "Telco Demo, solo publicado", "Activo"),
    ];

    private static List<RuleSetting> InitialRules() =>
    [
        new("csat", "CSAT", "Top 2 Box", "CEX", false, RuleStatus.Unconfirmed) { BlocksPublishing = true },
        new("nps_other", "NPS en escalas distintas de 0 a 10", "Sin definir", "CEX, BHT", true, RuleStatus.Unconfirmed),
        new("net_other", "Satisfacción neta en 1 a 5, 1 a 10 y 0 a 10", "Sin definir", "CEX", true, RuleStatus.Unconfirmed),
        new("loyalty", "Índice de lealtad", "Fórmula pendiente", "CEX", true, RuleStatus.Unconfirmed),
        new("churn", "Riesgo de fuga", "Reglas pendientes", "CEX", true, RuleStatus.Unconfirmed),
        new("equity", "Brand equity", "Fórmula pendiente", "BHT", true, RuleStatus.Unconfirmed),
        new("moving", "Promedio móvil", "Casos agrupados", "CEX, BHT", false, RuleStatus.Unconfirmed),
        new("min_base", "Base que se oculta", "Menos de 30", "CEX, BHT", false, RuleStatus.Unconfirmed) { BlocksPublishing = true },
        new("warn_base", "Base con advertencia", "30 a 49", "CEX, BHT", false, RuleStatus.Unconfirmed) { BlocksPublishing = true },
        new("ces", "CES, notas favorables", "6 y 7 en escala 1 a 7", "CEX", false, RuleStatus.Unconfirmed) { BlocksPublishing = true },
        new("image", "Perfil de imagen, valor esperado", "Fila × columna / total", "BHT", false, RuleStatus.Unconfirmed),
        new("weights", "Límites de peso y convergencia", "0,30 a 3,00 y 0,000001", "CEX, BHT", false, RuleStatus.Unconfirmed) { BlocksPublishing = true },
    ];

    /// <summary>Carga los estudios desde el motor la primera vez. Si el motor no responde, se reintenta en la siguiente visita.</summary>
    public async Task EnsureReady(CancellationToken ct = default)
    {
        if (_ready) return;
        await _gate.WaitAsync(ct);
        try
        {
            if (_ready) return;
            EngineVersion = (await engine.Health(ct)).Version;
            foreach (var seed in Seeds)
            {
                var overview = await engine.Overview(seed.DatasetKey!, ct);
                var variables = await engine.Variables(seed.DatasetKey!, ct);
                var changes = await engine.Changes(seed.DatasetKey!, ct);
                var last = overview.Waves[^1].Wave;
                var validation = await engine.Validation(seed.DatasetKey!, last, false, ct);
                var questions = await engine.Questions(seed.DatasetKey!, ct);
                var open = seed.DatasetKey == "banco" || seed.DatasetKey == "autos";
                var state = new StudyState
                {
                    HasDuplicates = validation.Duplicates.Count > 0,
                    Concepts = variables.Concepts,
                    ChangeKeys = [.. changes.Changes.Select(c => c.Key)],
                    ChangesApplied = changes.Changes.Count == 0,
                    Mapping = [.. variables.Variables.Select(v => new MappingItem(v.Name, v.Label, v.Concept, v.Confidence,
                        v.Concept is null ? MappingStatus.Unmapped : v.ApprovedInTemplate || !open ? MappingStatus.Approved : MappingStatus.Suggested,
                        v.Low is null ? null : $"{v.Low} a {v.High}"))],
                    Plan = new TablePlan([.. questions.Questions.Take(3).Select(q => q.Id)], [.. questions.Banners.Take(3).Select(b => b.Id)]),
                };
                _states[seed.Id] = state;
                _studies[seed.Id] = seed with { Waves = [.. overview.Waves.Select(w => new WaveInfo(w.Wave, w.Cases, w.Effective))] };
            }
            foreach (var (study, by) in new[] { ("e7k3m9qd", "L. Pérez"), ("t6p1v5zc", "A. Fuentes") })
            {
                var waves = _studies[study].Waves;
                foreach (var wave in waves.SkipLast(1).TakeLast(4))
                    AddPublication(_studies[study], wave.Wave, by, DateTimeOffset.Now.AddDays(-3), ["excel_tables", "excel_client", "html", "pptx"], true, TimeSpan.FromHours(24), []);
            }
            Log("Sistema", "Cargó los estudios sintéticos de demostración");
            _ready = true;
        }
        finally
        {
            _gate.Release();
        }
    }

    public IReadOnlyList<Study> StudiesFor(UserAccount user) => [.. _studies.Values
        .Where(s => user.Role == Roles.Admin || user.StudyKeys.Contains(s.Id))
        .OrderBy(s => Array.FindIndex(Seeds, x => x.Id == s.Id) is var i && i < 0 ? int.MaxValue : i)];

    /// <summary>null si no existe o no es de esta persona: ambos casos se responden igual.</summary>
    public Study? FindStudy(UserAccount user, string id) =>
        _studies.TryGetValue(id, out var s) && (user.Role == Roles.Admin || user.StudyKeys.Contains(id)) ? s : null;

    public StudyState State(Study study) => _states[study.Id];

    public Study AddStudy(UserAccount user, string name, Client client, StudyModule module, string source)
    {
        var study = new Study(NewId(), name, client.Id, client.Name, module, source, null);
        _states[study.Id] = new StudyState { ChangesApplied = true };
        _studies[study.Id] = study;
        Log(user.Name, $"Creó el estudio {name}, {client.Name}");
        return study;
    }

    /// <summary>Qué falta para calcular la última ola. Las anteriores ya están cerradas.</summary>
    public IReadOnlyList<string> Blockers(Study study)
    {
        var s = State(study);
        var list = new List<string>();
        if (s.HasDuplicates && !s.DuplicatesResolved) list.Add("resolver los ID duplicados");
        if (s.PendingMappings > 0) list.Add($"revisar {s.PendingMappings} asociaciones sugeridas");
        if (!s.ChangesApplied) list.Add(s.PendingChanges > 0 ? $"resolver {s.PendingChanges} cambios de cuestionario" : "aplicar los cambios de cuestionario");
        return list;
    }

    public IReadOnlyList<string> CalculableWaves(Study study)
    {
        var all = study.Waves.Select(w => w.Wave).ToList();
        return Blockers(study).Count > 0 ? all[..^1] : all;
    }

    public EngineQuery Query(Study study, string wave) => new()
    {
        Study = study.DatasetKey!, Waves = [.. CalculableWaves(study)], Wave = wave, Rules = Rules, Weights = new(State(study).Weights),
    };

    public EngineQuery PlanQuery(Study study, string wave)
    {
        var plan = State(study).Plan;
        return Query(study, wave) with
        {
            Questions = plan.Questions, Banners = plan.Banners, Percent = plan.Percent, Weighted = plan.Weighted, Show95 = plan.Show95, Show90 = plan.Show90,
            Correct = plan.Correct, Reference = plan.Reference.Length > 0 ? plan.Reference : null, Filters = plan.Zone.Length > 0 ? new() { ["zone"] = plan.Zone } : [],
        };
    }

    public string CurrentRunKey(Study study, string wave, string kind)
    {
        var s = State(study);
        var request = kind == "excel_tables" ? $"{kind}:{wave}:plan{s.PlanVersion}" : $"{kind}:{wave}";
        return RunKey.Compute(s.DataVersion, s.MappingVersion, s.WeightName, RuleSetVersion, s.CodingVersion, EngineVersion, request);
    }

    /// <summary>El entregable vigente. Si cambió una versión, el anterior deja de usarse.</summary>
    public (Artifact? File, ReviewStatus Status) Deliverable(Study study, string wave, string kind)
    {
        var s = State(study);
        lock (s.Sync)
        {
            if (!s.Artifacts.TryGetValue((wave, kind), out var a) || a.RunKey != CurrentRunKey(study, wave, kind)) return (null, ReviewStatus.Missing);
            return (a, s.Reviews.GetValueOrDefault((wave, kind), ReviewStatus.Draft));
        }
    }

    public void SaveArtifact(Study study, string wave, string kind, byte[] content, string mediaType, string fileName, string runKey)
    {
        var s = State(study);
        lock (s.Sync)
        {
            s.Artifacts[(wave, kind)] = new Artifact(kind, content, mediaType, fileName, Convert.ToHexStringLower(SHA256.HashData(content)), DateTimeOffset.Now, runKey);
            s.Reviews[(wave, kind)] = ReviewStatus.Draft;
        }
    }

    public Publication AddPublication(Study study, string wave, string by, DateTimeOffset at, IEnumerable<string> kinds, bool verbatims, TimeSpan life, IReadOnlyList<string> quotes)
    {
        var s = State(study);
        Dictionary<string, Artifact?> files;
        lock (s.Sync) files = kinds.ToDictionary(k => k, k => s.Artifacts.GetValueOrDefault((wave, k)));
        foreach (var old in _publications.Values.Where(p => p.StudyId == study.Id && p.Wave == wave)) _publications.TryRemove(old.Id, out _);
        var publication = new Publication(NewId(), study.Id, wave, at, by, files, verbatims, life)
        {
            Snapshot = PlanQuery(study, wave) with { Waves = [.. study.Waves.Select(w => w.Wave).Where(w => string.CompareOrdinal(w, wave) <= 0)] }, Quotes = quotes,
        };
        return _publications[publication.Id] = publication;
    }

    public void ReplaceFile(Publication p, string kind, Artifact file) =>
        _publications.AddOrUpdate(p.Id, p, (_, current) => current with { Files = new Dictionary<string, Artifact?>(current.Files) { [kind] = file } });

    public IReadOnlyList<Publication> PublicationsOf(string studyId) => [.. _publications.Values.Where(p => p.StudyId == studyId).OrderByDescending(p => p.Wave, StringComparer.Ordinal)];

    public bool Unpublish(string id) => _publications.TryRemove(id, out _);

    public IReadOnlyList<(Study Study, Publication Publication)> PublishedFor(UserAccount user) => [.. _publications.Values
        .Where(p => _studies[p.StudyId].ClientId == user.ClientId).OrderByDescending(p => p.Wave, StringComparer.Ordinal).Select(p => (_studies[p.StudyId], p))];

    public (Study Study, Publication Publication)? FindPublication(UserAccount user, string id) =>
        _publications.TryGetValue(id, out var p) && _studies[p.StudyId] is { } s && s.ClientId == user.ClientId ? (s, p) : null;

    /// <summary>Se guarda el hash del token, no el token.</summary>
    public string CreateLink(Publication p, string kind, UserAccount user)
    {
        var token = Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(32));
        foreach (var (key, link) in _links) if (link.Expires < DateTimeOffset.Now) _links.TryRemove(key, out _);
        _links[Hash(token)] = (p.Id, kind, user.Id, DateTimeOffset.Now + p.LinkLifetime);
        return token;
    }

    public (string PublicationId, string Kind)? ResolveLink(string token, UserAccount user) =>
        _links.TryGetValue(Hash(token), out var l) && l.UserId == user.Id && l.Expires > DateTimeOffset.Now ? (l.PublicationId, l.Kind) : null;

    public void UpdateRule(string key, RuleStatus status, string? value, EngineRules? rules, UserAccount user)
    {
        lock (_ruleLock)
        {
            var confirmed = status == RuleStatus.Confirmed;
            _rules = [.. _rules.Select(r => r.Key != key ? r : r with
            {
                Status = status, Value = value ?? r.Value, ConfirmedBy = confirmed ? user.Name : null, ConfirmedAt = confirmed ? DateTimeOffset.Now : null,
            })];
            if (rules is not null && rules != Rules)
            {
                Rules = rules;
                RuleSetVersion++;
            }
        }
    }

    public void Log(string user, string action) => _audit.Enqueue(new AuditEvent(DateTimeOffset.Now, user, action));

    public static string NewId() => Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(8));

    private static string Hash(string token) => Convert.ToHexStringLower(SHA256.HashData(System.Text.Encoding.UTF8.GetBytes(token)));
}
