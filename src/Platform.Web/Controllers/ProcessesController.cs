using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Platform.Domain;
using Platform.Infrastructure;
using Platform.Web.Support;

namespace Platform.Web.Controllers;

/// <summary>Procesos: las tablas como las pide la ficha comercial y como las entrega el equipo de procesamiento.</summary>
[Authorize(Roles = Roles.Internal), Route("/estudios/{id}/procesos")]
public sealed class ProcessesController(PlatformStore store, EngineClient engine) : PageController
{
    private const string Xlsx = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
    private string Root => $"/estudios/{Study.Id}/procesos";
    private StudyState State => store.State(Study) is { Real: true } s && Study.DatasetKey is not null ? s : throw new ResourceNotFoundException();

    private string PickWave(string? ola)
    {
        var waves = store.CalculableWaves(Study);
        if (waves.Count == 0) throw new EngineDataException($"Todavía no hay una ola que se pueda calcular. Falta {string.Join(" y ", store.Blockers(Study))}.");
        return ola?.Replace("-", "") is { } w && waves.Contains(w) ? w : waves[^1];
    }

    private FilterBar? Bar(string? ola, string? periodo)
    {
        var waves = store.CalculableWaves(Study);
        if (waves.Count == 0) return null;
        string wave = PickWave(ola), kind = Period.Kind(periodo);
        return new(waves.Reverse().ToList(), wave, kind, [], store.Blockers(Study), Study.LastWave!, store.PeriodOf(Study, Period.Code(wave, kind)));
    }

    private ProcessQuery Query(StudyState s, string code, List<ProcessPlan> processes) => new(store.Query(Study, code))
    {
        Processes = processes, Themes = s.Themes, Title = s.ProcessTitle.Length > 0 ? s.ProcessTitle : Study.Name, Code = s.ProcessCode, Analyst = Shell.User.Name, Date = DateTime.Now.ToString("dd / MM / yyyy", null),
    };

    private ProcessPlan Find(string proceso) => State.Processes.FirstOrDefault(p => p.Id == proceso) ?? throw new ResourceNotFoundException();

    private void Edit(ProcessPlan next)
    {
        var s = State;
        lock (s.Sync) s.Processes = [.. s.Processes.Select(p => p.Id == next.Id ? next : p)];
    }

    private static async Task<byte[]?> Read(IFormFile? file, CancellationToken ct)
    {
        if (file is null || file.Length == 0) return null;
        using var memory = new MemoryStream();
        await file.CopyToAsync(memory, ct);
        return memory.ToArray();
    }

    private static string Text(string? value, int most) => value?.Trim() is { } t ? t[..Math.Min(t.Length, most)] : "";

    [HttpGet("")]
    public async Task<IActionResult> Index(string? ola, string? periodo, CancellationToken ct) =>
        View("~/Views/Studies/Processes.cshtml", new ProcessesPage(State, (await engine.ProcessCatalog(Study.DatasetKey!, ct)).Questions, Bar(ola, periodo)));

    [HttpPost("ficha"), RequestSizeLimit(20_000_000)]
    public async Task<IActionResult> ReadForm(IFormFile? archivo, CancellationToken ct)
    {
        var s = State;
        if (s.PendingMappings > 0) { Fail("Primero apruebe o cambie las variables sugeridas en Mapeo: la ficha se busca entre las variables aprobadas y propias."); return Back(Root); }
        if (await Read(archivo, ct) is not { } content) { Fail("Elija la ficha de procesos en Excel."); return Back(Root); }
        ProcessForm form;
        try { form = await engine.ReadForm(Study.DatasetKey!, content, ct); }
        catch (EngineDataException e) { Fail(e.Message); return Back(Root); }
        lock (s.Sync)
        {
            // Un proceso que ya existe con ese nombre se reemplaza; los demás se conservan.
            var names = form.Processes.Select(p => p.Name).ToHashSet(StringComparer.OrdinalIgnoreCase);
            s.Processes = [.. form.Processes.Select(p => new ProcessPlan(PlatformStore.NewId(), p.Name, p.File, p.Tables, p.Banners)), .. s.Processes.Where(p => !names.Contains(p.Name))];
            s.ProcessNotes = form.Pending;
            if (form.Code.Length > 0) s.ProcessCode = Text(form.Code, 40);
        }
        store.Log(Shell.User.Name, $"Leyó la ficha de procesos de {Study.Name}: {form.Processes.Count} procesos, {form.Processes.Sum(p => p.Tables.Count)} tablas");
        Notify($"Ficha leída: {form.Processes.Count} procesos y {form.Processes.Sum(p => p.Tables.Count)} tablas.{(form.Pending.Count > 0 ? " Revise lo que no se encontró." : "")}");
        return Back(Root);
    }

