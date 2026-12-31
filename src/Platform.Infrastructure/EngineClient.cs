using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Microsoft.Extensions.Options;

namespace Platform.Infrastructure;

public sealed class EngineOptions
{
    public string Url { get; set; } = "http://127.0.0.1:8765";
    public string Key { get; set; } = "";
    /// <summary>Ejecutable y argumentos previos a «run job.json».</summary>
    public string Command { get; set; } = "engine";
    public string Arguments { get; set; } = "";
    public string WorkFolder { get; set; } = "App_Data";
    /// <summary>La aplicación inicia y vigila el motor, con un puerto libre y una clave de un solo uso.</summary>
    public bool Managed { get; set; }
    public string DataRoot { get; set; } = "";
}

/// <summary>El motor no responde. La página muestra qué pasó y qué hacer.</summary>
public sealed class EngineUnavailableException(string message, Exception? inner = null) : Exception(message, inner);

/// <summary>El motor rechazó los datos pedidos; el texto se puede mostrar a la persona.</summary>
public sealed class EngineDataException(string message) : Exception(message);

public sealed class EngineClient(HttpClient http, IOptions<EngineOptions> options)
{
    public static readonly JsonSerializerOptions Json = new() { PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower };

    public Task<EngineHealth> Health(CancellationToken ct = default) => Get<EngineHealth>("health", ct);
    public Task<Overview> Overview(string study, CancellationToken ct = default) => Get<Overview>($"studies/{study}/overview", ct);
    public Task<ValidationReport> Validation(string study, string wave, bool resolved, CancellationToken ct = default) =>
        Get<ValidationReport>($"studies/{study}/validation/{wave}?duplicates_resolved={(resolved ? "true" : "false")}", ct);
    public Task<VariableList> Variables(string study, CancellationToken ct = default) => Get<VariableList>($"studies/{study}/variables", ct);
    public Task<WaveChanges> Changes(string study, CancellationToken ct = default) => Get<WaveChanges>($"studies/{study}/wave-changes", ct);
    public Task<ScaleSeries> Series(string study, bool joined, CancellationToken ct = default) =>
        Get<ScaleSeries>($"studies/{study}/scale-series?joined={(joined ? "true" : "false")}", ct);
    public Task<QuestionCatalog> Questions(string study, CancellationToken ct = default) => Get<QuestionCatalog>($"studies/{study}/questions", ct);
    public Task<OpenText> OpenText(string study, string wave, string mode, CancellationToken ct = default) =>
        Get<OpenText>($"studies/{study}/open-text/{wave}?mode={Uri.EscapeDataString(mode)}", ct);
    public Task<WeightReport> Weight(EngineQuery q, WeightChoice choice, CancellationToken ct = default) =>
        Post<WeightReport>("weighting", new { q.Study, q.Wave, q.Period, q.Waves, q.Weights, choice.Method, choice.Rules, choice.Targets }, ct);
    public Task<WeightOptions> WeightOptions(string study, IReadOnlyList<string> waves, CancellationToken ct = default) => Get<WeightOptions>($"studies/{study}/weight-options/{waves[^1]}?waves={string.Join(",", waves)}", ct);
    public Task<ImportedFile> Import(string study, string file, CancellationToken ct = default) => Post<ImportedFile>($"real/{study}/files/{file}", new { }, ct);
    public Task<SplitPreview> Split(string study, string file, SplitQuery q, CancellationToken ct = default) => Post<SplitPreview>($"real/{study}/files/{file}/split", q, ct);
    public Task<DataSummary> Describe(string study, string file, DescribeQuery q, CancellationToken ct = default) => Post<DataSummary>($"real/{study}/files/{file}/variables", q, ct);
    public Task<RecordPage> Records(string study, string file, RecordQuery q, CancellationToken ct = default) => Post<RecordPage>($"real/{study}/files/{file}/records", q, ct);
    public Task<StudyVersion> SaveVersion(string study, StudyDefinition definition, CancellationToken ct = default) => Post<StudyVersion>($"real/{study}/versions", definition, ct);
    public Task<TablesResult> Tables(EngineQuery q, CancellationToken ct = default) => Post<TablesResult>("tables", q, ct);
    public Task<CexDashboard> Cex(EngineQuery q, CancellationToken ct = default) => Post<CexDashboard>("cex", q, ct);
    public Task<BhtDashboard> Bht(EngineQuery q, CancellationToken ct = default) => Post<BhtDashboard>("bht", q, ct);
    public Task<DriverReport> Drivers(EngineQuery q, CancellationToken ct = default) => Post<DriverReport>("drivers", q, ct);
    public Task<List<ConsistencyRow>> Consistency(EngineQuery query, IReadOnlyDictionary<string, byte[]> files, CancellationToken ct = default) =>
        Post<List<ConsistencyRow>>("consistency", new { query, files }, ct);
    public Task<CodingImport> ImportCoding(byte[] content, IEnumerable<string> groups, IEnumerable<int> codes, int version, CancellationToken ct = default) =>
        Post<CodingImport>("coding/import", new { content, groups, codes, version }, ct);

