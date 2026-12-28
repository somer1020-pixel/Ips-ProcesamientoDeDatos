using System.Security.Cryptography;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Platform.Domain;
using Platform.Infrastructure;
using Platform.Web.Support;

namespace Platform.Web.Controllers;

/// <summary>Genera entregables y decide si una publicación está permitida.</summary>
public sealed class DeliverableService(PlatformStore store, EngineClient engine)
{
    public async Task Generate(Study study, string wave, string kind, CancellationToken ct)
    {
        // La clave se toma antes: si algo cambia mientras se genera, el archivo nace vencido.
        var key = store.CurrentRunKey(study, wave, kind);
        var (content, media) = await engine.Export(kind, store.PlanQuery(study, wave), ct);
        store.SaveArtifact(study, wave, kind, content, media, Deliverables.Find(kind)!.FileName, key);
    }

    public async Task<List<ConsistencyRow>> Consistency(Study study, string wave, CancellationToken ct)
    {
        var files = new Dictionary<string, byte[]>();
        foreach (var kind in Deliverables.For(study))
            if (kind.Kind != "excel_client" && store.Deliverable(study, wave, kind.Kind).File is { } f) files[kind.Kind] = f.Content;
        return files.Count == 0 || study.Module != StudyModule.CEX ? [] : await engine.Consistency(store.PlanQuery(study, wave), files, ct);
    }

    /// <summary>Los cortes escritos a mano son una regla más: hay que confirmarla antes de publicar.</summary>
    private HashSet<string> OtherScales(Study study)
    {
        var s = store.State(study);
        if (!s.Real) return [];
        var custom = s.Mapping.Where(m => m.Status == MappingStatus.Approved && m.Top.Length > 0).Select(m => m.Concept).ToHashSet();
        HashSet<string> keys = [];
        if (custom.Remove("cex.nps")) keys.Add("nps_other");
        if (custom.Count > 0) keys.Add("net_other");
        return keys;
    }

    public List<string> Obstacles(Study study, string wave, IReadOnlyCollection<string> kinds, List<ConsistencyRow> consistency)
    {
        var list = new List<string>();
        if (!store.Ready(study, wave)) list.Add($"La ola no está lista: falta {string.Join(" y ", store.Blockers(study))}.");
        if (kinds.Count == 0) list.Add("Seleccione al menos un entregable.");
        foreach (var k in kinds)
            if (store.Deliverable(study, wave, k).Status != ReviewStatus.Approved) list.Add($"Falta aprobar: {Deliverables.Find(k)!.Name}.");
        if (study.Module == StudyModule.BHT) list.Add("La comparación entre salidas de BHT corresponde a la fase 6. Sin ella no se publica.");
        foreach (var r in consistency.Where(r => !r.Match)) list.Add($"{r.Name} difiere entre las salidas.");
        var rules = store.RuleSettings.Where(r => r.BlocksPublishing && r.Status == RuleStatus.Unconfirmed && r.Modules.Contains(study.Module.ToString())).Select(r => r.Name).ToList();
        if (OtherScales(study) is { Count: > 0 } other) rules.AddRange(store.RuleSettings.Where(r => other.Contains(r.Key) && r.Status == RuleStatus.Unconfirmed).Select(r => r.Name));
        if (rules.Count > 0) list.Add($"Faltan {rules.Count} reglas por confirmar: {string.Join(", ", rules)}.");
        return list;
    }
}

[Authorize(Roles = Roles.CanDeliver), Route("/estudios/{id}/olas/{ola}/entregables")]
public sealed class DeliverablesController(PlatformStore store, DeliverableService service, EngineClient engine) : PageController
{
    /// <summary>La ola de la ruta o, con ?periodo=, el periodo al que pertenece.</summary>
    private string Code => Period.Code(Wave, Kind_);
    private string Kind_ => Period.Kind(Request.Query["periodo"]);
    private IActionResult Back() => Back($"/estudios/{Study.Id}/olas/{Format.Wave(Wave)}/entregables{(Kind_ == "wave" ? "" : $"?periodo={Kind_}")}");
    private string Kind(string kind) => Deliverables.For(Study).Any(k => k.Kind == kind) ? kind : throw new ResourceNotFoundException();