    [HttpPost("temas"), RequestSizeLimit(50_000_000)]
    public async Task<IActionResult> ImportThemes(IFormFile? archivo, CancellationToken ct)
    {
        var s = State;
        if (await Read(archivo, ct) is not { } content) { Fail("Elija un proceso anterior en Excel."); return Back(Root); }
        ProcessThemes found;
        try { found = await engine.ReadThemes(Study.DatasetKey!, content, ct); }
        catch (EngineDataException e) { Fail(e.Message); return Back(Root); }
        lock (s.Sync)
        {
            var next = s.Themes.ToDictionary(t => t.Key, t => new Dictionary<string, string>(t.Value));
            foreach (var (question, themes) in found.Themes)
            {
                var into = next.TryGetValue(question, out var old) ? old : next[question] = [];
                foreach (var (code, theme) in themes) into[code] = theme;
            }
            s.Themes = next;
        }
        store.Log(Shell.User.Name, $"Importó temas de {string.Join(", ", found.Themes.Keys)} en {Study.Name}");
        Notify($"Temas importados: {string.Join(", ", found.Themes.Select(t => $"{t.Value.Count} códigos de {t.Key}"))}.");
        return Back(Root);
    }

    [HttpPost("temas/editar")]
    public async Task<IActionResult> EditThemes(string pregunta, List<string> codigo, List<string?> tema, CancellationToken ct)
    {
        var question = (await engine.ProcessCatalog(Study.DatasetKey!, ct)).Questions.FirstOrDefault(q => q.Id == pregunta && q.Kind == "multi") ?? throw new ResourceNotFoundException();
        var s = State;
        lock (s.Sync)
            s.Themes = new(s.Themes) { [pregunta] = codigo.Zip(tema, (c, t) => (Code: c, Theme: Text(t, 120))).Where(x => x.Theme.Length > 0 && question.Options.Contains(x.Code)).DistinctBy(x => x.Code).ToDictionary(x => x.Code, x => x.Theme) };
        store.Log(Shell.User.Name, $"Cambió los temas de {pregunta} en {Study.Name}");
        Notify($"Temas de {pregunta} guardados.");
        return Back(Root);
    }

    [HttpPost("datos")]
    public IActionResult Details(string? titulo, string? codigo)
    {
        var s = State;
        lock (s.Sync) (s.ProcessTitle, s.ProcessCode) = (Text(titulo, 120), Text(codigo, 40));
        Notify("Encabezado guardado.");
        return Back(Root);
    }

    [HttpPost("nuevo")]
    public async Task<IActionResult> Create(string? nombre, string? archivo, CancellationToken ct)
    {
        var name = Text(nombre, 60);
        if (name.Length == 0) { Fail("Escriba un nombre para el proceso."); return Back(Root); }
        var questions = (await engine.ProcessCatalog(Study.DatasetKey!, ct)).Questions;
        if (questions.Count == 0) { Fail("El estudio no tiene preguntas con categorías o notas."); return Back(Root); }
        var plan = new ProcessPlan(PlatformStore.NewId(), name, Text(archivo, 60) is { Length: > 0 } f ? f : name, [new((questions.FirstOrDefault(q => q.Overall) ?? questions[0]).Id)], []);
        var s = State;
        lock (s.Sync) s.Processes = [.. s.Processes, plan];
        return Back($"{Root}/{plan.Id}");
    }

    [HttpPost("{proceso}/eliminar")]
    public IActionResult Delete(string proceso)
    {
        var plan = Find(proceso);
        var s = State;
        lock (s.Sync) s.Processes = [.. s.Processes.Where(p => p.Id != proceso)];
        store.Log(Shell.User.Name, $"Eliminó el proceso {plan.Name} de {Study.Name}");
        Notify($"Proceso «{plan.Name}» eliminado.");
        return Back(Root);
    }

    [HttpGet("{proceso}")]
    public async Task<IActionResult> Show(string proceso, string? ola, string? periodo, CancellationToken ct)
    {
        var plan = Find(proceso);
        var questions = (await engine.ProcessCatalog(Study.DatasetKey!, ct)).Questions;
        var missing = plan.Tables.SelectMany(t => new[] { t.Question, t.Filter }).Concat(plan.Banners.Select(b => b.Id)).OfType<string>().Distinct().Where(x => questions.All(q => q.Id != x)).ToList();
        var bar = Bar(ola, periodo);
        var tables = bar is null || missing.Count > 0 ? [] : (await engine.Process(Query(State, bar.Info.Code, [plan]), ct)).Tables;
        return View("~/Views/Studies/Process.cshtml", new ProcessPage(plan, questions, missing, tables, bar, State.Processes.Select(p => p.File).Distinct().ToList()));
    }

