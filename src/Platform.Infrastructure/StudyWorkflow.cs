using System.Globalization;
using System.Text.Json;
using System.Text.RegularExpressions;
using Platform.Domain;
using Platform.Infrastructure.Data;

namespace Platform.Infrastructure;

/// <summary>Un archivo recibido. Una ola SPSS trae uno; una de Dimensions, su MDD y su DDF.</summary>
public sealed record OriginalFile(string Name, Func<Stream> Open)
{
    public string Extension => Path.GetExtension(Name).ToLowerInvariant();
}

/// <summary>
/// Cambios sobre un estudio real. Cada decisión se comprueba en el motor con todos los casos antes de guardarse:
/// si el motor la rechaza, no cambia nada y la persona ve el motivo.
/// </summary>
public sealed partial class StudyWorkflow(PlatformStore store, EngineClient engine, SqlStorage storage)
{
    [GeneratedRegex(@"^\s*(\d{1,3})\s*(?:(?:-|–|a)\s*(\d{1,3}))?\s*$")] private static partial Regex Range();

    /// <summary>«6-7», «6 a 7» o «7».</summary>
    public static int[]? ParseRange(string? text, string what)
    {
        if (string.IsNullOrWhiteSpace(text)) return null;
        var m = Range().Match(text);
        if (!m.Success) throw new EngineDataException($"{what}: escriba un rango de notas, por ejemplo 6-7.");
        var low = int.Parse(m.Groups[1].Value);
        return [low, m.Groups[2].Success ? int.Parse(m.Groups[2].Value) : low];
    }

    private static double[] ParseCodes(MappingItem m) => [.. m.Special.Split([',', ';', ' '], StringSplitOptions.RemoveEmptyEntries).Select(x =>
        double.TryParse(x, NumberStyles.Float, CultureInfo.InvariantCulture, out var v) ? v : throw new EngineDataException($"{m.Name}: escriba los códigos especiales separados por coma, por ejemplo 98, 99."))];

    private static StudyDefinition Definition(StudyState s) => new(
        [.. s.Files.Select(f => new DefinitionWave(f.Wave, f.FileId, f.KeepFirst, f.Select, s.Removed(f.FileId)))],
        [.. s.Mapping.Where(m => m.Status == MappingStatus.Unmapped || m.Status == MappingStatus.Approved && !m.Empty).Select(m =>
        {
            var scale = ParseRange(m.Scale, $"{m.Name}, escala");
            return new DefinitionVariable(m.Name, m.Alias, m.Status == MappingStatus.Approved ? m.Concept : null, scale?[0], scale?[1], m.Direction == MappingItem.Reversed,
                ParseRange(m.Top, $"{m.Name}, notas favorables"), ParseRange(m.Bottom, $"{m.Name}, notas desfavorables"), ParseCodes(m));
        })],
        s.AppliedChanges, s.ConsentFor(file: false));

    /// <summary>Aplica un cambio sobre una copia, lo valida en el motor y lo guarda. Un estudio cambia de a una persona por vez.</summary>
    public async Task Change(Study study, Action<StudyState> edit, CancellationToken ct = default)
    {
        var gate = store.State(study).Gate;
        await gate.WaitAsync(ct);
        try
        {
            var current = store.State(study);
            var next = JsonSerializer.Deserialize<StudyState>(SqlStorage.Serialize(current))!;
            next = Clone(next, current);
            edit(next);
            next.MappingVersion = current.MappingVersion + (JsonSerializer.Serialize(next.Mapping) + JsonSerializer.Serialize(next.AppliedChanges) != JsonSerializer.Serialize(current.Mapping) + JsonSerializer.Serialize(current.AppliedChanges) ? 1 : 0);
            next.DataVersion = current.DataVersion + (JsonSerializer.Serialize(next.Files) + JsonSerializer.Serialize(next.Removals) != JsonSerializer.Serialize(current.Files) + JsonSerializer.Serialize(current.Removals) && current.Files.Count > 0 ? 1 : 0);
            store.Save(await Validate(study, next, ct), next);
        }
        finally { gate.Release(); }
    }

