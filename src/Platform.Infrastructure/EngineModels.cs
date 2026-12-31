using System.Text.Json.Serialization;

namespace Platform.Infrastructure;

// Respuestas del motor. La serialización usa snake_case.
public record EngineHealth(string Status, string Version);
public record Overview(string Study, string Module, List<OverviewWave> Waves);
public record OverviewWave(string Wave, int Cases, double Effective);

public record Check(string Name, string Result, string Severity, List<string>? Items = null);
public record ReadItem(string Name, int Value);
public record ValidationReport(List<Check> Checks, List<ReadItem> Reading, List<string> Duplicates, int Blocking, int Warnings, int Ok);

public record VariableItem(string Name, string Label, string? Concept, int Confidence, bool ApprovedInTemplate, int? Low, int? High);
public record VariableList(Dictionary<string, string> Concepts, List<VariableItem> Variables);

public record WaveChange(string Key, string Kind, string Title, string Before, string Now, string Suggestion, string Note, List<string> Names);
public record BrandPresence(string Name, List<double?> Values);
public record WaveChanges(List<WaveChange> Changes, List<BrandPresence> Presence, List<string> Waves);
public record ScalePoint(string Wave, int Scale, double Value);
public record ScaleSeries(string Name, List<ScalePoint> Points, List<string> Breaks);

public record WeightDiagnostics(double Efficiency, double EffectiveBase, int Cases, double Minimum, double Maximum, int Iterations, bool Converged);
public record WeightRow(string Label, double Unweighted, double Target, double Weighted);
public record WeightBin(double Start, int Cases);
public record WeightReport(string Method, WeightDiagnostics Diagnostics, List<WeightRow> Rows, int Cases, List<WeightBin> Histogram);

public record Question(string Id, string Label, string Kind);
public record Banner(string Id, string Label, List<string> Options);
public record QuestionCatalog(List<Question> Questions, List<Banner> Banners)
{
    /// <summary>Categorías que se ofrecen como filtro.</summary>
    public List<string> Filter(string column) => Banners.FirstOrDefault(b => b.Id == column) is { Options.Count: <= 12 } b ? b.Options : [];
}

// Estudios reales.
public record ImportedVariable(string Name, string Label, string Alias, string? Concept, int Confidence, int? Low, int? High, string Kind, List<List<string>> Options, List<string> Suspects,
    bool Personal, bool Empty, string Battery);
