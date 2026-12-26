using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Platform.Domain;
using Platform.Infrastructure;
using Platform.Web.Support;

namespace Platform.Web.Controllers;

[Authorize(Roles = Roles.Internal)]
public sealed class StudiesController(PlatformStore store, JobQueue jobs) : PageController
{
    [HttpGet("/estudios")]
    public IActionResult Index(StudyModule? modulo, string? buscar)
    {
        var all = Shell.Studies;
        var text = (buscar ?? "").Trim();
        var shown = all.Where(s => modulo is null || s.Module == modulo)
            .Where(s => text.Length == 0 || $"{s.Name} {s.ClientName}".Contains(text, StringComparison.CurrentCultureIgnoreCase)).ToList();
        var decisions = new List<Decision>();
        foreach (var s in all.Where(s => s.Waves.Count > 0))
        {
            var state = store.State(s);
            var path = $"/estudios/{s.Id}/olas/{Format.Wave(s.LastWave!)}";
            var title = $"{s.ClientName} · {s.Name}";
            if (Shell.CanProcess && !state.ChangesApplied)
                decisions.Add(new(title, state.PendingChanges > 0 ? $"{state.PendingChanges} cambios de cuestionario sin resolver en la ola {Format.Wave(s.LastWave!)}. El cálculo está detenido." : "Los cambios están resueltos y falta aplicarlos.", "Resolver cambios", $"{path}/cambios"));
            if (Shell.CanProcess && state is { Real: true, PendingMappings: 0 } && state.File(s.LastWave!) is { Blocking: > 0 })
                decisions.Add(new(title, $"La ola {Format.Wave(s.LastWave!)} tiene errores que bloquean el cálculo.", "Revisar carga", $"{path}/carga"));
            if (Shell.CanProcess && state is { HasDuplicates: true, DuplicatesResolved: false })
                decisions.Add(new(title, $"La ola {Format.Wave(s.LastWave!)} tiene ID duplicados que bloquean el cálculo.", "Revisar carga", $"{path}/carga"));
            if (Shell.CanProcess && state.PendingMappings > 0)
                decisions.Add(new(title, $"{state.PendingMappings} asociaciones sugeridas esperan aprobación.", "Revisar mapeo", $"{path}/mapeo"));
            if (Shell.CanDeliver && Shell.ReviewsOf(s) is > 0 and var n)
                decisions.Add(new(title, $"{n} entregables listos para revisar y publicar.", "Revisar entregables", $"{path}/entregables"));
        }
        return View(new StudiesPage(shown, decisions, modulo, text, s => StatusOf(s)));
    }

    private (string Kind, string Text) StatusOf(Study s)
    {
        if (s.Waves.Count == 0) return ("neutral", "Sin datos");
        var state = store.State(s);
        if (!state.ChangesApplied) return ("danger", "Detenido por cambios");
        if (state is { HasDuplicates: true, DuplicatesResolved: false }) return ("danger", "Con ID duplicados");
        if (state.PendingMappings > 0) return ("warning", "Mapeo pendiente");
        if (store.Blockers(s).Count > 0) return state.Problems.Count > 0 ? ("warning", "Mapeo incompleto") : ("danger", "Con errores de carga");
        if (store.PublicationsOf(s.Id).Any(p => p.Wave == s.LastWave)) return ("success", "Publicado");
        return Shell.ReviewsOf(s) > 0 ? ("info", "En revisión") : ("neutral", "Listo para calcular");
    }

    [HttpPost("/estudios"), Authorize(Roles = Roles.Admin)]
    public IActionResult Create(string? nombre, string? cliente, StudyModule? modulo, string? origen)
    {
        nombre = nombre?.Trim();
        var client = store.Clients.FirstOrDefault(c => c.Id == cliente);
        if (string.IsNullOrEmpty(nombre) || nombre.Length > 80 || client is null || modulo is null || !ModelState.IsValid || origen is not ("SPSS" or "MDD/DDF")
            || store.Real && (modulo != StudyModule.CEX || origen != "SPSS"))
        {
            Fail($"Escriba un nombre de hasta 80 caracteres y elija cliente, módulo y origen.{(store.Real ? " Con casos reales solo está disponible CEX desde SPSS." : "")}");
            return Back("/estudios");
        }
        var study = store.AddStudy(Shell.User, nombre, client, modulo.Value, origen);
        Notify($"Se creó el estudio «{nombre}». Falta cargar su primera ola.");
        return Back(store.Real ? $"/estudios/{study.Id}/nueva-ola" : "/estudios");
    }

    [HttpGet("/trabajos")]
    public IActionResult Jobs() => PartialView("_Jobs", jobs.For(Shell.Studies.Select(s => s.Id)));

    [HttpPost("/trabajos/{job}/cancelar")]
    public IActionResult Cancel(string job)
    {
        var record = Find(job);
        if (jobs.Cancel(record)) store.Log(Shell.User.Name, $"Canceló «{record.Title}»");
        return Jobs();
    }

    [HttpPost("/trabajos/{job}/reintentar")]
    public IActionResult Retry(string job)
    {
        var record = Find(job);
        if (jobs.Retry(record)) store.Log(Shell.User.Name, $"Reintentó «{record.Title}»");
        return Jobs();
    }

    [HttpGet("/trabajos/{job}/resultado")]
    public IActionResult Result(string job)
    {
        var record = Find(job);
        if (record.State != JobState.Done || record.ResultPath is null || !System.IO.File.Exists(record.ResultPath)) throw new ResourceNotFoundException();
        return PhysicalFile(record.ResultPath, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "tablas.xlsx");
    }

    private JobRecord Find(string id) => jobs.Find(id) is { } j && store.FindStudy(Shell.User, j.StudyId) is not null ? j : throw new ResourceNotFoundException();
}

public sealed record Decision(string Title, string Text, string Action, string Url);
public sealed record StudiesPage(IReadOnlyList<Study> Studies, IReadOnlyList<Decision> Decisions, StudyModule? Module, string Search, Func<Study, (string Kind, string Text)> Status);