    public async Task<(byte[] Content, string MediaType)> Export(string kind, EngineQuery q, CancellationToken ct = default)
    {
        using var response = await Send(HttpMethod.Post, $"exports/{kind}", q, ct);
        return (await response.Content.ReadAsByteArrayAsync(ct), response.Content.Headers.ContentType?.ToString() ?? "application/octet-stream");
    }

    public Task<ProcessCatalog> ProcessCatalog(string study, CancellationToken ct = default) => Get<ProcessCatalog>($"studies/{study}/process-catalog", ct);
    public Task<ProcessForm> ReadForm(string study, byte[] content, CancellationToken ct = default) => Post<ProcessForm>($"studies/{study}/process-form", new { content }, ct);
    public Task<ProcessThemes> ReadThemes(string study, byte[] content, CancellationToken ct = default) => Post<ProcessThemes>($"studies/{study}/process-themes", new { content }, ct);
    public Task<ProcessResults> Process(ProcessQuery q, CancellationToken ct = default) => Post<ProcessResults>("process", q, ct);

    /// <summary>«excel»: las tablas. «coded»: las preguntas abiertas con sus códigos.</summary>
    public async Task<byte[]> ProcessFile(string kind, ProcessQuery q, CancellationToken ct = default)
    {
        using var response = await Send(HttpMethod.Post, $"process/{kind}", q, ct);
        return await response.Content.ReadAsByteArrayAsync(ct);
    }

    public async Task<byte[]> ExportCoding(int version, IEnumerable<object> rows, CancellationToken ct = default)
    {
        using var response = await Send(HttpMethod.Post, "coding/export", new { version, rows }, ct);
        return await response.Content.ReadAsByteArrayAsync(ct);
    }

    private async Task<T> Get<T>(string path, CancellationToken ct)
    {
        using var response = await Send(HttpMethod.Get, path, null, ct);
        return (await response.Content.ReadFromJsonAsync<T>(Json, ct))!;
    }

    private async Task<T> Post<T>(string path, object body, CancellationToken ct)
    {
        using var response = await Send(HttpMethod.Post, path, body, ct);
        return (await response.Content.ReadFromJsonAsync<T>(Json, ct))!;
    }

    private async Task<HttpResponseMessage> Send(HttpMethod method, string path, object? body, CancellationToken ct)
    {
        using var request = new HttpRequestMessage(method, path);
        request.Headers.Add("X-Engine-Key", options.Value.Key);
        if (body is not null) request.Content = JsonContent.Create(body, body.GetType(), options: Json);
        HttpResponseMessage response;
        try
        {
            response = await http.SendAsync(request, ct);
        }
        catch (HttpRequestException e)
        {
            throw new EngineUnavailableException("El motor de cálculo no responde.", e);
        }
        catch (TaskCanceledException e) when (!ct.IsCancellationRequested)
        {
            throw new EngineUnavailableException("El motor de cálculo tardó demasiado en responder.", e);
        }
        if (response.IsSuccessStatusCode) return response;
        using (response)
        {
            if (response.StatusCode is HttpStatusCode.UnprocessableEntity or HttpStatusCode.NotFound && response.Content.Headers.ContentType?.MediaType == "application/json")
            {
                var text = await response.Content.ReadAsStringAsync(ct);
                using var json = JsonDocument.Parse(text);
                var detail = json.RootElement.TryGetProperty("detail", out var d) && d.ValueKind == JsonValueKind.String ? d.GetString() : null;
                throw new EngineDataException(detail ?? "El motor no aceptó la solicitud.");
            }
            throw new EngineUnavailableException($"El motor de cálculo respondió con el código {(int)response.StatusCode}.");
        }
    }
}
