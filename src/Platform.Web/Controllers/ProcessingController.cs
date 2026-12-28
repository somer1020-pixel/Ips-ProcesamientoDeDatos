using System.Security.Cryptography;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Platform.Domain;
using Platform.Infrastructure;
using Platform.Web.Support;

namespace Platform.Web.Controllers;

/// <summary>Carga, mapeo, cambios, ponderación y preguntas abiertas.</summary>
[Authorize(Roles = Roles.CanProcess), Route("/estudios/{id}/olas/{ola}")]
public sealed class ProcessingController(PlatformStore store, EngineClient engine, IServiceProvider services) : PageController
{
    private const long MaxUpload = 200_000_000;
    private StudyState State => store.State(Study);
    private string Url_(string page) => $"/estudios/{Study.Id}/olas/{Format.Wave(Wave)}/{page}";
    private StudyWorkflow Workflow => services.GetService<StudyWorkflow>() ?? throw new ResourceNotFoundException();
    private bool IsLast => Wave == Study.LastWave;

    // --- 02 Carga ---
    [HttpGet("carga")]
    public async Task<IActionResult> Upload(string? formato, CancellationToken ct)
    {
        var s = State;
        if (s.Real) return View("~/Views/Studies/UploadReal.cshtml", new UploadRealPage(await engine.Validation(Study.DatasetKey!, Wave, false, ct), s.File(Wave)!, s));
        var report = await engine.Validation(Study.DatasetKey!, Wave, s.DuplicatesResolved, ct);
        return View("~/Views/Studies/Upload.cshtml", new UploadPage(report, s.Upload, s.DataVersion, formato ?? (Study.Source == "SPSS" ? "spss" : "mdd")));
    }

    // Carga de casos reales: la ola puede no existir todavía, por eso no va en la ruta.
    [HttpGet("/estudios/{id}/nueva-ola")]
    public IActionResult NewWave(string? ola) => Workflow is not null ? View("~/Views/Studies/NewWave.cshtml", new NewWavePage(ola ?? "", State.Waiting)) : throw new ResourceNotFoundException();

    [HttpPost("/estudios/{id}/nueva-ola"), RequestSizeLimit(MaxUpload), RequestFormLimits(MultipartBodyLengthLimit = MaxUpload)]
    public async Task<IActionResult> NewWave(string? mes, List<IFormFile> archivo, bool reemplazar, CancellationToken ct)
    {
        var form = $"/estudios/{Study.Id}/nueva-ola";
        string? wave;
        try { wave = Month(mes); }
        catch (EngineDataException e) { Fail(e.Message); return Back(form); }
        if (wave is not null) form += $"?ola={Format.Wave(wave)}";
        if (await FileProblem(archivo, ct) is { } problem) { Fail(problem); return Back(form); }
        try
        {
            // El MDD va antes que el DDF: la huella del par no depende del orden en que se eligieron.
            OriginalFile[] files = [.. archivo.Select(f => new OriginalFile(Path.GetFileName(f.FileName), f.OpenReadStream)).OrderByDescending(f => f.Extension, StringComparer.Ordinal)];
            var result = await Workflow.Upload(Study, wave, files, reemplazar, Shell.User, ct);
            Notify(result.Message);
            if (result.Choose is { } file) return Back(Choose(file));
        }
        catch (EngineDataException e) { Fail("No se cargó el archivo. " + e.Message); return Back(form); }
        return Back($"/estudios/{Study.Id}/olas/{Format.Wave(wave!)}/{(State.PendingMappings > 0 ? "mapeo" : "carga")}");
    }

    private string Choose(string file) => $"/estudios/{Study.Id}/archivos/{file}/olas";
    private WaveFile Source(string file) => (State.Real ? State.Source(file) : null) ?? throw new ResourceNotFoundException();

    private static string? Month(string? text) => string.IsNullOrWhiteSpace(text) ? null
        : DateTime.TryParseExact(text.Trim(), "yyyy-MM", null, System.Globalization.DateTimeStyles.None, out var m) && m.Year is >= 2000 and <= 2099 ? text.Trim().Replace("-", "") : throw new EngineDataException($"«{text}» no es un mes. Escríbalo así: 2026-11.");

    [HttpGet("separar")]
    public IActionResult Split() => State.Real ? Back(Choose(State.File(Wave)!.FileId)) : throw new ResourceNotFoundException();

    /// <summary>De un archivo que acumula varias olas se elige cuál procesar, por una variable o por fecha de inicio y de término. Primero se muestra, después se aplica.</summary>
    [HttpGet("/estudios/{id}/archivos/{archivo}/olas")]
    public async Task<IActionResult> ChooseWaves(string archivo, string? modo, string? variable, DateOnly? desde, DateOnly? hasta, string? agrupar, CancellationToken ct)
    {
        var file = Source(archivo);
        var q = new SplitQuery(string.IsNullOrEmpty(variable) ? null : variable, modo == "fecha", State.Removed(archivo)) { First = desde, Last = hasta, Single = agrupar == "una" };
        if (modo is null && file.Select is { } now)
        {
            q = q with { Variable = now.Variable, Date = now.Date };
            // Las olas por fecha ya aplicadas se muestran como quedaron.
            if (now.First is not null) q = q with { Ranges = [.. State.Files.Where(f => f.FileId == archivo && f.Select is { First: not null, Last: not null } x && x.Variable == now.Variable).Select(f => new DateRange(f.Select!.First!.Value, f.Select.Last!.Value, f.Wave))] };
        }
        return await SplitView(file, q, null, null, modo is null && file.Select is null, ct);
    }

