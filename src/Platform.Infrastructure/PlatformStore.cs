using System.Collections.Concurrent;
using System.Security.Cryptography;
using System.Text.Json.Serialization;
using Platform.Domain;
using Platform.Infrastructure.Data;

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

/// <summary>Una tabla de un proceso. Con Filter, solo cuenta a quienes respondieron esa pregunta con una nota entre Low y High.</summary>
public sealed record ProcessTable(string Question)
{
    public string Title { get; init; } = "";
    /// <summary>Nombre del filtro en el índice, por ejemplo «Notas de 6 a 7».</summary>
    public string Name { get; init; } = "";
    public string? Filter { get; init; }
    public int Low { get; init; }
    public int High { get; init; }
}

/// <summary>Un corte por columna. Base agrega una columna con todos los que tienen dato en él.</summary>
public sealed record ProcessBanner(string Id, bool Base);

/// <summary>Un bloque de la ficha comercial: qué preguntas por qué banners. Los que comparten File van en el mismo Excel.</summary>
public sealed record ProcessPlan(string Id, string Name, string File, List<ProcessTable> Tables, List<ProcessBanner> Banners);

/// <summary>Una ola cargada: su archivo vigente y lo que informó la validación.</summary>
public sealed record WaveFile(string Wave, string FileId, UploadInfo Upload)
{
    public bool KeepFirst { get; init; }
    public int Blocking { get; init; }
    public int Duplicates { get; init; }

    /// <summary>Igual que READER en el motor. Una ola leída con uno anterior se puede volver a leer sin subir el archivo.</summary>
    public const int CurrentReader = 4;
    public int Reader { get; init; }
    /// <summary>Si el archivo acumula varias olas, qué casos son de esta. Sin valor, usa el archivo completo.</summary>
    public WaveSelection? Select { get; init; }
    [JsonIgnore] public bool Outdated => Reader < CurrentReader;
}

/// <summary>Registros que una persona sacó del cálculo, con su justificación. El archivo no cambia y la decisión no se borra: restaurarlos queda anotado.</summary>
public sealed record Removal(string Id, string FileId, string Wave, List<int> Rows, string Reason, string User, DateTimeOffset At)
{
    public string? RestoredBy { get; init; }
    public DateTimeOffset? RestoredAt { get; init; }
    [JsonIgnore] public bool Active => RestoredAt is null;
}

/// <summary>Quién no autoriza compartir sus datos y qué se oculta en esos registros. Lo decide el analista de procesamiento.</summary>
public sealed record ConsentRule(string Variable, List<string> Values, List<string> Hide, string User, DateTimeOffset At);

public sealed record ResolutionChoice(Resolution Value, string User);