    private static StudyState Clone(StudyState copy, StudyState current)
    {
        var next = new StudyState { Gate = current.Gate, Stamp = current.Stamp };
        foreach (var p in typeof(StudyState).GetProperties().Where(p => p.CanWrite && p.Name is not (nameof(StudyState.Gate) or nameof(StudyState.Stamp)))) p.SetValue(next, p.GetValue(copy));
        lock (current.Sync) foreach (var (key, a) in current.Artifacts) next.Artifacts[key] = a;
        return next;
    }

    private async Task<Study> Validate(Study study, StudyState s, CancellationToken ct)
    {
        if (s.Files.Count == 0) return study with { DatasetKey = null, Waves = [] };
        s.Files = [.. s.Files.OrderBy(f => f.Wave, StringComparer.Ordinal)];
        var version = await engine.SaveVersion(study.Id, Definition(s), ct);
        var waves = version.Waves.ToDictionary(w => w.Wave);
        s.Files = [.. s.Files.Select(f => f with { Blocking = waves[f.Wave].Blocking, Duplicates = waves[f.Wave].Duplicates.Count })];
        (s.Problems, s.HasWeight, s.HasText) = (version.Problems, version.HasWeight, version.HasText);
        var changes = await engine.Changes(version.Key, ct);
        s.ChangeKeys = [.. changes.Changes.Select(c => c.Key)];
        s.Resolutions = s.Resolutions.Where(r => s.ChangeKeys.Contains(r.Key)).ToDictionary();
        s.ChangesApplied = s.ChangeKeys.Count == 0;
        await FitPlan(version.Key, s, ct);
        return study with { DatasetKey = version.Key, Waves = [.. version.Waves.Select(w => new WaveInfo(w.Wave, w.Cases, w.Effective))] };
    }

    /// <summary>El plan conserva solo lo que sigue existiendo. Hasta que alguien lo edite, propone los indicadores y los cortes asociados.</summary>
    private async Task FitPlan(string key, StudyState s, CancellationToken ct)
    {
        var catalog = await engine.Questions(key, ct);
        var plan = s.PlanEdited ? s.Plan : new TablePlan([], []);
        var questions = plan.Questions.Where(q => catalog.Questions.Any(x => x.Id == q)).ToList();
        var banners = plan.Banners.Where(b => catalog.Banners.Any(x => x.Id == b)).ToList();
        if (questions.Count == 0) questions = [.. catalog.Questions.Where(q => q.Kind != "cat").Take(3).Select(q => q.Id)];
        if (questions.Count == 0) questions = [.. catalog.Questions.Take(1).Select(q => q.Id)];
        if (banners.Count == 0 && plan.Questions.Count == 0) banners = [.. catalog.Banners.Where(b => !b.Id.StartsWith("v:")).Take(3).Select(b => b.Id)];
        if (questions.SequenceEqual(s.Plan.Questions) && banners.SequenceEqual(s.Plan.Banners)) return;
        s.Plan = s.Plan with { Questions = questions, Banners = banners, Zone = catalog.Filter("zone").Contains(s.Plan.Zone) ? s.Plan.Zone : "" };
        s.PlanVersion++;
    }

