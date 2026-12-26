using System.Text.Json;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Options;
using Platform.Contracts;
using Platform.Domain;
using Platform.Infrastructure;
using Platform.Web.Support;

namespace Platform.Web.Controllers;

[Authorize(Roles = Roles.Internal), Route("/estudios/{id}")]
public sealed class AnalysisController(PlatformStore store, EngineClient engine, JobQueue jobs, IOptions<EngineOptions> options) : PageController
{
    private StudyState State => store.State(Study);
    private static readonly string[] Periods = ["wave", "ytd", "m3", "m6", "m12"];

    /// <summary>La ola pedida si se puede calcular; si no, la última calculable.</summary>
    private string PickWave(string? ola)
    {
        var waves = store.CalculableWaves(Study);
        if (waves.Count == 0) throw new EngineDataException($"Todavía no hay una ola que se pueda calcular. Falta {string.Join(" y ", store.Blockers(Study))}.");
        return ola?.Replace("-", "") is { } w && waves.Contains(w) ? w : waves[^1];
    }

    /// <summary>Solo categorías que existen en el estudio.</summary>
    internal static Dictionary<string, string> Filters(QuestionCatalog catalog, params (string Key, string? Value)[] items) =>
        items.Where(i => i.Value is not null && catalog.Filter(i.Key).Contains(i.Value)).ToDictionary(i => i.Key, i => i.Value!);

    private FilterBar Bar(string wave, string period, Dictionary<string, string> filters) =>
        new(store.CalculableWaves(Study).Reverse().ToList(), wave, period, filters, store.Blockers(Study), Study.LastWave!);

    // --- 07 Tablas ---
    [HttpGet("tablas/{plan}")]
    public async Task<IActionResult> Tables(string plan, string? ola, CancellationToken ct)
    {
        if (plan != "estandar" || Study.DatasetKey is null) throw new ResourceNotFoundException();
        var wave = PickWave(ola);
        var catalog = await engine.Questions(Study.DatasetKey, ct);
        var result = await engine.Tables(store.PlanQuery(Study, wave), ct);
        return View("~/Views/Studies/Tables.cshtml", new TablesPage(State, catalog, result, Bar(wave, "wave", [])));
    }

    [HttpPost("tablas/{plan}")]
    public async Task<IActionResult> EditPlan(string plan, string? ola, string? quitar, string? agregarFila, string? agregarColumna, string? zona, string? porcentaje, bool ponderado,
        bool s95, bool s90, bool corregir, string? referencia, CancellationToken ct)
    {
        var catalog = await engine.Questions(Study.DatasetKey!, ct);
        var s = State;
        lock (s.Sync)
        {
            var p = s.Plan;
            var questions = p.Questions.Where(q => q != quitar).ToList();
            var banners = p.Banners.Where(b => b != quitar).ToList();
            if (catalog.Questions.Any(q => q.Id == agregarFila) && !questions.Contains(agregarFila!)) questions.Add(agregarFila!);
            if (catalog.Banners.Any(b => b.Id == agregarColumna) && !banners.Contains(agregarColumna!)) banners.Add(agregarColumna!);
            if (questions.Count == 0) { Fail("El plan necesita al menos una pregunta."); return Back($"/estudios/{Study.Id}/tablas/{plan}?ola={ola}"); }
            var reference = referencia?.Replace("-", "") ?? "";
            var next = new TablePlan(questions, banners)
            {
                Zone = catalog.Filter("zone").Contains(zona ?? "") ? zona! : "", Percent = porcentaje is "row" or "total" ? porcentaje : "column", Weighted = ponderado, Show95 = s95, Show90 = s90, Correct = corregir,
                Reference = store.CalculableWaves(Study).Contains(reference) ? reference : "",
            };
            if (JsonSerializer.Serialize(next) != JsonSerializer.Serialize(p)) { s.Plan = next; s.PlanVersion++; s.PlanEdited = true; }
        }
        return Back($"/estudios/{Study.Id}/tablas/{plan}?ola={ola}");
    }

    [HttpPost("tablas/{plan}/procesar")]
    public IActionResult Process(string plan, string? ola)
    {
        var wave = PickWave(ola);
        var q = store.PlanQuery(Study, wave);
        var id = PlatformStore.NewId();
        var output = Path.Combine(Path.GetFullPath(options.Value.WorkFolder), "results", id);
        jobs.Enqueue(new JobRecord
        {
            Id = id, StudyId = Study.Id, Title = $"Tablas de banner · {Study.ClientName} {Format.Wave(wave)}", Total = q.Questions!.Count,
            Job = new EngineJob(id, "banner_tables", new EngineDataset(q.Study, q.Waves, State.DataVersion), State.MappingVersion, State.WeightName, store.RuleSetVersion,
                JsonSerializer.SerializeToElement(q, EngineClient.Json), output),
        });
        store.Log(Shell.User.Name, $"Procesó {q.Questions.Count} tablas, ola {Format.Wave(wave)}");
        Notify("El trabajo quedó en cola.");
        return Back("/estudios");
    }