/// <summary>Decisiones del equipo sobre un estudio. Se guarda completo en SQL Server.</summary>
public sealed class StudyState
{
    [JsonIgnore] public object Sync { get; } = new();
    [JsonIgnore] public SemaphoreSlim Gate { get; init; } = new(1, 1);
    [JsonIgnore] public byte[] Stamp { get; set; } = [];
    public List<WaveFile> Files { get; set; } = [];
    public List<DefinitionChange> AppliedChanges { get; set; } = [];
    public List<Removal> Removals { get; set; } = [];
    public ConsentRule? Consent { get; set; }
    /// <summary>La regla para el motor. Con el archivo directo hacen falta también los nombres que cambiaron entre olas.</summary>
    public ConsentQuery? ConsentFor(bool file) => Consent is not { } c ? null : new(c.Variable, c.Values, c.Hide,
        !file ? [] : AppliedChanges.Where(x => x is { Kind: "renamed", Resolution: "Equivalent", Names.Count: 2 }).DistinctBy(x => x.Names[0]).ToDictionary(x => x.Names[0], x => x.Names[1]));
    /// <summary>Archivos leídos que todavía no aportan ninguna ola: falta elegir cuál se procesa.</summary>
    public List<WaveFile> Waiting { get; set; } = [];
    /// <summary>Un archivo del estudio, procesado o en espera.</summary>
    public WaveFile? Source(string file) => Waiting.Concat(Files).FirstOrDefault(f => f.FileId == file);
    public List<int> Removed(string file) => [.. Removals.Where(r => r.Active && r.FileId == file).SelectMany(r => r.Rows).Distinct().Order()];
    /// <summary>Lo que falta en el mapeo para calcular, según el motor.</summary>
    public List<string> Problems { get; set; } = [];
    public bool HasWeight { get; set; }
    public bool HasText { get; set; } = true;
    public bool Real { get; set; }
    /// <summary>Mientras nadie edite el plan de tablas, se propone de nuevo con cada cambio del mapeo.</summary>
    public bool PlanEdited { get; set; }
    public int DataVersion { get; set; } = 1;
    public bool HasDuplicates { get; set; }
    public bool DuplicatesResolved { get; set; }
    public UploadInfo? Upload { get; set; }
    public HashSet<string> Hashes { get; set; } = [];
    public int MappingVersion { get; set; } = 1;
    public List<MappingItem> Mapping { get; set; } = [];
    public Dictionary<string, string> Concepts { get; set; } = [];
    public List<string> ChangeKeys { get; set; } = [];
    public Dictionary<string, ResolutionChoice> Resolutions { get; set; } = [];
    public bool ChangesApplied { get; set; }
    public Dictionary<string, WeightChoice> Weights { get; set; } = [];
    /// <summary>Cambia con el peso de las olas. Ponderar un periodo no vence lo ya aprobado de sus olas.</summary>
    public int WeightVersion { get; set; } = 1;
    /// <summary>Última versión del peso de cada periodo, aunque ya no esté en uso.</summary>
    public Dictionary<string, int> PeriodWeightVersions { get; set; } = [];
    public TablePlan Plan { get; set; } = new([], []);
    public int PlanVersion { get; set; } = 1;
    public List<ProcessPlan> Processes { get; set; } = [];
    /// <summary>Pregunta codificada → etiqueta del código → tema.</summary>
    public Dictionary<string, Dictionary<string, string>> Themes { get; set; } = [];
    public string ProcessTitle { get; set; } = "";
    public string ProcessCode { get; set; } = "";
    /// <summary>Lo que la ficha pide y no se encontró en el estudio.</summary>
    public List<string> ProcessNotes { get; set; } = [];
    public int CodebookVersion { get; set; } = 1;
    public int CodingVersion { get; set; } = 1;
    public List<Code> Codes { get; set; } = [];
    public Dictionary<string, Dictionary<string, GroupCoding>> Coding { get; set; } = [];
    [JsonIgnore] public Dictionary<(string Wave, string Kind), Artifact> Artifacts { get; } = [];
    /// <summary>Clave: ola|tipo.</summary>
    public Dictionary<string, ReviewStatus> Reviews { get; set; } = [];
    public static string ReviewKey(string wave, string kind) => $"{wave}|{kind}";

    public int PendingMappings => Mapping.Count(m => m.Status == MappingStatus.Suggested);
    public int PendingChanges => ChangesApplied ? 0 : ChangeKeys.Count(k => !Resolutions.ContainsKey(k));
    public string WeightName => !Real ? $"rim_v{WeightVersion}" : Weights.Keys.Any(k => Period.KindOf(k) == "wave") ? $"peso_v{WeightVersion - 1}" : HasWeight ? "peso del archivo" : "sin ponderar";
    /// <summary>El peso que usa una ola o un periodo. Un periodo sin peso propio conserva el de cada ola.</summary>
    public string WeightLabel(string code) => Period.KindOf(code) == "wave" ? WeightName : Weights.ContainsKey(code) ? $"peso_{Period.Slug(code)}_v{PeriodWeightVersions.GetValueOrDefault(code, 1)}" : "peso de su ola";