    /// <summary>
    /// Guarda el original y lee sus casos. Si trae una sola ola, la agrega o la reemplaza. Si trae varias, o no se dijo el mes,
    /// el archivo queda en espera y el estudio no cambia hasta que se elija qué ola procesar.
    /// </summary>
    public async Task<UploadResult> Upload(Study study, string? wave, IReadOnlyList<OriginalFile> files, bool replace, UserAccount user, CancellationToken ct)
    {
        var fileName = string.Join(" + ", files.Select(f => f.Name));
        var (file, sha, size) = await storage.SaveOriginal(study.Id, files, ct);
        try
        {
            var before = store.State(study);
            var same = before.Waiting.Concat(before.Files).FirstOrDefault(f => f.Upload.Sha256 == sha);
            if (same is not null && (wave is null || same.Select is not null || same.Wave == ""))
            {
                storage.DeleteOriginal(study.Id, file);
                return new($"Este archivo ya estaba cargado desde el {Format.DateTime(same.Upload.At)}. Elija la ola que quiere procesar.", same.FileId);
            }
            if (same is not null && before.Files.FirstOrDefault(f => f.Upload.Sha256 == sha && f.Wave != wave) is { } other)
                throw new EngineDataException($"Este archivo ya está cargado en la ola {Format.Wave(other.Wave)}: su huella es idéntica.");
            var read = await engine.Import(study.Id, file, ct);
            var info = new UploadInfo(fileName.Length > 260 ? fileName[^260..] : fileName, size, sha, DateTimeOffset.Now, user.Name, "");
            if (wave is null || await HasSeveralWaves(study, file, ct))
            {
                await Change(study, s => s.Waiting = [.. s.Waiting, new WaveFile("", file, info) { Reader = read.Reader }], ct);
                store.Log(user.Name, $"Cargó un archivo de {study.Name} para elegir la ola: {read.Cases} casos, SHA-256 {sha[..12]}");
                return new($"Archivo leído: {Format.Integer(read.Cases)} casos.{(wave is null ? "" : " Trae más de una ola.")} Elija cuál quiere procesar.", file);
            }
            var replaced = before.File(wave) is not null;
            if (replaced && !replace) throw new EngineDataException($"La ola {Format.Wave(wave)} ya existe. Marque «Reemplazar» si quiere cambiar su archivo.");
            var forgotten = Forgotten(before, [wave], file);
            await Change(study, s =>
            {
                s.Concepts = read.Concepts;
                s.Files = [.. s.Files.Where(f => f.Wave != wave), new WaveFile(wave, file, info) { Reader = read.Reader }];
                if (replaced) Forget(s, [wave]);
                Merge(s, read);
            }, ct);
            store.Log(user.Name, $"{(replaced ? "Reemplazó" : "Cargó")} la ola {Format.Wave(wave)} de {study.Name}: {read.Cases} casos, SHA-256 {sha[..12]}");
            return new($"Ola {Format.Wave(wave)} {(replaced ? "reemplazada" : "cargada")}: {Format.Integer(read.Cases)} casos.{forgotten}", null);
        }
        catch
        {
            storage.DeleteOriginal(study.Id, file);
            throw;
        }
    }

    /// <summary>Una variable que parece la ola y que nombra al menos dos meses distintos.</summary>
    private async Task<bool> HasSeveralWaves(Study study, string file, CancellationToken ct)
    {
        var p = await engine.Split(study.Id, file, new SplitQuery(null, false, []), ct);
        return p.ByValue is [{ Suggested: true }, ..] && p.Groups.Where(g => g.Wave is not null && !g.Guessed).Select(g => g.Wave).Distinct().Count() > 1;
    }

    /// <summary>Los registros eliminados son posiciones de un archivo: no pasan al que lo reemplaza.</summary>
    private static string Forgotten(StudyState s, IReadOnlyCollection<string> waves, string file)
    {
        var n = s.Files.Where(f => waves.Contains(f.Wave) && f.FileId != file).Sum(f => s.Removals.Where(r => r.Active && r.FileId == f.FileId && r.Wave == f.Wave).Sum(r => r.Rows.Count));
        return n == 0 ? "" : $" {(n == 1 ? "Un registro eliminado era" : $"{Format.Integer(n)} registros eliminados eran")} del archivo anterior: revise si debe eliminarlos también en este.";
    }

    /// <summary>Quita un archivo en espera. Ninguna ola lo usa, así que también se borra su copia.</summary>
    public async Task Discard(Study study, string file, UserAccount user, CancellationToken ct)
    {
        var name = "";
        await Change(study, s =>
        {
            name = (s.Waiting.FirstOrDefault(f => f.FileId == file) ?? throw new EngineDataException("Ese archivo ya no está en espera.")).Upload.FileName;
            s.Waiting = [.. s.Waiting.Where(f => f.FileId != file)];
        }, ct);
        storage.DeleteOriginal(study.Id, file);
        store.Log(user.Name, $"Descartó el archivo {name} de {study.Name} sin procesarlo");
    }