    [HttpPost("{proceso}")]
    public async Task<IActionResult> Change(string proceso, string? ola, [FromQuery] string? periodo, string? nombre, string? archivo, string? quitarTabla, string? subir, string? quitarBanner, string? agregarTabla, string? agregarBanner,
        List<string>? conBase, CancellationToken ct)
    {
        var plan = Find(proceso);
        var questions = (await engine.ProcessCatalog(Study.DatasetKey!, ct)).Questions;
        List<ProcessTable> tables = [.. plan.Tables];
        List<ProcessBanner> banners = [.. plan.Banners.Where(b => b.Id != quitarBanner).Select(b => b with { Base = conBase?.Contains(b.Id) == true })];
        if (int.TryParse(quitarTabla, out var i) && i >= 0 && i < tables.Count)
        {
            if (tables.Count == 1) Fail("El proceso necesita al menos una pregunta.");
            else tables.RemoveAt(i);
        }
        if (int.TryParse(subir, out var up) && up > 0 && up < tables.Count) (tables[up - 1], tables[up]) = (tables[up], tables[up - 1]);
        if (questions.Any(q => q.Id == agregarTabla)) tables.Add(new(agregarTabla!));
        if (questions.Any(q => q.Id == agregarBanner && q.Banner) && banners.All(b => b.Id != agregarBanner)) banners.Add(new(agregarBanner!, true));
        Edit(plan with { Name = Text(nombre, 60) is { Length: > 0 } n ? n : plan.Name, File = Text(archivo, 60) is { Length: > 0 } f ? f : plan.File, Tables = tables, Banners = banners });
        return Back($"{Root}/{proceso}?ola={Uri.EscapeDataString(ola ?? "")}&periodo={Period.Kind(periodo)}");
    }

    /// <summary>Título y filtro por notas de una tabla.</summary>
    [HttpPost("{proceso}/tabla/{indice:int}")]
    public async Task<IActionResult> ChangeTable(string proceso, int indice, string? ola, [FromQuery] string? periodo, string? titulo, string? filtro, int? desde, int? hasta, string? nombreFiltro, CancellationToken ct)
    {
        var plan = Find(proceso);
        var back = $"{Root}/{proceso}?ola={Uri.EscapeDataString(ola ?? "")}&periodo={Period.Kind(periodo)}";
        if (indice < 0 || indice >= plan.Tables.Count) throw new ResourceNotFoundException();
        var questions = (await engine.ProcessCatalog(Study.DatasetKey!, ct)).Questions;
        var by = questions.FirstOrDefault(q => q.Id == filtro && q.Kind == "scale")?.Id;
        if (by is not null && (desde is null || hasta is null || desde > hasta)) { Fail("Para filtrar por notas escriba desde y hasta qué nota."); return Back(back); }
        var old = plan.Tables[indice];
        var title = Text(titulo, 500);
        var name = Text(nombreFiltro, 60);
        // Un nombre automático no se conserva al cambiar las notas.
        if (name.Length == 0 || by is not null && name == Notes(old)) name = by is null ? "" : Notes(new(old.Question) { Low = desde!.Value, High = hasta!.Value });
        else if (by is null && old.Filter is not null && name == Notes(old)) name = "";
        var next = old with { Title = title == questions.FirstOrDefault(q => q.Id == old.Question)?.Title ? "" : title, Filter = by, Low = by is null ? 0 : desde!.Value, High = by is null ? 0 : hasta!.Value, Name = name };
        Edit(plan with { Tables = [.. plan.Tables.Select((t, i) => i == indice ? next : t)] });
        Notify("Tabla guardada.");
        return Back(back);
    }

    private static string Notes(ProcessTable t) => t.Low == t.High ? $"Notas {t.Low}" : $"Notas de {t.Low} a {t.High}";

    [HttpGet("excel")]
    public async Task<IActionResult> Excel(string? archivo, string? ola, string? periodo, CancellationToken ct)
    {
        var s = State;
        var processes = s.Processes.Where(p => string.Equals(p.File, archivo, StringComparison.OrdinalIgnoreCase)).ToList();
        if (processes.Count == 0) throw new ResourceNotFoundException();
        var code = Period.Code(PickWave(ola), Period.Kind(periodo));
        var content = await engine.ProcessFile("excel", Query(s, code, processes), ct);
        store.Log(Shell.User.Name, $"Descargó {processes[0].File} de {Study.Name}, {Period.Title(code)}");
        return File(content, Xlsx, $"{string.Concat(processes[0].File.Select(c => char.IsLetterOrDigit(c) ? c : '_'))}_{Period.Slug(code)}.xlsx");
    }

    [HttpGet("abiertas")]
    public async Task<IActionResult> Coded(string? ola, string? periodo, CancellationToken ct)
    {
        var s = State;
        if (s.Processes.Count == 0) throw new ResourceNotFoundException();
        var code = Period.Code(PickWave(ola), Period.Kind(periodo));
        byte[] content;
        try { content = await engine.ProcessFile("coded", Query(s, code, s.Processes), ct); }
        catch (EngineDataException e) { Fail(e.Message); return Back(Root); }
        store.Log(Shell.User.Name, $"Descargó las abiertas codificadas de {Study.Name}, {Period.Title(code)}");
        return File(content, Xlsx, $"abiertas_codificadas_{Period.Slug(code)}.xlsx");
    }
}

public sealed record ProcessesPage(StudyState State, List<ProcessQuestion> Questions, FilterBar? Bar);
public sealed record ProcessPage(ProcessPlan Plan, List<ProcessQuestion> Questions, List<string> Missing, List<ProcessResult> Tables, FilterBar? Bar, List<string> Files);