    /// <summary>Los pesos que intervienen en un cálculo: los de las olas y, en un periodo, los de su mismo tipo, por la comparación y la tendencia.</summary>
    public string WeightKey(string code) => Period.KindOf(code) is var kind and not "wave"
        ? string.Join(";", Weights.Keys.Where(k => Period.KindOf(k) == kind).Order(StringComparer.Ordinal).Select(WeightLabel).Prepend(WeightName)) : WeightName;

    public void SetWeight(string code, WeightChoice choice)
    {
        if (choice.Method == "waves") Weights.Remove(code);
        else Weights[code] = choice;
        if (Period.KindOf(code) == "wave") WeightVersion++;
        else if (choice.Method != "waves") PeriodWeightVersions[code] = PeriodWeightVersions.GetValueOrDefault(code) + 1;
    }

    public WaveFile? File(string wave) => Files.FirstOrDefault(f => f.Wave == wave);
}

/// <summary>
/// Único lugar que resuelve qué puede ver cada persona. En la demostración todo vive en memoria y se reinicia con la aplicación.
/// Con casos reales, cada cambio se escribe en SQL Server antes de responder; la memoria es una copia de lectura de una sola instancia.
/// </summary>
public sealed class PlatformStore(EngineClient engine, SqlStorage? sql = null)
{
    public bool Real => sql is not null;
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
    public IReadOnlyList<AuditEvent> Audit(int take = 100_000) => sql?.ReadAudit(take) ?? [.. _audit.Reverse().Take(take)];
    public IReadOnlyList<Client> Clients { get; private set; } = sql is null ? DemoClients : [];
    /// <summary>Con casos reales la mantiene al día <see cref="AccountDirectory"/>.</summary>
    public IReadOnlyList<UserAccount> Users { get; set; } = sql is null ? DemoUsers : [];

    private static readonly IReadOnlyList<Client> DemoClients =
        [new("c_banco", "Banco Demo"), new("c_retail", "Retail Demo"), new("c_telco", "Telco Demo"), new("c_bebidas", "Bebidas Demo"), new("c_autos", "Autos Demo")];

    private static readonly Study[] Seeds =
    [
        new("e7k3m9qd", "Experiencia Sucursales", "c_banco", "Banco Demo", StudyModule.CEX, "SPSS", "banco"),
        new("r4w8x2hn", "Tracking de marca", "c_retail", "Retail Demo", StudyModule.BHT, "MDD/DDF", "retail"),
        new("t6p1v5zc", "Satisfacción Hogar", "c_telco", "Telco Demo", StudyModule.CEX, "SPSS", "telco"),
        new("b9f2j7ys", "Salud de marca Bebidas", "c_bebidas", "Bebidas Demo", StudyModule.BHT, "MDD/DDF", "bebidas"),
        new("a3n6g8lu", "Postventa Autos", "c_autos", "Autos Demo", StudyModule.CEX, "SPSS", "autos"),
    ];

    private static readonly IReadOnlyList<UserAccount> DemoUsers =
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
        new("moving", "Trimestres, periodos móviles y YTD", "Una sola base con todas las encuestas", "CEX, BHT", false, RuleStatus.Unconfirmed),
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
            if (sql is not null)
            {
                LoadAll(sql.Load());
                _ready = true;
                return;
            }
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

    private void LoadAll(SqlStorage.Loaded data)
    {
        Clients = data.Clients;
        foreach (var (study, state) in data.Studies) (_studies[study.Id], _states[study.Id]) = (study, state);
        foreach (var p in data.Publications) _publications[p.Id] = p;
        var stored = data.Rules.ToDictionary(r => r.Key);
        _rules = [.. RealRules().Select(r => stored.TryGetValue(r.Key, out var x) ? r with { Value = x.Value, Status = Enum.Parse<RuleStatus>(x.Status), ConfirmedBy = x.ConfirmedBy, ConfirmedAt = x.ConfirmedAt } : r)];
        if (data.RuleSet is { } set) (RuleSetVersion, Rules) = set;
        else sql!.SaveRules(_rules, RuleSetVersion, Rules);
    }

