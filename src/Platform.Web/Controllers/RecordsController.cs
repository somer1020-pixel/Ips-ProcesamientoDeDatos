using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Platform.Domain;
using Platform.Infrastructure;
using Platform.Web.Support;

namespace Platform.Web.Controllers;

/// <summary>Registros de una ola: buscarlos, sacarlos del cálculo con una justificación y restaurarlos.</summary>
[Authorize(Roles = Roles.Internal), Route("/estudios/{id}/olas/{ola}/registros")]
public sealed class RecordsController(PlatformStore store, EngineClient engine, IServiceProvider services) : PageController
{
    private const int PageSize = 50, MinReason = 15, MaxReason = 1000;
    private static readonly string[] Shown = ["core.date", "cex.nps", "cex.satisfaction_overall", "cex.verbatim"];
    private StudyState State => store.State(Study);
    private StudyWorkflow Workflow => services.GetService<StudyWorkflow>() ?? throw new ResourceNotFoundException();
    private string Root => $"/estudios/{Study.Id}/olas/{Format.Wave(Wave)}/registros";
    private WaveFile File_ => State.Real ? State.File(Wave)! : throw new ResourceNotFoundException();

    private static List<string> Split(string? ids) => [.. (ids ?? "").Split([',', ';', '\n', '\r', '\t', ' '], StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries).Distinct().Take(5000)];

    private RecordQuery Query(string? ids, string? variable, string? valor)
    {
        var file = File_;
        string? Of(string concept) => State.Mapping.FirstOrDefault(m => m.Concept == concept && m.Status is (MappingStatus.Approved or MappingStatus.Suggested))?.Name;
        var by = string.IsNullOrEmpty(variable) ? null : variable;
        return new RecordQuery(file.Select, State.Removed(file.FileId), Of("core.id"))
        {
            Consent = State.ConsentFor(file: true), Ids = Split(ids), Variable = by, Value = by is null || string.IsNullOrEmpty(valor) ? null : valor,
            Columns = [.. Shown.Select(Of).Append(by).OfType<string>().Distinct()], Limit = PageSize,
        };
    }

    [HttpGet("")]
    public async Task<IActionResult> Index(string? ids, string? variable, string? antes, string? valor, int pagina, CancellationToken ct)
    {
        // Al cambiar de variable, el valor elegido era de la anterior.
        var q = Query(ids, variable, antes is null || antes == variable ? valor : null) with { Offset = Math.Clamp(pagina, 0, 100_000) * PageSize };
        RecordPage page;
        string? error = null;
        try { page = await engine.Records(Study.Id, File_.FileId, q, ct); }
        catch (EngineDataException e) { (error, q) = (e.Message, Query(null, null, null)); page = await engine.Records(Study.Id, File_.FileId, q, ct); }
        return View("~/Views/Studies/Records.cshtml", new RecordsPage(State, page, q, ids ?? "", q.Offset / PageSize, PageSize, [.. State.Removals.Where(r => r.FileId == File_.FileId).OrderByDescending(r => r.At)], error));
    }

    [HttpPost("eliminar"), RequestFormLimits(ValueCountLimit = 2048)]
    public async Task<IActionResult> Remove(List<int>? fila, bool todos, int esperados, string? ids, string? variable, string? valor, string? motivo, CancellationToken ct)
    {
        var back = $"{Root}?ids={Uri.EscapeDataString(ids ?? "")}&variable={Uri.EscapeDataString(variable ?? "")}&valor={Uri.EscapeDataString(valor ?? "")}";
        var reason = string.Join(' ', (motivo ?? "").Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries));
        if (reason.Length is < MinReason or > MaxReason) { Fail($"Escriba la justificación, entre {MinReason} y {Format.Integer(MaxReason)} caracteres."); return Back(back); }
        try
        {
            var q = Query(ids, variable, valor);
            var all = await engine.Records(Study.Id, File_.FileId, q with { Limit = 0, Every = true }, ct);
            // «Todos» son los que la persona vio contados, no los que haya ahora.
            if (todos && q is { Ids.Count: 0, Value: null }) throw new EngineDataException("Para eliminar todos los resultados, busque primero por ID o por un valor.");
            if (todos && all.Total != esperados) throw new EngineDataException("Los resultados cambiaron desde que los vio. Revíselos otra vez.");
            Notify(await Workflow.RemoveRecords(Study, Wave, todos ? all.Every : [.. (fila ?? []).Intersect(all.Every)], reason, Shell.User, ct));
        }
        catch (EngineDataException e) { Fail("No se eliminó ningún registro. " + e.Message); return Back(back); }
        return Back(Root);
    }

    [HttpPost("restaurar")]
    public async Task<IActionResult> Restore(string eliminacion, CancellationToken ct)
    {
        if (State.Removals.All(r => r.Id != eliminacion || r.FileId != File_.FileId)) throw new ResourceNotFoundException();
        try { Notify(await Workflow.RestoreRecords(Study, eliminacion, Shell.User, ct)); }
        catch (EngineDataException e) { Fail(e.Message); }
        return Back(Root);
    }

    [HttpGet("descargar")]
    public async Task<IActionResult> Download(CancellationToken ct)
    {
        // Un texto que empieza como fórmula no debe ejecutarse al abrirlo en Excel.
        static string Cell(string s) => $"\"{(s.Length > 0 && "=+-@".Contains(s[0]) ? "'" : "")}{s.Replace("\"", "\"\"")}\"";
        var file = File_;
        var id = Query(null, null, null).Id;
        var text = new System.Text.StringBuilder("ID;Fila del archivo;Ola;Estado;Justificación;Eliminado por;Fecha;Restaurado por;Fecha de restauración\r\n");
        foreach (var r in State.Removals.Where(r => r.FileId == file.FileId).OrderBy(r => r.At))
            for (var offset = 0; offset < r.Rows.Count; offset += 5000)
                foreach (var row in (await engine.Records(Study.Id, file.FileId, new RecordQuery(null, [], id) { Consent = State.ConsentFor(file: true), Only = r.Rows, Offset = offset, Limit = 5000 }, ct)).Rows)
                    text.Append(string.Join(';', new[] { row.Id, $"{row.Row + 1}", Format.Wave(r.Wave), r.Active ? "Eliminado" : "Restaurado", r.Reason, r.User, Format.DateTime(r.At), r.RestoredBy ?? "", r.RestoredAt is { } at ? Format.DateTime(at) : "" }.Select(Cell))).Append("\r\n");
        return File([.. System.Text.Encoding.UTF8.Preamble, .. System.Text.Encoding.UTF8.GetBytes(text.ToString())], "text/csv; charset=utf-8", $"registros_eliminados_{Format.Wave(Wave)}.csv");
    }
}

public sealed record RecordsPage(StudyState State, RecordPage Page, RecordQuery Query, string Ids, int Number, int Size, List<Removal> Removals, string? Error);