    /// <summary>El peso y los cambios de una ola dejan de valer cuando cambian sus casos o sus categorías.</summary>
    private static void Forget(StudyState s, HashSet<string> waves)
    {
        foreach (var w in waves) s.Weights.Remove(w);
        s.AppliedChanges = [.. s.AppliedChanges.Where(c => !waves.Contains(c.Wave))];
    }

    /// <summary>
    /// Suma al histórico las olas elegidas de un archivo; el resto de sus casos no se usa. El archivo se guarda una sola vez y cada ola toma sus casos.
    /// Las olas que ya están se conservan. Cambiar una, o quitar otra del mismo archivo que comparte encuestas, exige pedir el reemplazo.
    /// </summary>
    public async Task<string> AddWaves(Study study, string file, IReadOnlyDictionary<string, WaveSelection?> chosen, bool replace, UserAccount user, CancellationToken ct)
    {
        var dates = chosen.Where(m => m.Value?.First is not null).OrderBy(m => m.Value!.First).ToList();
        if (dates.FirstOrDefault(m => m.Value!.First > m.Value.Last) is { Value: not null } wrong) throw new EngineDataException($"Ola {Format.Wave(wrong.Key)}: la fecha de inicio debe ser anterior o igual a la de término.");
        foreach (var (a, b) in dates.Zip(dates.Skip(1)))
            if (b.Value!.First <= a.Value!.Last) throw new EngineDataException($"Las fechas de las olas {Format.Wave(a.Key)} y {Format.Wave(b.Key)} se cruzan: una encuesta quedaría en las dos.");
        var before = store.State(study);
        var read = before.Waiting.Any(f => f.FileId == file) ? await engine.Import(study.Id, file, ct) : null;
        List<WaveFile> made = [];
        List<string> gone = [], kept = [];
        await Change(study, s =>
        {
            var source = s.Source(file) ?? throw new EngineDataException("El archivo ya no está disponible.");
            // Una ola que usa el archivo completo es la que se está separando: no estorba.
            bool Whole(WaveFile f) => f.FileId == file && f.Select is null;
            kept = replace ? [] : [.. chosen.Keys.Where(w => s.File(w) is { } f && !Whole(f)).Order()];
            made = [.. chosen.Where(m => !kept.Contains(m.Key)).Select(m => new WaveFile(m.Key, file, source.Upload) { Reader = read?.Reader ?? source.Reader, Select = m.Value })];
            if (made.Count == 0) throw new EngineDataException($"{(kept.Count == 1 ? $"La ola {Format.Wave(kept[0])} ya está" : "Esas olas ya están")} en el histórico. Marque «Reemplazar» si quiere cambiarla{(kept.Count == 1 ? "" : "s")}.");
            var now = made.Select(f => f.Wave).ToHashSet();
            var crossed = s.Files.Where(f => f.FileId == file && !now.Contains(f.Wave) && made.Any(m => Shares(f.Select, m.Select))).ToList();
            if (!replace && crossed.FirstOrDefault(f => !Whole(f)) is { } clash)
                throw new EngineDataException($"La ola {Format.Wave(clash.Wave)} del histórico salió de este mismo archivo y puede compartir encuestas con la que eligió. Use el mismo criterio con que la separó, o marque «Reemplazar» para quitarla.");
            gone = [.. crossed.Select(f => f.Wave)];
            if (gone.FirstOrDefault(w => store.PublicationsOf(study.Id).Any(p => Period.Contains(p.Wave, w))) is { } published)
                throw new EngineDataException($"La ola {Format.Wave(published)} está publicada, sola o dentro de un periodo, y con esta selección desaparece. Despublíquela antes.");
            Forget(s, [.. now, .. gone]);
            foreach (var w in gone) s.Coding.Remove(w);
            s.Files = [.. s.Files.Where(f => !now.Contains(f.Wave) && !gone.Contains(f.Wave)), .. made];
            s.Waiting = [.. s.Waiting.Where(f => f.FileId != file)];
            if (read is null) return;
            s.Concepts = read.Concepts;
            Merge(s, read);
        }, ct);
        var waves = store.FindStudy(user, study.Id)!.Waves;
        var cases = waves.Where(w => made.Any(f => f.Wave == w.Wave)).Sum(w => w.Cases);
        List<string> names = [.. made.Select(f => Format.Wave(f.Wave)).Order()];
        store.Log(user.Name, $"Procesó {(names.Count == 1 ? $"la ola {names[0]}" : $"{names.Count} olas")} de un archivo de {study.Name}: {cases} casos{(chosen.Values.First() is { } by ? $", por {(by.Variable.Length > 80 ? by.Variable[..80] : by.Variable)}" : "")}{(gone.Count > 0 ? $". Quitó {gone.Count} que compartían encuestas" : "")}");
        return $"{(names.Count == 1 ? $"Ola {names[0]} procesada" : $"{names.Count} olas procesadas")}: {Format.Integer(cases)} casos. El histórico tiene {waves.Count} {(waves.Count == 1 ? "ola" : "olas")}."
            + (kept.Count > 0 ? $" Sin cambios, porque ya {(kept.Count == 1 ? "estaba" : "estaban")}: {string.Join(", ", kept.Select(Format.Wave))}." : "")
            + (gone.Count > 0 ? $" {(gone.Count == 1 ? "Salió" : "Salieron")} del histórico: {string.Join(", ", gone.Select(Format.Wave))}." : "")
            + Forgotten(before, [.. made.Select(f => f.Wave)], file);
    }