    /// <summary>Con casos reales, los cortes de otras escalas se escriben en cada mapeo y la regla se confirma aquí.</summary>
    private static List<RuleSetting> RealRules() => [.. InitialRules().Select(r => r.Key switch
    {
        "nps_other" => r with { Value = "Cortes escritos en el mapeo de cada estudio", Editable = false },
        "net_other" => r with { Name = "Satisfacción, neta y CES en otras escalas", Value = "Cortes escritos en el mapeo de cada estudio", Editable = false },
        _ => r,
    })];

    public Client AddClient(UserAccount user, string name)
    {
        var client = new Client(NewId(), name);
        sql!.AddClient(client);
        Clients = [.. Clients.Append(client).OrderBy(c => c.Name, StringComparer.CurrentCultureIgnoreCase)];
        Log(user.Name, $"Creó el cliente {name}");
        return client;
    }

    /// <summary>Escribe el estudio. Si otra instancia guardó antes, vuelve a leerlo y avisa.</summary>
    public void Save(Study study, StudyState state)
    {
        if (sql is null) return;
        try { lock (state.Sync) sql.SaveStudy(study, state); }
        catch { Reload(study.Id); throw; }
        (_studies[study.Id], _states[study.Id]) = (study, state);
    }

    /// <summary>Descarta lo que quedó a medias en memoria.</summary>
    public void Reload(string id)
    {
        var (study, state) = sql!.LoadStudy(id);
        (_studies[id], _states[id]) = (study, state);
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
        var state = new StudyState { ChangesApplied = true, Real = Real, HasText = !Real };
        sql?.AddStudy(study, state);
        _states[study.Id] = state;
        _studies[study.Id] = study;
        Log(user.Name, $"Creó el estudio {name}, {client.Name}");
        return study;
    }

    /// <summary>Qué falta para calcular la última ola. Las anteriores ya están cerradas.</summary>
    public IReadOnlyList<string> Blockers(Study study)
    {
        var s = State(study);
        var list = new List<string>();
        if (!s.Real && s.HasDuplicates && !s.DuplicatesResolved) list.Add("resolver los ID duplicados");
        if (s.Real && s.PendingMappings == 0)
        {
            if (study.LastWave is { } last && s.File(last) is { Blocking: > 0 } f) list.Add(f.Blocking == 1 ? "resolver un error de la validación" : $"resolver {f.Blocking} errores de la validación");
            list.AddRange(s.Problems);
        }
        if (s.PendingMappings > 0) list.Add($"revisar {s.PendingMappings} asociaciones sugeridas");
        if (!s.ChangesApplied) list.Add(s.PendingChanges > 0 ? $"resolver {s.PendingChanges} cambios de cuestionario" : "aplicar los cambios de cuestionario");
        return list;
    }

    public IReadOnlyList<string> CalculableWaves(Study study)
    {
        var all = study.Waves.Select(w => w.Wave).ToList();
        if (all.Count == 0) return all;
        var s = State(study);
        if (s.Real) return s.Problems.Count > 0 ? [] : [.. all.Where(w => s.File(w)?.Blocking == 0 && (w != all[^1] || Blockers(study).Count == 0))];
        return Blockers(study).Count > 0 ? all[..^1] : all;
    }

    /// <summary>Las olas del periodo que se pueden calcular, las que faltan y con qué se compara.</summary>
    public PeriodInfo PeriodOf(Study study, string code, bool previous = true)
    {
        var (s, ready) = (State(study), CalculableWaves(study));
        var months = Period.MonthsOf(code);
        return new(code, [.. ready.Where(months.Contains)], [.. months.Where(m => !ready.Contains(m))], s.Weights.ContainsKey(code), s.WeightLabel(code),
            previous && Period.KindOf(code) != "wave" ? PeriodOf(study, Period.Previous(code), false) : null);
    }