    private async Task<IActionResult> SplitView(WaveFile file, SplitQuery q, HashSet<int>? marked, string? error, bool guess, CancellationToken ct)
    {
        SplitPreview preview;
        try
        {
            preview = await engine.Split(Study.Id, file.FileId, q, ct);
            // Sin una variable que claramente sea la ola, se empieza por la fecha.
            if (guess && preview.ByDate.Count > 0 && preview.ByValue.FirstOrDefault() is not { Suggested: true }) preview = await engine.Split(Study.Id, file.FileId, q with { Date = true }, ct);
        }
        catch (EngineDataException e)
        {
            error ??= e.Message;
            q = new SplitQuery(null, q.Date, q.Drop);
            preview = await engine.Split(Study.Id, file.FileId, q, ct);
        }
        // Una ola que usa este archivo completo es la que se está separando: todavía no cuenta como histórico.
        var history = State.Files.Where(f => f.FileId != file.FileId || f.Select is not null).ToDictionary(f => f.Wave, f => f.FileId == file.FileId);
        // Se propone la ola más reciente que falta. La persona decide.
        var newest = preview.Groups.Select(g => g.Wave).Where(w => w is not null && !history.ContainsKey(w)).Max();
        marked ??= [.. preview.Groups.Index().Where(g => newest is not null && g.Item.Wave == newest).Select(g => g.Index)];
        return View("~/Views/Studies/Split.cshtml", new SplitPage(preview, file, history, error, q, marked, State.Waiting.Any(f => f.FileId == file.FileId)));
    }

    [HttpPost("/estudios/{id}/archivos/{archivo}/olas"), RequestFormLimits(ValueCountLimit = 2048)]
    public async Task<IActionResult> AddWaves(string archivo, string? accion, string? modo, string? variable, List<int>? procesar, List<string?>? valor, List<string?>? inicio, List<string?>? termino, List<string?>? mes, bool reemplazar, CancellationToken ct)
    {
        var file = Source(archivo);
        var date = modo == "fecha";
        HashSet<int> marked = [.. procesar ?? []];
        List<DateRange> ranges = [];
        static DateOnly Day(string? text) => DateOnly.TryParseExact(text?.Trim(), "yyyy-MM-dd", out var d) ? d : throw new EngineDataException("Complete la fecha de inicio y la de término de cada ola.");
        var chosen = new Dictionary<string, WaveSelection?>();
        try
        {
            if (accion == "todo") chosen[Month(mes?.FirstOrDefault()) ?? throw new EngineDataException("Escriba el mes de la ola.")] = null;
            else if (string.IsNullOrEmpty(variable)) throw new EngineDataException("Elija qué define la ola.");
            else if (date)
            {
                ranges = [.. (inicio ?? []).Zip(termino ?? [], mes ?? []).Select(x => new DateRange(Day(x.First), Day(x.Second), Month(x.Third)))];
                if (accion != "aplicar")
                {
                    if (accion == "agregar")
                    {
                        var start = ranges.Count > 0 ? ranges.Max(r => r.Last).AddDays(1) : DateOnly.FromDateTime(DateTime.Today);
                        var month = Enumerable.Range(0, 1200).Select(i => start.AddMonths(i).ToString("yyyyMM", System.Globalization.CultureInfo.InvariantCulture)).First(m => ranges.All(r => r.Wave != m));
                        marked.Add(ranges.Count);
                        ranges.Add(new DateRange(start, start.AddMonths(1).AddDays(-1), month));
                    }
                    return await SplitView(file, new SplitQuery(variable, true, State.Removed(archivo)) { Ranges = ranges }, marked, null, false, ct);
                }
                foreach (var (_, r) in ranges.Index().Where(r => marked.Contains(r.Index)))
                {
                    if (r.Wave is null) throw new EngineDataException("Escriba el mes de cada ola que marcó.");
                    if (!chosen.TryAdd(r.Wave, new WaveSelection(variable, true, [], r.First, r.Last))) throw new EngineDataException($"La ola {Format.Wave(r.Wave)} está dos veces. Use un mes distinto en cada fila.");
                }
            }
            else
                foreach (var (_, (value, text)) in (valor ?? []).Zip(mes ?? []).Index().Where(r => marked.Contains(r.Index)))
                {
                    var key = Month(text) ?? throw new EngineDataException("Escriba el mes de cada ola que marcó.");
                    if (!chosen.TryGetValue(key, out var x)) chosen[key] = x = new WaveSelection(variable, false, []);
                    x!.Values.Add(value ?? "");
                }
            if (chosen.Count == 0) throw new EngineDataException("Marque la ola que quiere procesar.");
            Notify(await Workflow.AddWaves(Study, archivo, chosen, reemplazar, Shell.User, ct));
        }
        catch (EngineDataException e)
        {
            // Las fechas escritas no se pierden.
            if (date && ranges.Count > 0) return await SplitView(file, new SplitQuery(variable, true, State.Removed(archivo)) { Ranges = ranges }, marked, "No se procesó ninguna ola. " + e.Message, false, ct);
            Fail("No se procesó ninguna ola. " + e.Message);
            return Back(modo is null ? Choose(archivo) : $"{Choose(archivo)}?modo={(date ? "fecha" : "variable")}&variable={Uri.EscapeDataString(variable ?? "")}");
        }
        var last = chosen.Keys.Where(k => State.File(k)?.FileId == archivo).Max()!;
        return Back($"/estudios/{Study.Id}/olas/{Format.Wave(last)}/{(State.PendingMappings > 0 ? "mapeo" : "carga")}");
    }