    /// <summary>Si dos selecciones de un mismo archivo pueden tomar la misma encuesta. Con criterios distintos no se puede descartar.</summary>
    private static bool Shares(WaveSelection? a, WaveSelection? b)
    {
        if (a is null || b is null || a.Variable != b.Variable || a.Date != b.Date) return true;
        if (!a.Date) return a.Values.Intersect(b.Values).Any();
        return a.First is null || b.First is null || (a.First <= b.Last && b.First <= a.Last);
    }

    /// <summary>Saca registros del cálculo y de las salidas. El archivo original no cambia; quedan la justificación, la persona y la fecha.</summary>
    public async Task<string> RemoveRecords(Study study, string wave, IReadOnlyCollection<int> rows, string reason, UserAccount user, CancellationToken ct)
    {
        var count = 0;
        string file = "";
        await Change(study, s =>
        {
            file = (s.File(wave) ?? throw new EngineDataException("La ola ya no existe.")).FileId;
            List<int> now = [.. rows.Except(s.Removed(file)).Order()];
            if ((count = now.Count) == 0) throw new EngineDataException("Elija al menos un registro.");
            s.Removals = [.. s.Removals, new Removal(PlatformStore.NewId(), file, wave, now, reason, user.Name, DateTimeOffset.Now)];
        }, ct);
        store.Log(user.Name, $"Eliminó {count} registros de la ola {Format.Wave(wave)} de {study.Name}. Justificación: {(reason.Length > 250 ? reason[..250] + "…" : reason)}");
        return $"{(count == 1 ? "Un registro eliminado" : $"{Format.Integer(count)} registros eliminados")} de la ola {Format.Wave(wave)}. Los cálculos ya no {(count == 1 ? "lo" : "los")} usan.{await CheckWeights(study, file, user, ct)}";
    }