    /// <summary>Un trimestre se puede calcular aunque falten meses; los demás periodos necesitan la ola en que terminan.</summary>
    public bool Ready(Study study, string code) => CalculableWaves(study).Contains(EndWave(study, code));

    private string EndWave(Study study, string code) =>
        Period.KindOf(code) == "q" ? CalculableWaves(study).LastOrDefault(w => Period.Contains(code, w)) ?? Period.End(code) : Period.End(code);

    /// <summary>`code`: una ola o un periodo.</summary>
    public EngineQuery Query(Study study, string code) => new()
    {
        Study = study.DatasetKey!, Waves = [.. CalculableWaves(study)], Wave = EndWave(study, code), Period = Period.KindOf(code), Rules = Rules, Weights = new(State(study).Weights),
    };

    /// <summary>Una ola se puede ponderar antes de que el estudio quede listo para calcular.</summary>
    public EngineQuery WeightQuery(Study study, string code) => Period.KindOf(code) == "wave" ? Query(study, code) with { Waves = [code] } : Query(study, code);

    public EngineQuery PlanQuery(Study study, string code)
    {
        var plan = State(study).Plan;
        return Query(study, code) with
        {
            Questions = plan.Questions, Banners = plan.Banners, Percent = plan.Percent, Weighted = plan.Weighted, Show95 = plan.Show95, Show90 = plan.Show90,
            Correct = plan.Correct, Reference = plan.Reference.Length > 0 && Period.KindOf(code) == "wave" ? plan.Reference : null, Filters = plan.Zone.Length > 0 ? new() { ["zone"] = plan.Zone } : [],
        };
    }

    public string CurrentRunKey(Study study, string wave, string kind)
    {
        var s = State(study);
        var request = kind == "excel_tables" ? $"{kind}:{wave}:plan{s.PlanVersion}" : $"{kind}:{wave}";
        if (Period.KindOf(wave) != "wave") request += ":" + string.Join(",", PeriodOf(study, wave).Waves);
        if (s.Real) request = $"{study.DatasetKey}:{request}";
        return RunKey.Compute(s.DataVersion, s.MappingVersion, s.WeightKey(wave), RuleSetVersion, s.CodingVersion, EngineVersion, request);
    }

    /// <summary>El entregable vigente. Si cambió una versión, el anterior deja de usarse.</summary>
    public (Artifact? File, ReviewStatus Status) Deliverable(Study study, string wave, string kind)
    {
        var s = State(study);
        lock (s.Sync)
        {
            if (!s.Artifacts.TryGetValue((wave, kind), out var a) || a.RunKey != CurrentRunKey(study, wave, kind)) return (null, ReviewStatus.Missing);
            return (a, s.Reviews.GetValueOrDefault(StudyState.ReviewKey(wave, kind), ReviewStatus.Draft));
        }
    }

    public void SaveArtifact(Study study, string wave, string kind, byte[] content, string mediaType, string fileName, string runKey)
    {
        var s = State(study);
        var artifact = new Artifact(kind, content, mediaType, fileName, Convert.ToHexStringLower(SHA256.HashData(content)), DateTimeOffset.Now, runKey);
        if (sql is not null) artifact = sql.SaveArtifact(study, wave, artifact);
        lock (s.Sync)
        {
            s.Artifacts[(wave, kind)] = artifact;
            s.Reviews[StudyState.ReviewKey(wave, kind)] = ReviewStatus.Draft;
        }
    }