    [HttpPost("/estudios/{id}/archivos/{archivo}/descartar")]
    public async Task<IActionResult> Discard(string archivo, CancellationToken ct)
    {
        Source(archivo);
        try { await Workflow.Discard(Study, archivo, Shell.User, ct); Notify("Archivo descartado. El histórico no cambió."); }
        catch (EngineDataException e) { Fail(e.Message); }
        return Back($"/estudios/{Study.Id}/nueva-ola");
    }

    [HttpPost("carga/releer")]
    public async Task<IActionResult> Reread(CancellationToken ct)
    {
        if (!State.Real) throw new ResourceNotFoundException();
        try { Notify(await Workflow.Reread(Study, Shell.User, ct)); }
        catch (EngineDataException e) { Fail("No se volvió a leer el archivo. " + e.Message); }
        return Back(Url_("mapeo"));
    }

    [HttpPost("carga/quitar")]
    public async Task<IActionResult> RemoveWave(CancellationToken ct)
    {
        if (store.PublicationsOf(Study.Id).Any(p => Period.Contains(p.Wave, Wave))) { Fail("La ola está publicada, sola o dentro de un periodo. Despublíquela antes de quitarla."); return Back(Url_("carga")); }
        await Workflow.RemoveWave(Study, Wave, ct);
        store.Log(Shell.User.Name, $"Quitó la ola {Format.Wave(Wave)} de {Study.Name}. El original se conserva");
        Notify($"La ola {Format.Wave(Wave)} ya no forma parte del estudio.");
        return Back(State.Files.Count == 0 ? $"/estudios/{Study.Id}/nueva-ola" : "/estudios");
    }

    [HttpPost("carga"), RequestSizeLimit(MaxUpload), RequestFormLimits(MultipartBodyLengthLimit = MaxUpload)]
    public async Task<IActionResult> Upload(List<IFormFile> archivos, CancellationToken ct)
    {
        if (State.Real) throw new ResourceNotFoundException();
        if (await FileProblem(archivos, ct) is { } problem) { Fail(problem); return Back(Url_("carga")); }
        using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        foreach (var file in archivos.OrderBy(f => f.FileName, StringComparer.OrdinalIgnoreCase))
        {
            await using var stream = file.OpenReadStream();
            hash.AppendData(await SHA256.HashDataAsync(stream, ct));
        }
        var digest = Convert.ToHexStringLower(hash.GetHashAndReset());
        lock (State.Sync)
        {
            if (!State.Hashes.Add(digest))
            {
                Fail("Este archivo ya se cargó en el estudio: su huella es idéntica.");
                return Back(Url_("carga"));
            }
            State.Upload = new UploadInfo(string.Join(" + ", archivos.Select(f => Path.GetFileName(f.FileName))), archivos.Sum(f => f.Length), digest, DateTimeOffset.Now, Shell.User.Name,
                "Recibido y comprobado. En esta versión no se guarda ni se leen sus casos: el informe usa la ola sintética.");
        }
        store.Log(Shell.User.Name, $"Comprobó el archivo {State.Upload.FileName}");
        Notify("Archivo recibido. Se calculó su huella; la lectura de casos se habilita en la fase 1.");
        return Back(Url_("carga"));
    }

    /// <summary>Un .sav o .zsav, o un .mdd con su .ddf o .dzf del mismo nombre. Se comprueba el contenido, no solo la extensión.</summary>
    private static async Task<string?> FileProblem(List<IFormFile> files, CancellationToken ct)
    {
        string[] kinds = [.. files.Select(f => Path.GetExtension(f.FileName).ToLowerInvariant()).Order()];
        if (kinds is [".mdd"] or [".ddf"] or [".dzf"]) return $"Falta el archivo {(kinds[0] == ".mdd" ? "DDF" : "MDD")}. Elija los dos archivos a la vez: manteniendo Ctrl, haga clic en cada uno.";
        if (kinds is not ([".sav"] or [".zsav"] or [".ddf", ".mdd"] or [".dzf", ".mdd"])) return "Suba un archivo .sav o .zsav, o el par MDD y DDF juntos.";
        if (files.Count == 2 && !Path.GetFileNameWithoutExtension(files[0].FileName).Equals(Path.GetFileNameWithoutExtension(files[1].FileName), StringComparison.OrdinalIgnoreCase))
            return "El MDD y el DDF tienen nombres distintos. Suba el par del mismo estudio.";
        foreach (var file in files)
        {
            if (file.Length == 0) return $"El archivo {Path.GetFileName(file.FileName)} está vacío.";
            var head = new byte[16];
            await using var stream = file.OpenReadStream();
            var read = System.Text.Encoding.ASCII.GetString(head, 0, await stream.ReadAtLeastAsync(head, head.Length, false, ct));
            var valid = Path.GetExtension(file.FileName).ToLowerInvariant() switch { ".ddf" => read == "SQLite format 3\0", ".dzf" => read.StartsWith("PK"), ".mdd" => true, _ => read.StartsWith("$FL2") || read.StartsWith("$FL3") };
            if (!valid && Path.GetExtension(file.FileName).Equals(".dzf", StringComparison.OrdinalIgnoreCase))
                return "El archivo DZF no se puede descomprimir. Ábralo en Dimensions: junto a él aparece el .ddf, que sí se puede cargar.";
            if (!valid) return $"El archivo {Path.GetFileName(file.FileName)} no se puede leer como {(files.Count == 2 ? "DDF de Dimensions" : "SPSS")}.";
        }
        return null;
    }