    [HttpGet("")]
    public async Task<IActionResult> Index(List<string>? sel, CancellationToken ct)
    {
        var chosen = sel is { Count: > 0 } ? [.. Deliverables.ForClient(Study).Select(k => k.Kind).Where(sel.Contains)] : Deliverables.ForClient(Study).Select(k => k.Kind).ToList();
        var consistency = await service.Consistency(Study, Code, ct);
        return View("~/Views/Studies/Deliverables.cshtml", new DeliverablesPage(store.State(Study), chosen, consistency, service.Obstacles(Study, Code, chosen, consistency), store.PublicationsOf(Study.Id),
            new FilterBar(Study.Waves.Select(w => w.Wave).Reverse().ToList(), Wave, Kind_, [], [], Study.LastWave!, store.PeriodOf(Study, Code))));
    }

    /// <summary>Cambio de ola desde el selector.</summary>
    [HttpGet("/estudios/{id}/ir-a-entregables")]
    public IActionResult Go(string id, [FromQuery(Name = "ola")] string wave, string? periodo) =>
        Study.Waves.Any(w => Format.Wave(w.Wave) == wave) ? Back($"/estudios/{Study.Id}/olas/{wave}/entregables{(Period.Kind(periodo) is var k and not "wave" ? $"?periodo={k}" : "")}") : throw new ResourceNotFoundException();

    [HttpPost("generar")]
    public async Task<IActionResult> Generate(string? tipo, CancellationToken ct)
    {
        if (!store.Ready(Study, Code)) { Fail($"La ola no está lista: falta {string.Join(" y ", store.Blockers(Study))}."); return Back(); }
        var kinds = tipo is null ? Deliverables.For(Study).Select(k => k.Kind) : [Kind(tipo)];
        foreach (var k in kinds) await service.Generate(Study, Code, k, ct);
        store.Log(Shell.User.Name, $"Generó {(tipo is null ? "todos los entregables" : Deliverables.Find(tipo)!.Name)}, {Period.The(Code)[3..]}");
        Notify("Generado con las versiones vigentes. Queda en borrador hasta su revisión.");
        return Back();
    }

    [HttpPost("revision")]
    public IActionResult Review(string tipo, ReviewStatus estado)
    {
        if (Deliverables.ForClient(Study).All(k => k.Kind != tipo)) throw new ResourceNotFoundException();
        if (store.Deliverable(Study, Code, tipo).File is null || estado is not (ReviewStatus.InReview or ReviewStatus.Approved)) { Fail("Genere el entregable antes de revisarlo."); return Back(); }
        lock (store.State(Study).Sync) store.State(Study).Reviews[StudyState.ReviewKey(Code, tipo)] = estado;
        store.Log(Shell.User.Name, $"{(estado == ReviewStatus.Approved ? "Aprobó" : "Envió a revisión")} {Deliverables.Find(tipo)!.Name}, {Period.The(Code)[3..]}");
        return Back();
    }

    [HttpGet("archivo/{tipo}")]
    public IActionResult Open(string tipo)
    {
        var file = store.Deliverable(Study, Code, Kind(tipo)).File ?? throw new ResourceNotFoundException();
        if (Deliverables.Find(tipo)!.Internal) store.Log(Shell.User.Name, $"Descargó {Deliverables.Find(tipo)!.Name} de {Study.Name}, {Period.The(Code)[3..]}");
        return File(file.Content, file.MediaType, $"{Period.Slug(Code)}_{file.FileName}");
    }

    [HttpPost("publicar")]
    public async Task<IActionResult> Publish(List<string> sel, bool verbatims, bool baseCliente, int horas, CancellationToken ct)
    {
        var kinds = Deliverables.ForClient(Study).Select(k => k.Kind).Where(sel.Contains).ToList();
        var obstacles = service.Obstacles(Study, Code, kinds, await service.Consistency(Study, Code, ct));
        if (obstacles.Count > 0) { Fail("No se publicó. " + string.Join(" ", obstacles)); return Back(); }
        if (!baseCliente) kinds.Remove("excel_client");
        if (kinds.Count == 0) { Fail("No queda ningún entregable: permita descargar la base cliente o elija otro."); return Back(); }
        var quotes = verbatims && store.State(Study).HasText ? (await AnalysisController.Quotes(store.State(Study), engine, Study.DatasetKey!, store.PeriodOf(Study, Code).Waves, ct)).Quotes.Select(q => q.Text).Take(3).ToList() : [];
        store.AddPublication(Study, Code, Shell.User.Name, DateTimeOffset.Now, kinds, verbatims, TimeSpan.FromHours(horas is 1 or 24 or 168 ? horas : 24), quotes);
        store.Log(Shell.User.Name, $"Publicó {Period.The(Code)} para {Study.ClientName}");
        Notify(Kind_ == "wave" ? $"Ola {Format.Wave(Wave)} publicada para {Study.ClientName}." : $"Se publicó {Period.The(Code)} para {Study.ClientName}.");
        return Back();
    }