    public async Task<string> RestoreRecords(Study study, string removal, UserAccount user, CancellationToken ct)
    {
        Removal? done = null;
        await Change(study, s =>
        {
            done = s.Removals.FirstOrDefault(r => r.Id == removal && r.Active) ?? throw new EngineDataException("Esos registros ya estaban restaurados.");
            s.Removals = [.. s.Removals.Select(r => r.Id == removal ? r with { RestoredBy = user.Name, RestoredAt = DateTimeOffset.Now } : r)];
        }, ct);
        store.Log(user.Name, $"Restauró {done!.Rows.Count} registros de la ola {Format.Wave(done.Wave)} de {study.Name}");
        return $"{(done.Rows.Count == 1 ? "Un registro vuelve" : $"{Format.Integer(done.Rows.Count)} registros vuelven")} al cálculo.{await CheckWeights(study, done.FileId, user, ct)}";
    }

    /// <summary>Con otros casos, unas metas que servían pueden quedar sin respuesta en una categoría: ese peso ya no se puede usar.</summary>
    private async Task<string> CheckWeights(Study study, string file, UserAccount user, CancellationToken ct)
    {
        var current = store.FindStudy(user, study.Id)!;
        var state = store.State(current);
        List<string> broken = [];
        var waves = state.Files.Where(f => f.FileId == file).Select(f => f.Wave).ToList();
        foreach (var w in state.Weights.Keys.Where(k => waves.Any(x => Period.Contains(k, x))).ToList())
            try { if ((Period.KindOf(w) == "wave" || store.Ready(current, w)) && !(await engine.Weight(store.WeightQuery(current, w), state.Weights[w], ct)).Diagnostics.Converged) broken.Add(w); }
            catch (EngineDataException) { broken.Add(w); }
        if (broken.Count == 0) return "";
        await Change(current, s => { foreach (var w in broken) s.Weights.Remove(w); }, ct);
        return $" El peso de {string.Join(", ", broken.Select(Format.Wave))} ya no se puede usar con estos casos: defínalo de nuevo en Ponderación.";
    }

    /// <summary>
    /// Lee otra vez los originales de las olas leídas con una versión anterior del lector. Cada lectura va a una copia nueva:
    /// las versiones ya calculadas no cambian, y si algo falla el estudio queda como estaba.
    /// </summary>
    public async Task<string> Reread(Study study, UserAccount user, CancellationToken ct)
    {
        var done = new Dictionary<string, (string File, ImportedFile Read)>();
        var copies = new List<string>();
        try
        {
            foreach (var f in store.State(study).Files.Where(f => f.Outdated).DistinctBy(f => f.FileId))
            {
                var (file, sha, _) = await storage.SaveOriginal(study.Id, storage.Originals(study.Id, f.FileId), ct);
                copies.Add(file);
                if (sha != f.Upload.Sha256) throw new EngineDataException($"El archivo guardado de la ola {Format.Wave(f.Wave)} no coincide con su huella. Cárguelo otra vez.");
                done[f.FileId] = (file, await engine.Import(study.Id, file, ct));
            }
            if (done.Count == 0) return "Todas las olas ya usan la lectura actual.";
            await Change(study, s =>
            {
                foreach (var (old, (file, read)) in done)
                {
                    // Un peso o un cambio entre olas se refiere a categorías: solo sigue valiendo si se leen igual.
                    var options = s.Mapping.ToDictionary(m => m.Name, m => m.Options);
                    var same = read.Variables.All(v => options.TryGetValue(v.Name, out var known) && known.SequenceEqual(v.Options.Select(o => new ValueOption(o[0], o[1]))));
                    if (!same) Forget(s, [.. s.Files.Where(f => f.FileId == old).Select(f => f.Wave)]);
                    s.Concepts = read.Concepts;
                    s.Removals = [.. s.Removals.Select(r => r.FileId == old ? r with { FileId = file } : r)];
                    s.Files = [.. s.Files.Select(f => f.FileId == old ? f with { FileId = file, Reader = read.Reader } : f)];
                    Merge(s, read);
                }
            }, ct);
        }
        catch
        {
            foreach (var file in copies) storage.DeleteOriginal(study.Id, file);
            throw;
        }
        store.Log(user.Name, $"Volvió a leer {(done.Count == 1 ? "una ola" : $"{done.Count} olas")} de {study.Name}");
        var pending = store.State(study).PendingMappings;
        return $"{(done.Count == 1 ? "Archivo leído" : $"{done.Count} archivos leídos")} otra vez. {(pending > 0 ? $"Hay {pending} asociaciones por revisar." : "No hay asociaciones por revisar.")}";
    }