    [HttpPost("carga/duplicados")]
    public async Task<IActionResult> ResolveDuplicates(CancellationToken ct)
    {
        var s = State;
        if (s.Real)
        {
            await Workflow.Change(Study, x => x.Files = [.. x.Files.Select(f => f.Wave == Wave ? f with { KeepFirst = true } : f)], ct);
            store.Log(Shell.User.Name, $"Resolvió ID duplicados, ola {Format.Wave(Wave)}: conserva el primer registro");
            Notify($"Duplicados resueltos. Datos v{State.DataVersion}.");
            return Back(Url_("carga"));
        }
        if (IsLast && s is { HasDuplicates: true, DuplicatesResolved: false })
        {
            s.DuplicatesResolved = true;
            s.DataVersion++;
            store.Log(Shell.User.Name, $"Resolvió ID duplicados, ola {Format.Wave(Wave)}: conserva el primer registro");
            Notify($"Duplicados resueltos. Datos v{s.DataVersion}.");
        }
        return Back(Url_("carga"));
    }

    [HttpGet("carga/informe")]
    public async Task<IActionResult> Report(CancellationToken ct)
    {
        var r = await engine.Validation(Study.DatasetKey!, Wave, State.DuplicatesResolved, ct);
        static string Cell(string s) => $"\"{s.Replace("\"", "\"\"")}\"";
        var text = "Control;Resultado;Efecto;Lista completa\r\n" + string.Concat(r.Checks.Select(c => $"{Cell(c.Name)};{Cell(c.Result)};{(c.Severity == "blocking" ? "Bloquea" : c.Severity == "warning" ? "Advertencia" : "Correcto")};{Cell(string.Join(", ", c.Items ?? []))}\r\n"));
        return File([.. System.Text.Encoding.UTF8.Preamble, .. System.Text.Encoding.UTF8.GetBytes(text)], "text/csv; charset=utf-8", $"validacion_{Format.Wave(Wave)}.csv");
    }

    // --- 03 Mapeo ---
    [HttpGet("mapeo")]
    public IActionResult Mapping(string? buscar, MappingStatus? estado, string? variable)
    {
        var s = State;
        var text = (buscar ?? "").Trim();
        var rows = s.Mapping.Where(m => estado is null || m.Status == estado).Where(m => text.Length == 0 || $"{m.Name} {m.Label} {m.Concept}".Contains(text, StringComparison.CurrentCultureIgnoreCase)).ToList();
        var selected = rows.FirstOrDefault(m => m.Name == variable) ?? rows.FirstOrDefault(m => m.Status == MappingStatus.Suggested) ?? rows.FirstOrDefault();
        return View(s.Real ? "~/Views/Studies/MappingReal.cshtml" : "~/Views/Studies/Mapping.cshtml", new MappingPage(s, rows, selected, text, estado));
    }

    [HttpPost("mapeo/{variable}")]
    public IActionResult Decide(string variable, string decision, string? concepto, string? escala, string? direccion, string? filtro, string? @base, string? estado, string? buscar)
    {
        if (State.Real) throw new ResourceNotFoundException();
        var s = State;
        lock (s.Sync)
        {
            var i = s.Mapping.FindIndex(m => m.Name == variable);
            if (i < 0) throw new ResourceNotFoundException();
            var approve = decision == "aprobar";
            var concept = string.IsNullOrEmpty(concepto) ? null : concepto;
            if (concept is not null && !s.Concepts.ContainsKey(concept)) throw new ResourceNotFoundException();
            var item = s.Mapping[i];
            s.Mapping[i] = item with
            {
                Concept = approve ? concept : item.Concept, Scale = escala ?? item.Scale, Direction = direccion ?? item.Direction,
                Filter = (filtro ?? "")[..Math.Min(200, filtro?.Length ?? 0)], Base = @base ?? item.Base,
                Status = !approve ? MappingStatus.Rejected : concept is null ? MappingStatus.Unmapped : MappingStatus.Approved,
            };
            s.MappingVersion++;
            store.Log(Shell.User.Name, $"{(approve ? "Aprobó" : "Rechazó")} la asociación de {variable}");
            Notify($"{variable}: {(approve ? "asociación aprobada" : "asociación rechazada")}. Mapeo v{s.MappingVersion}.");
        }
        return RedirectToAction(nameof(Mapping), new { id = Study.Id, ola = Format.Wave(Wave), estado, buscar });
    }

    /// <summary>Mapeo de un estudio real. El motor comprueba la asociación con todos los casos antes de aceptarla.</summary>
    [HttpPost("mapeo-real")]
    public async Task<IActionResult> DecideReal(string variable, string decision, string? concepto, string? nombre, string? escala, string? favorables, string? desfavorables, string? especiales, bool invertida,
        string? estado, string? buscar, CancellationToken ct)
    {
        var target = State.Mapping.FirstOrDefault(m => m.Name == variable && !m.Personal) ?? throw new ResourceNotFoundException();
        var concept = string.IsNullOrEmpty(concepto) ? null : concepto;
        if (concept is not null && !State.Concepts.ContainsKey(concept)) throw new ResourceNotFoundException();
        static string Clean(string? x, int max) => (x ?? "").Trim() is var t && t.Length > max ? t[..max] : t;
        var list = target.Status == MappingStatus.Suggested && target.Concept == "cex.attribute" && decision == "bateria"
            ? State.Mapping.Where(m => m.Status == MappingStatus.Suggested && m.Concept == target.Concept && m.Battery == target.Battery && m.Scale == target.Scale).Select(m => m.Name).ToHashSet() : [variable];
        var error = false;
        try
        {
            await Workflow.Change(Study, s =>
            {
                s.Mapping = [.. s.Mapping.Select(m => !list.Contains(m.Name) ? m : decision == "excluir" ? m with { Status = MappingStatus.Rejected } : m with
                {
                    Concept = concept, Status = concept is null ? MappingStatus.Unmapped : MappingStatus.Approved, Alias = m.Name == variable ? Clean(nombre, 80) is { Length: > 0 } a ? a : m.Label : m.Alias,
                    Scale = Clean(escala, 10) is { Length: > 0 } e ? e : null, Top = Clean(favorables, 10), Bottom = Clean(desfavorables, 10), Special = m.Name == variable ? Clean(especiales, 80) : m.Special,
                    Direction = invertida ? MappingItem.Reversed : "Valor alto = más favorable",
                })];
            }, ct);
            var what = decision == "excluir" ? "Excluyó" : concept is null ? "Dejó como variable propia" : "Aprobó la asociación de";
            store.Log(Shell.User.Name, $"{what} {(list.Count == 1 ? variable : $"{list.Count} atributos de {target.Battery}")}, {Study.Name}");
            Notify($"{(list.Count == 1 ? variable : $"{list.Count} atributos")}: {(decision == "excluir" ? "fuera del cálculo y de las salidas" : concept is null ? "variable propia" : "asociación aprobada")}. Mapeo v{State.MappingVersion}.");
        }
        catch (EngineDataException e) { Fail(e.Message); error = true; }
        return RedirectToAction(nameof(Mapping), new { id = Study.Id, ola = Format.Wave(Wave), estado, buscar, variable = error ? variable : null });
    }

    [HttpPost("mapeo/aprobar-sugeridas")]
    public async Task<IActionResult> ApproveSuggested(CancellationToken ct)
    {
        var s = State;
        if (s.Real)
        {
            var count = s.Mapping.Count(High);
            if (count == 0) { Fail("No hay sugerencias con 90% o más."); return Back(Url_("mapeo")); }
            try
            {
                await Workflow.Change(Study, x => x.Mapping = [.. x.Mapping.Select(m => High(m) ? m with { Status = MappingStatus.Approved } : m)], ct);
                store.Log(Shell.User.Name, $"Aprobó {count} asociaciones con 90% o más, {Study.Name}");
                Notify($"{count} asociaciones aprobadas. Mapeo v{State.MappingVersion}.");
            }
            catch (EngineDataException e) { Fail("Apruebe una por una. " + e.Message); }
            return Back(Url_("mapeo"));
        }
        lock (s.Sync)
        {
            var count = s.Mapping.Count(High);
            if (count == 0) Fail("No hay sugerencias con 90% o más.");
            else
            {
                s.Mapping = [.. s.Mapping.Select(m => High(m) ? m with { Status = MappingStatus.Approved } : m)];
                s.MappingVersion++;
                store.Log(Shell.User.Name, $"Aprobó {count} asociaciones con 90% o más");
                Notify($"{count} asociaciones aprobadas. Mapeo v{s.MappingVersion}.");
            }
        }
        return Back(Url_("mapeo"));
        static bool High(MappingItem m) => m is { Status: MappingStatus.Suggested, Confidence: >= 90 };
    }

    // --- 04 Cambios entre olas ---
    [HttpGet("cambios")]
    public async Task<IActionResult> Changes(CancellationToken ct)
    {
        var changes = await engine.Changes(Study.DatasetKey!, ct);
        ScaleSeries? series = null;
        if (!State.Real && changes.Changes.FirstOrDefault(c => c.Kind == "scale_changed") is { } scale)
            series = await engine.Series(Study.DatasetKey!, State.Resolutions.TryGetValue(scale.Key, out var r) && r.Value == Resolution.Equivalent, ct);
        return View("~/Views/Studies/Changes.cshtml", new ChangesPage(State, changes, series));
    }

    [HttpPost("cambios")]
    public IActionResult Resolve(int cambio, Resolution resolucion)
    {
        var s = State;
        lock (s.Sync)
        {
            if (cambio < 0 || cambio >= s.ChangeKeys.Count || !Enum.IsDefined(resolucion)) throw new ResourceNotFoundException();
            if (s.ChangesApplied) Fail("Los cambios ya se aplicaron.");
            else
            {
                var key = s.ChangeKeys[cambio];
                if (s.Resolutions.TryGetValue(key, out var old) && old.Value == resolucion) s.Resolutions.Remove(key);
                else s.Resolutions[key] = new(resolucion, Shell.User.Name);
            }
        }
        return Back(Url_("cambios"));
    }

    [HttpPost("cambios/aplicar")]
    public async Task<IActionResult> ApplyChanges(CancellationToken ct)
    {
        var s = State;
        if (s.Real)
        {
            var count = s.ChangeKeys.Count;
            try { await Workflow.ApplyChanges(Study, ct); }
            catch (EngineDataException e) { Fail(e.Message); return Back(Url_("cambios")); }
            store.Log(Shell.User.Name, $"Aplicó {(count == 1 ? "un cambio" : $"{count} cambios")} de cuestionario, ola {Format.Wave(Study.LastWave!)}");
            if (State.ChangesApplied) Notify("Cambios aplicados.");
            return Back(Url_(State.ChangesApplied ? "ponderacion" : "cambios"));
        }
        lock (s.Sync)
        {
            if (s.ChangesApplied) return Back(Url_("cambios"));
            if (s.PendingChanges > 0)
            {
                Fail($"Faltan {s.PendingChanges} cambios por resolver.");
                return Back(Url_("cambios"));
            }
            s.ChangesApplied = true;
            s.MappingVersion++;
        }
        store.Log(Shell.User.Name, $"Aplicó {s.ChangeKeys.Count} cambios de cuestionario, ola {Format.Wave(Wave)}");
        Notify("Cambios aplicados. La ola ya se puede calcular.");
        return Back(Url_("ponderacion"));
    }

    [HttpGet("cambios/exportar")]
    public async Task<IActionResult> ExportChanges(CancellationToken ct)
    {
        static string Cell(string s) => $"\"{s.Replace("\"", "\"\"")}\"";
        var c = await engine.Changes(Study.DatasetKey!, ct);
        var text = "Tipo;Antes;Ahora;Resolución\r\n" + string.Concat(c.Changes.Select(x =>
            $"{Cell(x.Title)};{Cell(x.Before)};{Cell(x.Now)};{(State.Resolutions.TryGetValue(x.Key, out var r) ? Ui.Text(r.Value) : "Sin resolver")}\r\n"));
        return File([.. System.Text.Encoding.UTF8.Preamble, .. System.Text.Encoding.UTF8.GetBytes(text)], "text/csv; charset=utf-8", $"cambios_{Format.Wave(Wave)}.csv");
    }

    // --- 05 Ponderación ---
    [HttpGet("ponderacion")]
    public async Task<IActionResult> Weighting(string? metodo, string? minimo, string? maximo, string? iteraciones, string? convergencia, List<string>? cat, List<string?>? meta, CancellationToken ct)
    {
        var (choice, error) = ReadChoice(metodo, minimo, maximo, iteraciones, convergencia, cat, meta);
        WeightReport? report = null;
        var info = store.PeriodOf(Study, Code);
        if (!CanWeigh) error = $"La ola {Format.Wave(Wave)} todavía no se puede calcular: resuelva lo pendiente antes de ponderar un periodo que termina en ella.";
        if (error is null)
            try { report = await engine.Weight(store.WeightQuery(Study, Code), choice, ct); }
            catch (EngineDataException e) { error = e.Message; }
        var options = await engine.WeightOptions(Study.DatasetKey!, info.Kind == "wave" || info.Waves.Count == 0 ? [Wave] : info.Waves, ct);
        var bar = new FilterBar(Study.Waves.Select(w => w.Wave).Reverse().ToList(), Wave, info.Kind, [], [], Study.LastWave!, info);
        return View("~/Views/Studies/Weighting.cshtml", new WeightingPage(State, report, choice, Same(choice, Current()), error, options, bar));
    }

    [HttpPost("ponderacion")]
    public async Task<IActionResult> UseWeight(string? metodo, string? minimo, string? maximo, string? iteraciones, string? convergencia, List<string>? cat, List<string?>? meta, CancellationToken ct)
    {
        var (choice, error) = ReadChoice(metodo, minimo, maximo, iteraciones, convergencia, cat, meta);
        if (!CanWeigh) error = "El periodo todavía no se puede calcular.";
        if (error is null)
            try { if (!(await engine.Weight(store.WeightQuery(Study, Code), choice, ct)).Diagnostics.Converged) error = "Este peso no converge o supera los límites. No se puede usar."; }
            catch (EngineDataException e) { error = e.Message; }
        if (error is not null) Fail(error);
        else
        {
            lock (State.Sync) State.SetWeight(Code, choice);
            store.Log(Shell.User.Name, $"Eligió el peso {State.WeightLabel(Code)}, {Period.Title(Code)}");
            Notify(choice.Method == "waves" ? $"{Period.Title(Code)}: cada encuesta usa el peso de su ola." : Kind == "wave" ? $"Los cálculos de la ola {Format.Wave(Wave)} usan {State.WeightName}." : $"{Period.Title(Code)}: los cálculos usan {State.WeightLabel(Code)}.");
        }
        return Back(Url_("ponderacion") + (Kind == "wave" ? "" : $"?periodo={Kind}"));
    }

    /// <summary>Cambio de ola o de periodo desde los selectores.</summary>
    [HttpGet("/estudios/{id}/ir-a-ponderacion")]
    public IActionResult GoToWeighting(string id, string? ola, string? periodo) => Study.Waves.Any(w => Format.Wave(w.Wave) == ola)
        ? Back($"/estudios/{Study.Id}/olas/{ola}/ponderacion{(Period.Kind(periodo) is var k and not "wave" ? $"?periodo={k}" : "")}") : throw new ResourceNotFoundException();

    /// <summary>Se pondera la ola de la ruta o, con ?periodo=, el periodo al que pertenece.</summary>
    private string Kind => Period.Kind(Request.Query["periodo"].FirstOrDefault() ?? (Request.HasFormContentType ? Request.Form["periodo"].FirstOrDefault() : null));
    private string Code => Period.Code(Wave, Kind);
    private bool CanWeigh => Kind == "wave" || store.Ready(Study, Code);

    private WeightChoice Current() => State.Weights.GetValueOrDefault(Code) ?? new WeightChoice { Rules = store.Rules, Method = Kind != "wave" ? "waves" : !State.Real ? "rim" : State.HasWeight ? "existing" : "none" };

    private static bool Same(WeightChoice a, WeightChoice b) => a.Method == "waves" && b.Method == "waves" || System.Text.Json.JsonSerializer.Serialize(a) == System.Text.Json.JsonSerializer.Serialize(b);

    private (WeightChoice, string?) ReadChoice(string? method, string? min, string? max, string? iterations, string? tolerance, List<string>? categories, List<string?>? goals)
    {
        var current = Current();
        if (method is null) return (current, null);
        var (a, b, n, t) = (Format.Parse(min), Format.Parse(max), Format.Parse(iterations), Format.Parse(tolerance));
        if (!(method is "rim" or "cells" or "existing" or "none" || method == "waves" && Kind != "wave") || a is not > 0 || b is not > 0 || a >= b || n is not (>= 1 and <= 5000) || t is not > 0)
            return (current, "Revise la configuración: los límites deben ser positivos, el mínimo menor que el máximo y las iteraciones entre 1 y 5.000.");
        Dictionary<string, Dictionary<string, double>>? targets = null;
        string? problem = null;
        if (State.Real && method is "rim" or "cells")
        {
            // Las metas del formulario; si todavía no hay, las de esta ola o las de la anterior.
            targets = [];
            foreach (var group in (categories ?? []).Zip(goals ?? []).Select(x => (Parts: x.First.Split('|', 2), x.Second)).Where(x => x.Parts.Length == 2).GroupBy(x => x.Parts[0]))
            {
                if (group.All(x => string.IsNullOrWhiteSpace(x.Second))) continue;
                var values = group.Select(x => (Label: x.Parts[1], Value: Format.Parse(x.Second))).ToList();
                if (values.Any(v => v.Value is not (>= 0 and <= 100))) { problem = $"{group.Key}: escriba una meta entre 0 y 100 en cada categoría, o deje todas vacías."; continue; }
                targets[group.Key] = values.ToDictionary(v => v.Label, v => v.Value!.Value);
            }
            if (targets.Count == 0)
                targets = State.Weights.Where(w => w.Value.Method == method && w.Value.Targets is not null)
                    .Where(w => Period.KindOf(w.Key) == Kind && string.CompareOrdinal(w.Key, Code) <= 0 || Period.KindOf(w.Key) == "wave" && Period.Contains(Code, w.Key))
                    .OrderByDescending(w => Period.KindOf(w.Key) == Kind).ThenByDescending(w => w.Key, StringComparer.Ordinal).Select(w => w.Value.Targets).FirstOrDefault();
            if (problem is null && targets is null) problem = "Escriba las metas de al menos una variable y pulse «Recalcular». Cada variable debe sumar 100%.";
        }
        if (problem is not null) return (new WeightChoice { Method = method, Targets = targets, Rules = store.Rules with { WeightMin = a.Value, WeightMax = b.Value, MaxIterations = (int)n.Value, Tolerance = t.Value } }, problem);
        return (new WeightChoice { Method = method, Targets = targets, Rules = store.Rules with { WeightMin = a.Value, WeightMax = b.Value, MaxIterations = (int)n.Value, Tolerance = t.Value } }, null);
    }

    // --- 06 Preguntas abiertas ---
    private static string Mode(string? value) => value is "identical" or "none" ? value : "similar";

    [HttpGet("abiertas/{pregunta}")]
    public async Task<IActionResult> OpenText(string pregunta, string? buscar, string? agrupar, CodingStatus? estado, CancellationToken ct)
    {
        if (pregunta != "P14" || Study.Module != StudyModule.CEX) throw new ResourceNotFoundException();
        if (!State.HasText) return View("~/Views/Studies/NoText.cshtml");
        var (data, rows) = await Coding(Mode(agrupar), ct);
        var text = (buscar ?? "").Trim();
        var shown = rows.Where(r => estado is null || r.Status == estado).Where(r => text.Length == 0 || r.Group.Texts.Any(t => t.Contains(text, StringComparison.CurrentCultureIgnoreCase))).ToList();
        return View("~/Views/Studies/OpenText.cshtml", new OpenTextPage(State, data, rows, shown, text, Mode(agrupar), estado));
    }

    private async Task<(OpenText, List<CodingRow>)> Coding(string mode, CancellationToken ct)
    {
        var data = await engine.OpenText(Study.DatasetKey!, Wave, mode, ct);
        var s = State;
        lock (s.Sync)
        {
            if (s.Codes.Count == 0) s.Codes = [.. data.Codebook.Select(c => new Code(c.Code, c.Label, c.Parent))];
            var saved = s.Coding.GetValueOrDefault(Wave) ?? [];
            return (data, [.. data.Groups.Select(g => saved.TryGetValue(g.Id, out var c) ? new CodingRow(g, c.Codes, c.Status)
                : new CodingRow(g, g.Suggested is { } code ? [code] : [], g.Suggested is null ? CodingStatus.Pending : CodingStatus.Suggested))]);
        }
    }

    [HttpPost("abiertas/{pregunta}")]
    public async Task<IActionResult> SaveCoding(string pregunta, List<string> grupos, string accion, List<int> codigos, string? agrupar, CancellationToken ct)
    {
        var (_, rows) = await Coding(Mode(agrupar), ct);
        var chosen = rows.Where(r => grupos.Contains(r.Group.Id)).ToList();
        var s = State;
        var back = Url_($"abiertas/{pregunta}?agrupar={Mode(agrupar)}");
        if (chosen.Count == 0) { Fail("Seleccione al menos un grupo de respuestas."); return Back(back); }
        lock (s.Sync)
        {
            if (codigos.Any(c => s.Codes.All(x => x.Number != c))) throw new ResourceNotFoundException();
            var map = s.Coding.TryGetValue(Wave, out var existing) ? existing : s.Coding[Wave] = [];
            foreach (var r in chosen)
            {
                IReadOnlyList<int> codes = accion == "asignar" ? codigos : r.Codes;
                if (codes.Count == 0) { Fail("Elija al menos un código para los grupos sin sugerencia."); return Back(back); }
            }
            foreach (var r in chosen) map[r.Group.Id] = new GroupCoding(accion == "asignar" ? [.. codigos.Distinct()] : r.Codes, accion == "revisar" ? CodingStatus.Reviewed : CodingStatus.Coded);
            s.CodingVersion++;
        }
        store.Log(Shell.User.Name, $"{(accion == "revisar" ? "Marcó como revisados" : "Codificó")} {chosen.Count} grupos de {pregunta}");
        Notify($"{chosen.Count} grupos, {Format.Integer(chosen.Sum(r => r.Group.Cases))} respuestas: {(accion == "revisar" ? "revisadas" : "codificadas")}.");
        return Back(back);
    }

    [HttpPost("abiertas/{pregunta}/codigos")]
    public IActionResult AddCode(string pregunta, int? numero, string? nombre, int? grupo)
    {
        var s = State;
        nombre = nombre?.Trim();
        lock (s.Sync)
        {
            if (numero is not (> 0 and < 1000) || string.IsNullOrEmpty(nombre) || nombre.Length > 80 || s.Codes.Any(c => c.Number == numero) || (grupo is not null && s.Codes.All(c => c.Number != grupo || c.Parent != null)))
                Fail("Escriba un número libre entre 1 y 999 y un nombre de hasta 80 caracteres.");
            else
            {
                s.Codes = [.. s.Codes.Append(new Code(numero.Value, nombre, grupo)).OrderBy(c => c.Number)];
                s.CodebookVersion++;
                store.Log(Shell.User.Name, $"Agregó el código {numero} {nombre}");
                Notify($"Código {numero} agregado. Libro v{s.CodebookVersion}.");
            }
        }
        return Back(Url_($"abiertas/{pregunta}"));
    }

    [HttpGet("abiertas/{pregunta}/excel")]
    public async Task<IActionResult> ExportCoding(string pregunta, string? agrupar, CancellationToken ct)
    {
        var (_, rows) = await Coding(Mode(agrupar), ct);
        var file = await engine.ExportCoding(State.CodebookVersion, rows.Select(r => (object)new { r.Group.Id, r.Group.Texts, r.Group.Cases, r.Codes }), ct);
        store.Log(Shell.User.Name, $"Exportó la codificación de {pregunta}");
        return File(file, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", $"codificacion_{pregunta}_{Format.Wave(Wave)}.xlsx");
    }

    [HttpPost("abiertas/{pregunta}/importar"), RequestSizeLimit(10_000_000)]
    public async Task<IActionResult> ImportCoding(string pregunta, IFormFile? archivo, string? agrupar, CancellationToken ct)
    {
        var back = Url_($"abiertas/{pregunta}?agrupar={Mode(agrupar)}");
        if (archivo is null || archivo.Length == 0) { Fail("Elija un archivo de Excel."); return Back(back); }
        var (_, rows) = await Coding(Mode(agrupar), ct);
        using var memory = new MemoryStream();
        await archivo.CopyToAsync(memory, ct);
        CodingImport result;
        try { result = await engine.ImportCoding(memory.ToArray(), rows.Select(r => r.Group.Id), State.Codes.Select(c => c.Number), State.CodebookVersion, ct); }
        catch (EngineDataException e) { Fail(e.Message); return Back(back); }
        if (result.Errors.Count > 0) { Fail("No se guardó nada. " + string.Join(" ", result.Errors.Take(5))); return Back(back); }
        lock (State.Sync)
        {
            var map = State.Coding.TryGetValue(Wave, out var existing) ? existing : State.Coding[Wave] = [];
            foreach (var (key, codes) in result.Assigned)
                if (!map.TryGetValue(key, out var old) || !old.Codes.SequenceEqual(codes)) map[key] = new GroupCoding(codes, CodingStatus.Coded);
            State.CodingVersion++;
        }
        store.Log(Shell.User.Name, $"Importó la codificación de {pregunta}: {result.Assigned.Count} grupos");
        Notify($"Se importaron {result.Assigned.Count} grupos.");
        return Back(back);
    }
}

public sealed record UploadPage(ValidationReport Report, UploadInfo? Upload, int DataVersion, string Format);
public sealed record SplitPage(SplitPreview Preview, WaveFile File, Dictionary<string, bool> History, string? Error, SplitQuery Query, HashSet<int> Marked, bool Waiting);
public sealed record UploadRealPage(ValidationReport Report, WaveFile File, StudyState State);
public sealed record MappingPage(StudyState State, List<MappingItem> Rows, MappingItem? Selected, string Search, MappingStatus? Status);
public sealed record ChangesPage(StudyState State, WaveChanges Data, ScaleSeries? Series);
public sealed record WeightingPage(StudyState State, WeightReport? Report, WeightChoice Choice, bool InUse, string? Error, WeightOptions Options, FilterBar Bar);
public sealed record CodingRow(TextGroup Group, IReadOnlyList<int> Codes, CodingStatus Status);
public sealed record OpenTextPage(StudyState State, OpenText Data, List<CodingRow> All, List<CodingRow> Rows, string Search, string Mode, CodingStatus? Status);
public sealed record NewWavePage(string Month, List<WaveFile> Waiting);