    public Publication AddPublication(Study study, string wave, string by, DateTimeOffset at, IEnumerable<string> kinds, bool verbatims, TimeSpan life, IReadOnlyList<string> quotes)
    {
        var s = State(study);
        Dictionary<string, Artifact?> files;
        lock (s.Sync) files = kinds.ToDictionary(k => k, k => s.Artifacts.GetValueOrDefault((wave, k)));
        var query = PlanQuery(study, wave);
        var replaced = _publications.Values.Where(p => p.StudyId == study.Id && p.Wave == wave).ToList();
        var publication = new Publication(NewId(), study.Id, wave, at, by, files, verbatims, life)
        {
            Snapshot = query with { Waves = [.. query.Waves.Where(w => string.CompareOrdinal(w, query.Wave) <= 0)] }, Quotes = quotes,
        };
        sql?.AddPublication(study, publication);
        foreach (var old in replaced) _publications.TryRemove(old.Id, out _);
        return _publications[publication.Id] = publication;
    }

    public void ReplaceFile(Publication p, string kind, Artifact file) =>
        _publications.AddOrUpdate(p.Id, p, (_, current) => current with { Files = new Dictionary<string, Artifact?>(current.Files) { [kind] = file } });

    /// <summary>Por mes en que termina; en el mismo mes, primero la ola.</summary>
    private static string Newest(Publication p) => ((EngineQuery)p.Snapshot).Wave + (Period.KindOf(p.Wave) == "wave" ? "1" : "0") + p.Wave;

    public IReadOnlyList<Publication> PublicationsOf(string studyId) => [.. _publications.Values.Where(p => p.StudyId == studyId).OrderByDescending(Newest, StringComparer.Ordinal)];

    public void Unpublish(string id)
    {
        sql?.Withdraw(id);
        _publications.TryRemove(id, out _);
    }

    public IReadOnlyList<(Study Study, Publication Publication)> PublishedFor(UserAccount user) => [.. _publications.Values
        .Where(p => _studies[p.StudyId].ClientId == user.ClientId).OrderByDescending(Newest, StringComparer.Ordinal).Select(p => (_studies[p.StudyId], p))];

    public (Study Study, Publication Publication)? FindPublication(UserAccount user, string id) =>
        _publications.TryGetValue(id, out var p) && _studies[p.StudyId] is { } s && s.ClientId == user.ClientId ? (s, p) : null;

    /// <summary>Se guarda el hash del token, no el token.</summary>
    public string CreateLink(Publication p, string kind, UserAccount user)
    {
        var token = Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(32));
        foreach (var (key, link) in _links) if (link.Expires < DateTimeOffset.Now) _links.TryRemove(key, out _);
        var expires = DateTimeOffset.Now + p.LinkLifetime;
        if (sql is not null) sql.AddLink(Hash(token), user.ClientId!, p.Id, kind, user.Id, expires);
        else _links[Hash(token)] = (p.Id, kind, user.Id, expires);
        return token;
    }

    public (string PublicationId, string Kind)? ResolveLink(string token, UserAccount user) =>
        sql is not null ? sql.FindLink(Hash(token)) is { } row && row.UserId == user.Id && row.ExpiresAt > DateTimeOffset.Now ? (row.PublicationId, row.Kind) : null :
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
            sql?.SaveRules(_rules, RuleSetVersion, Rules);
        }
    }

    public void Log(string user, string action)
    {
        var e = new AuditEvent(DateTimeOffset.Now, user, action);
        if (sql is not null) sql.AddAudit(e);
        else _audit.Enqueue(e);
    }

    public static string NewId() => Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(8));

    private static string Hash(string token) => Convert.ToHexStringLower(SHA256.HashData(System.Text.Encoding.UTF8.GetBytes(token)));
}

public sealed record PeriodInfo(string Code, IReadOnlyList<string> Waves, IReadOnlyList<string> Missing, bool OwnWeight, string WeightName, PeriodInfo? Previous)
{
    public string Kind => Period.KindOf(Code);
    public string Name => Period.Name(Code);
}