    [HttpGet("tablas/{plan}/excel")]
    public async Task<IActionResult> Excel(string plan, string? ola, CancellationToken ct)
    {
        var wave = PickWave(ola);
        var (content, media) = await engine.Export("excel_tables", store.PlanQuery(Study, wave), ct);
        store.Log(Shell.User.Name, $"Descargó tablas en Excel, ola {Format.Wave(wave)}");
        return File(content, media, $"tablas_{Format.Wave(wave)}.xlsx");
    }

    // --- 08 Drivers ---
    [HttpGet("drivers")]
    public async Task<IActionResult> Drivers(string? ola, string? metodo, string? perdidos, CancellationToken ct)
    {
        if (Study.Module != StudyModule.CEX || Study.DatasetKey is null) throw new ResourceNotFoundException();
        var wave = PickWave(ola);
        var missing = perdidos == "mean" ? "mean" : "listwise";
        var report = await engine.Drivers(store.Query(Study, wave) with { Missing = missing }, ct);
        return View("~/Views/Studies/Drivers.cshtml", new DriversPage(report, metodo is "correlation" or "beta" or "johnson" ? metodo : "shapley", missing, Bar(wave, "wave", [])));
    }

    // --- 09 CEX ---
    [HttpGet("cex")]
    public async Task<IActionResult> Cex(string? ola, string? periodo, string? zona, string? edad, CancellationToken ct)
    {
        if (Study.Module != StudyModule.CEX || Study.DatasetKey is null) throw new ResourceNotFoundException();
        var wave = PickWave(ola);
        var period = Periods.Contains(periodo) ? periodo! : "wave";
        var filters = Filters(await engine.Questions(Study.DatasetKey, ct), ("zone", zona), ("age", edad));
        var data = await engine.Cex(store.Query(Study, wave) with { Period = period, Filters = filters }, ct);
        var text = data.About.HasText ? await engine.OpenText(Study.DatasetKey, wave, "similar", ct) : null;
        return View("~/Views/Studies/Cex.cshtml", new CexPage(data, Bar(wave, period, filters), text is null ? [] : Quotes(State, wave, text), text?.Answered ?? 0));
    }

    /// <summary>Solo textos de grupos revisados.</summary>
    internal static List<Quote> Quotes(StudyState s, string wave, OpenText text)
    {
        lock (s.Sync)
        {
            if (!s.Coding.TryGetValue(wave, out var coding)) return [];
            return [.. text.Groups.Where(g => coding.TryGetValue(g.Id, out var c) && c.Status == CodingStatus.Reviewed)
                .Select(g => new Quote(g.Texts[0], string.Join(", ", coding[g.Id].Codes.Select(n => $"{n} {s.Codes.First(c => c.Number == n).Label}")), g.Cases))];
        }
    }

    // --- 10 BHT ---
    [HttpGet("bht")]
    public async Task<IActionResult> Bht(string? ola, string? periodo, string? segmento, string? comparar, CancellationToken ct)
    {
        if (Study.Module != StudyModule.BHT || Study.DatasetKey is null) throw new ResourceNotFoundException();
        var wave = PickWave(ola);
        var period = Periods.Contains(periodo) ? periodo! : "wave";
        var filters = segmento == "Usuario" ? new Dictionary<string, string> { ["category_user"] = segmento } : [];
        var data = await engine.Bht(store.Query(Study, wave) with { Period = period, Filters = filters }, ct);
        return View("~/Views/Studies/Bht.cshtml", new BhtPage(data, Bar(wave, period, filters), comparar == "promedio"));
    }
}

public sealed record FilterBar(List<string> Waves, string Wave, string Period, Dictionary<string, string> Filters, IReadOnlyList<string> Blockers, string LastWave);
public sealed record TablesPage(StudyState State, QuestionCatalog Catalog, TablesResult Result, FilterBar Bar);
public sealed record DriversPage(DriverReport Report, string Method, string Missing, FilterBar Bar);
public sealed record Quote(string Text, string Codes, int Cases);
public sealed record CexPage(CexDashboard Data, FilterBar Bar, List<Quote> Quotes, int Answered);
public sealed record BhtPage(BhtDashboard Data, FilterBar Bar, bool Average);