public record ImportedFile(int Cases, Dictionary<string, string> Concepts, List<ImportedVariable> Variables, int Reader = 0);
public record VersionWave(string Wave, int Cases, double Effective, List<string> Duplicates, int Blocking);
public record StudyVersion(string Key, List<string> Problems, bool HasWeight, bool HasText, List<VersionWave> Waves);
/// <summary>Los casos del archivo que forman una ola: unos valores de la variable, o las fechas entre inicio y término, las dos incluidas.</summary>
public record WaveSelection(string Variable, bool Date, List<string> Values, DateOnly? First = null, DateOnly? Last = null);
public record DefinitionWave(string Wave, string File, bool KeepFirst, WaveSelection? Select, List<int> Drop);
public record DateRange(DateOnly First, DateOnly Last, string? Wave);
public record SplitQuery(string? Variable, bool Date, List<int> Drop)
{
    public DateOnly? First { get; init; }
    public DateOnly? Last { get; init; }
    public bool Single { get; init; }
    public List<DateRange> Ranges { get; init; } = [];
}
public record RecordQuery(WaveSelection? Select, List<int> Drop, string? Id)
{
    public ConsentQuery? Consent { get; init; }
    public List<int>? Only { get; init; }
    public List<string> Ids { get; init; } = [];
    public string? Variable { get; init; }
    public string? Value { get; init; }
    public List<string> Columns { get; init; } = [];
    public int Offset { get; init; }
    public int Limit { get; init; } = 50;
    public bool Every { get; init; }
    public bool Codes { get; init; }
    public int Most { get; init; } = 60;
}
public record DescribeQuery(WaveSelection? Select, List<int> Drop, ConsentQuery? Consent = null);
public record VariableSummary(string Name, string Label, string Kind, int Options, bool Personal, int Answered, int Distinct, double? Low, double? High, double? Mean);
public record DataSummary(int Cases, List<VariableSummary> Variables);
public record RecordRow(int Row, string Id, List<string> Cells);
public record RecordValue(string Value, string Label, int Cases);
public record RecordPage(int InWave, int Total, List<RecordRow> Rows, List<RecordValue> Values, bool MoreValues, List<string> Unknown, List<int> Every);
public record SplitVariable(string Name, string Label, bool Suggested);
public record SplitGroup(string Value, string Label, int Cases, string? First, string? Last, string? Wave, bool Guessed);
public record SplitPreview(int Cases, List<SplitVariable> ByValue, List<SplitVariable> ByDate, string? Variable, bool Date, List<SplitGroup> Groups, int Without, int Outside = 0, string? Low = null, string? High = null);
public record DefinitionVariable(string Name, string Alias, string? Concept, int? Low, int? High, bool Reverse, int[]? Top, int[]? Bottom, double[] Missing);
public record DefinitionChange(string Wave, string Kind, List<string> Names, string Resolution);
public record StudyDefinition(List<DefinitionWave> Waves, List<DefinitionVariable> Variables, List<DefinitionChange> Changes, ConsentQuery? Consent = null);
/// <summary>Values: códigos que significan «no autoriza»; vacío es «sin respuesta». Hide: lo que se oculta solo en esos registros.</summary>
public record ConsentQuery(string Variable, List<string> Values, List<string> Hide, Dictionary<string, string> Renamed);
public record WeightOptionRow(string Label, double Unweighted);
public record WeightVariable(string Name, string Method, List<WeightOptionRow> Rows);
public record WeightOptions(bool HasWeight, bool Synthetic, List<WeightVariable> Variables);
public record ScaleCut(int Low, int High, string Top, string Bottom, int Boxes);
public record StudyAbout(bool Synthetic, Dictionary<string, ScaleCut> Cuts, string AttributeNote, bool HasText, bool Weighted, Dictionary<string, List<string>> Filters);

public record TableMark(string Letter, int Level);
public record TableCell(bool Suppressed, double? Value, List<TableMark>? Marks, string? Trend);
public record TableRow(string Label, string Kind, bool Net, List<TableCell> Cells);
public record TableColumn(string Group, string Label, string Letter, int N, double Weighted, double Effective, bool Suppressed, bool LowBase);
public record BannerTable(string Id, string Title, List<TableRow> Rows, List<TableColumn> Columns);
public record TablesResult(List<BannerTable> Tables, string? Reference);

public record Delta(double Difference, int Level);
public record Card(int N, bool Suppressed, bool LowBase, double Top, double Bottom, double Net, double Mean, Delta? Delta);
public record TrendPoint(string Wave, double? Top, double? Nps);
public record AttributeScore(string Name, int N, bool Suppressed, bool LowBase, double Top);
public record JourneyRow(string Name, int N, bool Suppressed, bool LowBase, double? Top, double? Gap, double? Nps);
public record CexDashboard(int Cases, double Effective, List<string> Waves, string? Reference, Dictionary<string, Card> Cards, List<TrendPoint> Trend,
    List<AttributeScore> Attributes, List<JourneyRow> ByChannel, List<JourneyRow> ByZone, StudyAbout About);

public record DriverItem(string Name, double? Performance, double Shapley, double Johnson, double Correlation, double Beta, double Vif);
public record Segment(string Name, double Size, int N, bool Suppressed, List<double?>? Scores, double? Nps);
public record Silhouette(int Groups, double Value);
public record DriverReport(List<DriverItem> Items, int Used, int Total, int Excluded, double R2, List<Segment> Segments, int Seed,
    List<Silhouette> Silhouettes, List<double> Eigenvalues, List<double> Explained, List<string> SegmentColumns, List<string> Skipped);

