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
        [.. s.Files.Select(f => new DefinitionWave(f.Wave, f.FileId, f.KeepFirst))],
        [.. s.Mapping.Where(m => !m.Personal && !m.Empty && m.Status is MappingStatus.Approved or MappingStatus.Unmapped && !m.Personal).Select(m =>
        {
            var scale = ParseRange(m.Scale, $"{m.Name}, escala");
            return new DefinitionVariable(m.Name, m.Alias, m.Status == MappingStatus.Approved ? m.Concept : null, scale?[0], scale?[1], m.Direction == MappingItem.Reversed,
                ParseRange(m.Top, $"{m.Name}, notas favorables"), ParseRange(m.Bottom, $"{m.Name}, notas desfavorables"), ParseCodes(m));
        })],
        s.AppliedChanges);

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
            next.DataVersion = current.DataVersion + (JsonSerializer.Serialize(next.Files) != JsonSerializer.Serialize(current.Files) && current.Files.Count > 0 ? 1 : 0);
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

    /// <summary>Guarda el original, lee sus casos y agrega o reemplaza la ola.</summary>
    public async Task<string> Upload(Study study, string wave, IReadOnlyList<OriginalFile> files, UserAccount user, CancellationToken ct)
    {
        var fileName = string.Join(" + ", files.Select(f => f.Name));
        var (file, sha, size) = await storage.SaveOriginal(study.Id, files, ct);
        try
        {
            if (store.State(study).Files.FirstOrDefault(f => f.Upload.Sha256 == sha && f.Wave != wave) is { } same)
                throw new EngineDataException($"Este archivo ya está cargado en la ola {Format.Wave(same.Wave)}: su huella es idéntica.");
            var read = await engine.Import(study.Id, file, ct);
            var info = new UploadInfo(fileName.Length > 260 ? fileName[^260..] : fileName, size, sha, DateTimeOffset.Now, user.Name, "");
            var replaced = store.State(study).File(wave) is not null;
            await Change(study, s =>
            {
                s.Concepts = read.Concepts;
                s.Files = [.. s.Files.Where(f => f.Wave != wave), new WaveFile(wave, file, info) { Reader = read.Reader }];
                if (replaced) { s.Weights.Remove(wave); s.AppliedChanges = [.. s.AppliedChanges.Where(c => c.Wave != wave)]; }
                Merge(s, read);
            }, ct);
            store.Log(user.Name, $"{(replaced ? "Reemplazó" : "Cargó")} la ola {Format.Wave(wave)} de {study.Name}: {read.Cases} casos, SHA-256 {sha[..12]}");
            return $"Ola {Format.Wave(wave)} {(replaced ? "reemplazada" : "cargada")}: {Format.Integer(read.Cases)} casos.";
        }
        catch
        {
            storage.DeleteOriginal(study.Id, file);
            throw;
        }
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
            foreach (var f in store.State(study).Files.Where(f => f.Outdated))
            {
                var (file, sha, _) = await storage.SaveOriginal(study.Id, storage.Originals(study.Id, f.FileId), ct);
                copies.Add(file);
                if (sha != f.Upload.Sha256) throw new EngineDataException($"El archivo guardado de la ola {Format.Wave(f.Wave)} no coincide con su huella. Cárguelo otra vez.");
                done[f.FileId] = (file, await engine.Import(study.Id, file, ct));
            }
            if (done.Count == 0) return "Todas las olas ya usan la lectura actual.";
            await Change(study, s =>
            {
                foreach (var f in s.Files.Where(f => done.ContainsKey(f.FileId)).ToList())
                {
                    var (file, read) = done[f.FileId];
                    // Un peso o un cambio entre olas se refiere a categorías: solo sigue valiendo si se leen igual.
                    var options = s.Mapping.ToDictionary(m => m.Name, m => m.Options);
                    var same = read.Variables.All(v => options.TryGetValue(v.Name, out var old) && old.SequenceEqual(v.Options.Select(o => new ValueOption(o[0], o[1]))));
                    if (!same) { s.Weights.Remove(f.Wave); s.AppliedChanges = [.. s.AppliedChanges.Where(c => c.Wave != f.Wave)]; }
                    s.Concepts = read.Concepts;
                    s.Files[s.Files.IndexOf(f)] = f with { FileId = file, Reader = read.Reader };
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
                s.Mapping[s.Mapping.IndexOf(old)] = old with { Label = v.Label, Options = options, Personal = v.Personal || old.Personal, Empty = v.Empty && old.Empty };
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
        s.Weights.Remove(wave);
        s.Coding.Remove(wave);
        if (s.Files.Count == 0) (s.Mapping, s.Problems, s.ChangeKeys, s.ChangesApplied, s.Plan, s.PlanEdited) = ([], [], [], true, new([], []), false);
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