    [HttpPost("despublicar")]
    public IActionResult Unpublish(string publicacion)
    {
        var p = store.PublicationsOf(Study.Id).FirstOrDefault(x => x.Id == publicacion) ?? throw new ResourceNotFoundException();
        store.Unpublish(p.Id);
        store.Log(Shell.User.Name, $"Despublicó {Period.The(p.Wave)} de {Study.ClientName}");
        Notify($"{Period.Title(p.Wave)}: ya no está visible para el cliente.");
        return Back();
    }
}

public sealed record DeliverablesPage(StudyState State, List<string> Chosen, List<ConsistencyRow> Consistency, List<string> Obstacles, IReadOnlyList<Publication> Publications, FilterBar Bar);

[Authorize(Roles = Roles.Client)]
public sealed class PortalController(PlatformStore store, EngineClient engine) : PageController
{
    private (Study Study, Publication Publication) Find(string id) => store.FindPublication(Shell.User, id) ?? throw new ResourceNotFoundException();

    [HttpGet("/portal")]
    public async Task<IActionResult> Index(string? publicacion, CancellationToken ct)
    {
        var all = store.PublishedFor(Shell.User);
        if (all.Count == 0) return View("Empty");
        var current = publicacion is null ? all[0] : Find(publicacion);
        var others = all.Where(p => p.Publication.Id != current.Publication.Id).ToList();
        var data = await engine.Cex((EngineQuery)current.Publication.Snapshot, ct);
        var history = await Task.WhenAll(others.Select(async o => (o.Study, o.Publication, Data: await engine.Cex((EngineQuery)o.Publication.Snapshot, ct))));
        return View(new PortalPage(current.Study, current.Publication, data, [.. history]));
    }

    [HttpGet("/portal/{publicacion}/dashboard")]
    public async Task<IActionResult> Dashboard(string publicacion, string? canal, string? zona, CancellationToken ct)
    {
        var (study, p) = Find(publicacion);
        var catalog = await engine.Questions(((EngineQuery)p.Snapshot).Study, ct);
        var filters = AnalysisController.Filters(catalog, ("channel", canal), ("zone", zona));
        return View(new PortalDashboardPage(study, p, await engine.Cex((EngineQuery)p.Snapshot with { Filters = filters }, ct), filters.GetValueOrDefault("channel", "Todos"), filters.GetValueOrDefault("zone", "Todas")));
    }

    [HttpPost("/portal/{publicacion}/descargas/{tipo}")]
    public IActionResult CreateLink(string publicacion, string tipo)
    {
        var (_, p) = Find(publicacion);
        if (!p.Files.ContainsKey(tipo)) throw new ResourceNotFoundException();
        return Redirect($"/descargas/{store.CreateLink(p, tipo, Shell.User)}");
    }

    /// <summary>La descarga pasa por la aplicación: comprueba persona, vencimiento y que siga publicada.</summary>
    [HttpGet("/descargas/{token}")]
    public async Task<IActionResult> Download(string token, CancellationToken ct)
    {
        if (store.ResolveLink(token, Shell.User) is not { } link) throw new ResourceNotFoundException();
        var (study, p) = Find(link.PublicationId);
        if (!p.Files.TryGetValue(link.Kind, out var file)) throw new ResourceNotFoundException();
        var kind = Deliverables.Find(link.Kind)!;
        if (file is null) // las publicaciones de ejemplo se generan en la primera descarga
        {
            var (content, media) = await engine.Export(link.Kind, (EngineQuery)p.Snapshot, ct);
            file = new Artifact(link.Kind, content, media, kind.FileName, Convert.ToHexStringLower(SHA256.HashData(content)), DateTimeOffset.Now, "");
            store.ReplaceFile(p, link.Kind, file);
        }
        store.Log(Shell.User.Name, $"Descargó {kind.Name}, {Period.The(p.Wave)[3..]}");
        return File(file.Content, file.MediaType, $"{Period.Slug(p.Wave)}_{file.FileName}");
    }
}

public sealed record PortalPage(Study Study, Publication Publication, CexDashboard Data, List<(Study Study, Publication Publication, CexDashboard Data)> Others);
public sealed record PortalDashboardPage(Study Study, Publication Publication, CexDashboard Data, string Channel, string Zone);