public record BrandTrend(string Brand, List<double?> Values);
public record Awareness(string Brand, bool Asked, int N, bool Suppressed, bool LowBase, double? Tom, double? Spont, double? Aided, double? Aware);
public record FunnelStage(string Name, double Value, double? Conversion, bool Exceeds);
public record Funnel(string Brand, bool Asked, int N, bool Suppressed, bool LowBase, List<FunnelStage>? Stages);
public record ImageRow(string Name, List<double> Values);
public record ImageProfile(List<string> Brands, List<ImageRow> Rows);
public record Attribution(int N, bool Suppressed, bool LowBase, double? Value);
public record Advertising(string Brand, bool Asked, int N, bool Suppressed, bool LowBase, double? AdSpont, double? AdAided, double? AdTotal, Attribution Attribution);
public record CategoryAverage(double Tom, double Spont, double Aided, double Aware);
public record BhtDashboard(int Cases, List<string> Waves, List<string> Quarters, List<BrandTrend> Trend, List<Awareness> Awareness, CategoryAverage? CategoryAverage,
    List<Funnel> Funnel, ImageProfile Image, List<Advertising> Advertising);

public record TextGroup(string Id, List<string> Texts, int Cases, int? Suggested, int Similarity);
public record CodebookItem(int Code, string Label, int? Parent);
public record OpenText(int Cases, int Answered, List<TextGroup> Groups, List<CodebookItem> Codebook, string Title);
public record CodingImport(List<string> Errors, Dictionary<string, List<int>> Assigned);
public record ConsistencyRow(string Name, string Unit, string? Excel, string? Spss, string? Html, string? Pptx, bool Match, bool Complete);

// Procesos: tablas con la forma que pide la ficha comercial.
public record ProcessQuestion(string Id, string Label, string Title, string Kind, List<string> Options, bool Banner, bool Overall);
public record ProcessCatalog(List<ProcessQuestion> Questions);
public record ProcessForm(string Code, List<ProcessProposal> Processes, List<string> Pending);
public record ProcessProposal(string Name, string File, List<ProcessTable> Tables, List<ProcessBanner> Banners);
public record ProcessThemes(Dictionary<string, Dictionary<string, string>> Themes);
public record ProcessColumn(string Group, string Label, int N, double? Weighted);
public record ProcessRow(string Label, string Kind, List<double?> Values);
public record ProcessResult(string Process, string Question, string Title, string Name, bool Empty, string BaseLabel, List<ProcessRow> Rows, List<ProcessColumn> Columns);
public record ProcessResults(List<ProcessResult> Tables);

// Solicitudes.
public record EngineRules
{
    public int MinBase { get; init; } = 30;
    public int WarnBase { get; init; } = 50;
    public double WeightMin { get; init; } = 0.30;
    public double WeightMax { get; init; } = 3.0;
    public int MaxIterations { get; init; } = 200;
    public double Tolerance { get; init; } = 1e-6;
}

public record WeightChoice
{
    public string Method { get; init; } = "rim";
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] public Dictionary<string, Dictionary<string, double>>? Targets { get; init; }
    public EngineRules Rules { get; init; } = new();
}

public record EngineQuery
{
    public required string Study { get; init; }
    public required List<string> Waves { get; init; }
    public required string Wave { get; init; }
    public string Period { get; init; } = "wave";
    public Dictionary<string, string> Filters { get; init; } = [];
    public EngineRules Rules { get; init; } = new();
    public Dictionary<string, WeightChoice> Weights { get; init; } = [];
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] public List<string>? Questions { get; init; }
    public List<string> Banners { get; init; } = [];
    public string Percent { get; init; } = "column";
    public bool Weighted { get; init; } = true;
    public bool Show95 { get; init; } = true;
    public bool Show90 { get; init; } = true;
    public bool Correct { get; init; }
    public string? Reference { get; init; }
    public string Missing { get; init; } = "listwise";
}

public record ProcessQuery : EngineQuery
{
    [System.Diagnostics.CodeAnalysis.SetsRequiredMembers]
    public ProcessQuery(EngineQuery query) : base(query) { }
    public List<ProcessPlan> Processes { get; init; } = [];
    public Dictionary<string, Dictionary<string, string>> Themes { get; init; } = [];
    public string Title { get; init; } = "";
    public string Code { get; init; } = "";
    public string Analyst { get; init; } = "";
    public string Date { get; init; } = "";
}
