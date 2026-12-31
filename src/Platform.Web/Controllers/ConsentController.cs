using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Platform.Domain;
using Platform.Infrastructure;
using Platform.Web.Support;

namespace Platform.Web.Controllers;

/// <summary>Autorización de datos: a partir de una respuesta, qué variables se ocultan solo en los registros que no autorizan.</summary>
[Authorize(Roles = Roles.CanProcess), Route("/estudios/{id}/olas/{ola}/autorizacion")]
public sealed class ConsentController(PlatformStore store, EngineClient engine, IServiceProvider services) : PageController
{
    private static readonly string[] Words = ["autoriza", "autorizo", "consent", "compartir"];
    private StudyState State => store.State(Study) is { Real: true } s ? s : throw new ResourceNotFoundException();
    private StudyWorkflow Workflow => services.GetService<StudyWorkflow>() ?? throw new ResourceNotFoundException();
    private string Root => $"/estudios/{Study.Id}/olas/{Format.Wave(Wave)}/autorizacion";

    /// <summary>Solo una pregunta con respuestas cerradas puede decidir.</summary>
    private static List<MappingItem> Questions(StudyState s) => [.. s.Mapping.Where(m => !m.Empty && m.Options.Count is >= 1 and <= 30)];

    /// <summary>Todo lo que sale en una base, salvo el identificador.</summary>
    private static List<MappingItem> Hideable(StudyState s) =>
        [.. s.Mapping.Where(m => !m.Empty && m.Status != MappingStatus.Rejected && m.Concept != "core.id")];

    [HttpGet("")]
    public async Task<IActionResult> Index(string? variable, CancellationToken ct)
    {
        var s = State;
        var questions = Questions(s);
        var by = questions.FirstOrDefault(q => q.Name == variable) ?? questions.FirstOrDefault(q => q.Name == s.Consent?.Variable)
            ?? questions.FirstOrDefault(q => Words.Any(w => $"{q.Name} {q.Label}".Contains(w, StringComparison.OrdinalIgnoreCase)));
        Dictionary<string, int> cases = [];
        if (by is not null)
        {
            var known = by.Options.Select(o => o.Code).ToHashSet();
            var file = s.File(Wave)!;
            try
            {
                var page = await engine.Records(Study.Id, file.FileId, new RecordQuery(file.Select, s.Removed(file.FileId), null) { Variable = by.Name, Limit = 0, Most = 200 }, ct);
                // Lo que no está entre las opciones cuenta como sin respuesta, igual que en el motor.
                cases = page.Values.GroupBy(v => known.Contains(v.Value) ? v.Value : "").ToDictionary(g => g.Key, g => g.Sum(v => v.Cases));
            }
            catch (EngineDataException) { cases = new() { [""] = Study.Waves.First(w => w.Wave == Wave).Cases }; }  // esta ola no tiene la pregunta
        }
        var saved = s.Consent is { } c && c.Variable == by?.Name ? c : null;
        var items = Hideable(s).Where(m => m.Name != by?.Name).ToList();
        // Primero lo que parece dato personal; sin una regla guardada, viene marcado.
        var hidden = (s.Consent?.Hide ?? [.. items.Where(m => m.Personal).Select(m => m.Name)]).ToHashSet();
        HashSet<string> denied = saved is not null ? [.. saved.Values] : by is null ? [] : ["", .. by.Options.Where(o => o.Label.Trim().StartsWith("no", StringComparison.OrdinalIgnoreCase)).Select(o => o.Code)];
        return View("~/Views/Studies/Consent.cshtml", new ConsentPage(s, questions, by, cases, denied, [.. items.OrderByDescending(m => hidden.Contains(m.Name)).ThenByDescending(m => m.Personal)], hidden));
    }

    [HttpPost(""), RequestFormLimits(ValueCountLimit = 20_000)]
    public async Task<IActionResult> Save(string? variable, List<string?>? valores, List<string>? ocultar, CancellationToken ct)
    {
        var s = State;
        var back = $"{Root}?variable={Uri.EscapeDataString(variable ?? "")}";
        var by = Questions(s).FirstOrDefault(q => q.Name == variable);
        if (by is null) { Fail("Elija la pregunta de autorización."); return Back(back); }
        List<string> values = [.. (valores ?? []).Select(v => v is null or "sin-respuesta" ? "" : v).Where(v => v.Length == 0 || by.Options.Any(o => o.Code == v)).Distinct()];
        List<string> hide = [.. Hideable(s).Select(m => m.Name).Where(n => n != by.Name && ocultar?.Contains(n) == true)];
        if (values.Count == 0) { Fail("Marque al menos una respuesta que signifique «no autoriza»."); return Back(back); }
        if (hide.Count == 0) { Fail("Marque al menos una variable para ocultar."); return Back(back); }
        try { await Workflow.Change(Study, x => x.Consent = new(by.Name, values, hide, Shell.User.Name, DateTimeOffset.Now), ct); }
        catch (EngineDataException e) { Fail("No se guardó la regla. " + e.Message); return Back(back); }
        var names = string.Join(", ", hide);
        store.Log(Shell.User.Name, $"Autorización de datos de {Study.Name}: según {by.Name} se ocultan {hide.Count} variables: {(names.Length > 300 ? names[..300] + "…" : names)}");
        Notify($"Regla guardada: en quienes no autorizan se {(hide.Count == 1 ? "oculta una variable" : $"ocultan {hide.Count} variables")}. Genere de nuevo los entregables.");
        return Back(Root);
    }

    [HttpPost("quitar")]
    public async Task<IActionResult> Remove(CancellationToken ct)
    {
        _ = State.Consent ?? throw new ResourceNotFoundException();
        await Workflow.Change(Study, x => x.Consent = null, ct);
        store.Log(Shell.User.Name, $"Quitó la regla de autorización de datos de {Study.Name}");
        Notify("Regla quitada: ninguna variable se oculta.");
        return Back(Root);
    }
}

/// <summary>Cases: registros de esta ola por respuesta; la clave vacía es «sin respuesta».</summary>
public sealed record ConsentPage(StudyState State, List<MappingItem> Questions, MappingItem? By, Dictionary<string, int> Cases, HashSet<string> Denied, List<MappingItem> Items, HashSet<string> Hidden);