    /// <summary>Las decisiones anteriores se conservan. Solo las variables nuevas llegan como sugerencia.</summary>
    private static void Merge(StudyState s, ImportedFile read)
    {
        var known = s.Mapping.ToDictionary(m => m.Name);
        var used = s.Mapping.Where(m => m.Status is MappingStatus.Approved or MappingStatus.Suggested && m.Concept is not null and not "cex.attribute").Select(m => m.Concept).ToHashSet();
        foreach (var v in read.Variables)
        {
            List<ValueOption> options = [.. v.Options.Select(o => new ValueOption(o[0], o[1]))];
            if (known.TryGetValue(v.Name, out var old))
            {
                // Al releer el archivo aparece una escala que antes no se reconocía: se propone de nuevo, salvo lo que ya se decidió.
                if (old is { Status: MappingStatus.Unmapped, Scale: null } && v.Low is not null && !v.Personal)
                {
                    var again = v.Concept is not null && used.Add(v.Concept == "cex.attribute" ? v.Name : v.Concept) ? v.Concept : null;
                    old = old with { Scale = $"{v.Low} a {v.High}", Special = string.Join(", ", v.Suspects), Battery = v.Battery, Concept = again, Confidence = again is null ? 0 : v.Confidence, Status = again is null ? MappingStatus.Unmapped : MappingStatus.Suggested, Alias = v.Alias };
                    s.Mapping[s.Mapping.FindIndex(m => m.Name == v.Name)] = old;
                }
                s.Mapping[s.Mapping.IndexOf(old)] = old with { Label = v.Label, Options = options, Personal = v.Personal, Empty = v.Empty && old.Empty };
                continue;
            }
            var concept = v.Concept is not null && !used.Contains(v.Concept) ? v.Concept : null;
            s.Mapping.Add(new MappingItem(v.Name, v.Label, concept, concept is null ? 0 : v.Confidence, concept is null ? MappingStatus.Unmapped : MappingStatus.Suggested, v.Low is null ? null : $"{v.Low} a {v.High}")
            {
                Alias = v.Alias, Special = string.Join(", ", v.Suspects), Battery = v.Battery, Personal = v.Personal, Empty = v.Empty, Options = options,
            });
        }
    }

    public Task RemoveWave(Study study, string wave, CancellationToken ct) => Change(study, s =>
    {
        s.Files = [.. s.Files.Where(f => f.Wave != wave)];
        s.AppliedChanges = [.. s.AppliedChanges.Where(c => c.Wave != wave)];
        foreach (var code in s.Weights.Keys.Where(k => s.Files.All(f => !Period.Contains(k, f.Wave))).ToList()) s.Weights.Remove(code);
        s.Coding.Remove(wave);
        if (s.Files.Count == 0) (s.Mapping, s.Problems, s.ChangeKeys, s.ChangesApplied, s.Plan, s.PlanEdited, s.Consent) = ([], [], [], true, new([], []), false, null);
    }, ct);

    /// <summary>Convierte las resoluciones en transformaciones de la ola nueva.</summary>
    public async Task ApplyChanges(Study study, CancellationToken ct)
    {
        var found = (await engine.Changes(study.DatasetKey!, ct)).Changes;
        await Change(study, s =>
        {
            if (found.Any(c => !s.Resolutions.ContainsKey(c.Key))) throw new EngineDataException("Faltan cambios por resolver.");
            s.AppliedChanges = [.. s.AppliedChanges, .. found.Select(c => new DefinitionChange(study.LastWave!, c.Kind, c.Names, s.Resolutions[c.Key].Value.ToString()))];
        }, ct);
    }
}

/// <summary>Con archivo, falta elegir qué ola suya se procesa.</summary>
public sealed record UploadResult(string Message, string? Choose);
