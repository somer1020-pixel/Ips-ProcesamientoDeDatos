using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Platform.Domain;
using Platform.Infrastructure;
using Platform.Web.Support;

namespace Platform.Web.Controllers;

/// <summary>La base cargada, solo para mirarla: sus registros y los valores de cada variable. Los datos personales no se muestran.</summary>
[Authorize(Roles = Roles.Internal), Route("/estudios/{id}/base")]
public sealed class DataController(PlatformStore store, EngineClient engine) : PageController
{
    private const int PageSize = 50, Columns = 12;

    [HttpGet("")]
    public async Task<IActionResult> Index(string? fuente, string? vista, string? buscar, string? variable, string? antes, string? valor, string? registro, bool codigos, int pagina, int columnas, CancellationToken ct)
    {
        var state = store.State(Study);
        if (!state.Real) throw new ResourceNotFoundException();
        var sources = state.Files.OrderByDescending(f => f.Wave).Select(f => new DataSource($"ola-{f.Wave}", $"Ola {Format.Wave(f.Wave)}", f, false))
            .Concat(state.Waiting.Concat(state.Files).DistinctBy(f => f.FileId).Select(f => new DataSource($"archivo-{f.FileId}", $"Archivo completo: {f.Upload.FileName}", f, true))).ToList();
        if (sources.Count == 0) throw new ResourceNotFoundException();
        var source = string.IsNullOrEmpty(fuente) ? sources[0] : sources.FirstOrDefault(s => s.Key == fuente) ?? throw new ResourceNotFoundException();
        // El archivo completo incluye lo descartado y lo eliminado; la ola, solo lo que se calcula.
        var scope = source.Whole ? new DescribeQuery(null, []) : new DescribeQuery(source.File.Select, state.Removed(source.File.FileId));
        var data = await engine.Describe(Study.Id, source.File.FileId, scope, ct);
        var hidden = state.Mapping.Where(m => m.Personal).Select(m => m.Name).ToHashSet();
        List<VariableSummary> all = [.. data.Variables.Select(v => hidden.Contains(v.Name) ? v with { Personal = true, Answered = 0, Distinct = 0, Low = null, High = null, Mean = null } : v)];
        var text = buscar?.Trim() ?? "";
        List<VariableSummary> found = [.. all.Where(v => text.Length == 0 || v.Name.Contains(text, StringComparison.OrdinalIgnoreCase) || v.Label.Contains(text, StringComparison.OrdinalIgnoreCase))];
        var by = all.FirstOrDefault(v => v.Name == variable && !v.Personal);
        var id = state.Mapping.FirstOrDefault(m => m.Concept == "core.id" && !m.Personal && m.Status is (MappingStatus.Approved or MappingStatus.Suggested))?.Name;
        if (all.All(v => v.Name != id || v.Personal)) id = null;
        var records = vista != "variables";
        List<VariableSummary> open = [.. found.Where(v => !v.Personal)];
        var block = Math.Clamp(columnas, 0, Math.Max(0, (open.Count - 1) / Columns));
        List<VariableSummary> shown = records ? [.. open.Skip(block * Columns).Take(Columns)] : [];
        RecordPage? page = null;
        if (records || by is not null)
            page = await engine.Records(Study.Id, source.File.FileId, new RecordQuery(scope.Select, scope.Drop, id)
            {
                Ids = records && id is not null ? [.. (registro ?? "").Split([',', ';', ' '], StringSplitOptions.RemoveEmptyEntries).Distinct().Take(500)] : [],
                Variable = by?.Name, Value = records && by is not null && (antes is null || antes == by.Name) && !string.IsNullOrEmpty(valor) ? valor : null, Columns = [.. shown.Select(v => v.Name)],
                Offset = Math.Clamp(pagina, 0, 100_000) * PageSize, Limit = records ? PageSize : 0, Codes = codigos, Most = 200,
            }, ct);
        return View("~/Views/Studies/Data.cshtml", new DataPage(sources, source, data.Cases, all, found, shown, by, page, records, text, id is null ? null : registro ?? "",
            string.IsNullOrEmpty(valor) || antes is not null && antes != by?.Name ? null : valor, codigos, Math.Clamp(pagina, 0, 100_000), block, PageSize, Columns, open.Count));
    }
}

public sealed record DataSource(string Key, string Name, WaveFile File, bool Whole);
/// <summary>Record es nulo si el estudio todavía no tiene una variable de identificación.</summary>
public sealed record DataPage(List<DataSource> Sources, DataSource Source, int Cases, List<VariableSummary> All, List<VariableSummary> Found, List<VariableSummary> Shown, VariableSummary? By, RecordPage? Page, bool Records,
    string Search, string? Record, string? Value, bool Codes, int Number, int Block, int Size, int Columns, int Open);
