using System.Security.Cryptography;
using System.Text.Json;
using Microsoft.EntityFrameworkCore;
using Platform.Domain;

namespace Platform.Infrastructure.Data;

public sealed class StorageOptions
{
    /// <summary>Carpeta de originales, casos y entregables. Debe quedar fuera del sitio web y del repositorio.</summary>
    public string Root { get; set; } = "";
}

/// <summary>Otra instancia guardó antes. Se vuelve a leer y la persona repite la acción.</summary>
public sealed class StaleStateException() : Exception("Otra persona cambió este estudio al mismo tiempo. Revise la página y repita la acción.");

/// <summary>Lee y escribe el estado en SQL Server. Los archivos van en la carpeta de datos; la base guarda su índice y su huella.</summary>
public sealed class SqlStorage(IDbContextFactory<PlatformDb> factory, string root)
{
    private static readonly JsonSerializerOptions Json = new();
    public string Root => root;

    public sealed record Loaded(List<Client> Clients, List<(Study Study, StudyState State)> Studies, List<Publication> Publications, List<RuleSettingRow> Rules, (int Version, EngineRules Rules)? RuleSet);

    public Loaded Load()
    {
        using var db = factory.CreateDbContext();
        var clients = db.Clients.AsNoTracking().OrderBy(c => c.Name).Select(c => new Client(c.Id, c.Name)).ToList();
        var names = clients.ToDictionary(c => c.Id, c => c.Name);
        var waves = db.Waves.AsNoTracking().ToList().ToLookup(w => w.StudyId);
        var artifacts = db.Artifacts.AsNoTracking().OrderBy(a => a.CreatedAt).ToList();
        var byStudy = artifacts.ToLookup(a => a.StudyId);
        var byId = artifacts.ToDictionary(a => a.Id);
        var studies = db.Studies.AsNoTracking().OrderBy(s => s.CreatedAt).ToList().Select(s => Map(s, names[s.ClientId], waves[s.Id], byStudy[s.Id])).ToList();
        var publications = db.Publications.AsNoTracking().Where(p => p.WithdrawnAt == null).ToList().Select(p => new Publication(p.Id, p.StudyId, p.Period, p.PublishedAt, p.PublishedBy,
            JsonSerializer.Deserialize<Dictionary<string, string>>(p.FilesJson)!.ToDictionary(f => f.Key, f => (Artifact?)Map(byId[f.Value])), p.Verbatims, TimeSpan.FromHours(p.LinkHours))
        {
            Snapshot = JsonSerializer.Deserialize<EngineQuery>(p.SnapshotJson)!, Quotes = JsonSerializer.Deserialize<List<string>>(p.QuotesJson)!,
        }).ToList();
        var ruleSet = db.RuleSetVersions.AsNoTracking().OrderByDescending(r => r.Version).FirstOrDefault();
        return new(clients, studies, publications, db.Rules.AsNoTracking().ToList(), ruleSet is null ? null : (ruleSet.Version, JsonSerializer.Deserialize<EngineRules>(ruleSet.RulesJson)!));
    }

    public (Study Study, StudyState State) LoadStudy(string id)
    {
        using var db = factory.CreateDbContext();
        var row = db.Studies.AsNoTracking().First(s => s.Id == id);
        return Map(row, db.Clients.First(c => c.Id == row.ClientId).Name, db.Waves.AsNoTracking().Where(w => w.StudyId == id).ToList(),
            db.Artifacts.AsNoTracking().Where(a => a.StudyId == id).OrderBy(a => a.CreatedAt).ToList());
    }

    private (Study, StudyState) Map(StudyRow s, string client, IEnumerable<WaveRow> waves, IEnumerable<ResultArtifactRow> artifacts)
    {
        var study = new Study(s.Id, s.Name, s.ClientId, client, Enum.Parse<StudyModule>(s.Module), s.Source, s.DatasetKey)
        {
            Waves = [.. waves.OrderBy(w => w.Period, StringComparer.Ordinal).Select(w => new WaveInfo(w.Period, w.Cases, w.EffectiveBase))],
        };
        var state = JsonSerializer.Deserialize<StudyState>(s.StateJson, Json)!;
        state.Stamp = s.RowVersion;
        foreach (var a in artifacts) state.Artifacts[(a.Period, a.Kind)] = Map(a);
        return (study, state);
    }

    private Artifact Map(ResultArtifactRow a) => new(a.Kind, null, a.MediaType, a.FileName, a.Sha256, a.CreatedAt, a.RunKey) { Id = a.Id, Path = ArtifactPath(a.StudyId, a.Id), Size = a.Size };

    public void AddClient(Client client)
    {
        using var db = factory.CreateDbContext();
        db.Clients.Add(new ClientRow { Id = client.Id, Name = client.Name });
        db.SaveChanges();
    }

    public void AddStudy(Study s, StudyState state)
    {
        using var db = factory.CreateDbContext();
        var row = new StudyRow { Id = s.Id, ClientId = s.ClientId, Name = s.Name, Module = s.Module.ToString(), Source = s.Source, StateJson = Serialize(state), CreatedAt = DateTimeOffset.Now };
        db.Studies.Add(row);
        db.SaveChanges();
        state.Stamp = row.RowVersion;
    }

    public static string Serialize(StudyState state) { lock (state.Sync) return JsonSerializer.Serialize(state, Json); }

    /// <summary>Estado, olas y archivos nuevos en una sola transacción.</summary>
    public void SaveStudy(Study s, StudyState state)
    {
        using var db = factory.CreateDbContext();
        var row = new StudyRow { Id = s.Id, ClientId = s.ClientId, Name = s.Name, Module = "", Source = "", StateJson = "", RowVersion = state.Stamp };
        db.Studies.Attach(row);
        (row.StateJson, row.DatasetKey) = (Serialize(state), s.DatasetKey);
        db.Entry(row).Property(x => x.StateJson).IsModified = true;
        db.Entry(row).Property(x => x.DatasetKey).IsModified = true;
        var known = db.SourceFiles.Where(f => f.StudyId == s.Id).Select(f => f.Id).ToHashSet();
        db.SourceFiles.AddRange(state.Files.Where(f => !known.Contains(f.FileId)).DistinctBy(f => f.FileId).Select(f => new SourceFileRow
        {
            Id = f.FileId, ClientId = s.ClientId, StudyId = s.Id, Period = f.Wave, FileName = f.Upload.FileName, Size = f.Upload.Size, Sha256 = f.Upload.Sha256, UploadedAt = f.Upload.At, UploadedBy = f.Upload.User,
        }));
        var stored = db.Waves.Where(w => w.StudyId == s.Id).ToDictionary(w => w.Period);
        foreach (var gone in stored.Values.Where(w => s.Waves.All(x => x.Wave != w.Period))) db.Waves.Remove(gone);
        foreach (var w in s.Waves)
        {
            if (!stored.TryGetValue(w.Wave, out var wave)) db.Waves.Add(wave = new WaveRow { ClientId = s.ClientId, StudyId = s.Id, Period = w.Wave, SourceFileId = "" });
            (wave.SourceFileId, wave.Cases, wave.EffectiveBase) = (state.Files.First(f => f.Wave == w.Wave).FileId, w.Cases, w.Effective);
        }
        try { db.SaveChanges(); }
        catch (DbUpdateConcurrencyException) { throw new StaleStateException(); }
        state.Stamp = row.RowVersion;
    }

    private string ArtifactPath(string study, string id) => Path.Combine(root, "deliverables", study, id);

    public Artifact SaveArtifact(Study s, string wave, Artifact a)
    {
        var id = PlatformStore.NewId();
        var path = ArtifactPath(s.Id, id);
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        File.WriteAllBytes(path + ".tmp", a.Content);
        File.Move(path + ".tmp", path);
        using var db = factory.CreateDbContext();
        db.Artifacts.Add(new ResultArtifactRow
        {
            Id = id, ClientId = s.ClientId, StudyId = s.Id, Period = wave, Kind = a.Kind, FileName = a.FileName, MediaType = a.MediaType, Size = a.Size, Sha256 = a.Sha256, RunKey = a.RunKey, CreatedAt = a.CreatedAt,
        });
        db.SaveChanges();
        return a with { Id = id, Path = path, Bytes = null };
    }

    public void AddPublication(Study s, Publication p)
    {
        using var db = factory.CreateDbContext();
        foreach (var old in db.Publications.Where(x => x.StudyId == s.Id && x.Period == p.Wave && x.WithdrawnAt == null)) old.WithdrawnAt = p.At;
        db.Publications.Add(new PublicationRow
        {
            Id = p.Id, ClientId = s.ClientId, StudyId = s.Id, Period = p.Wave, PublishedAt = p.At, PublishedBy = p.By, Verbatims = p.Verbatims, LinkHours = p.LinkLifetime.TotalHours,
            SnapshotJson = JsonSerializer.Serialize((EngineQuery)p.Snapshot), QuotesJson = JsonSerializer.Serialize(p.Quotes), FilesJson = JsonSerializer.Serialize(p.Files.ToDictionary(f => f.Key, f => f.Value!.Id)),
        });
        db.SaveChanges();
    }

    public void Withdraw(string id)
    {
        using var db = factory.CreateDbContext();
        db.Publications.Where(p => p.Id == id && p.WithdrawnAt == null).ExecuteUpdate(x => x.SetProperty(p => p.WithdrawnAt, DateTimeOffset.Now));
    }

    public void AddLink(string hash, string client, string publication, string kind, string user, DateTimeOffset expires)
    {
        using var db = factory.CreateDbContext();
        db.Links.Where(l => l.ExpiresAt < DateTimeOffset.Now).ExecuteDelete();
        db.Links.Add(new DownloadLinkRow { TokenHash = hash, ClientId = client, PublicationId = publication, Kind = kind, UserId = user, ExpiresAt = expires });
        db.SaveChanges();
    }

    public DownloadLinkRow? FindLink(string hash)
    {
        using var db = factory.CreateDbContext();
        return db.Links.AsNoTracking().FirstOrDefault(l => l.TokenHash == hash);
    }

    public void SaveRules(IEnumerable<RuleSetting> rules, int version, EngineRules values)
    {
        using var db = factory.CreateDbContext();
        var stored = db.Rules.ToDictionary(r => r.Key);
        foreach (var r in rules)
        {
            if (!stored.TryGetValue(r.Key, out var row)) db.Rules.Add(row = new RuleSettingRow { Key = r.Key, Value = "", Status = "" });
            (row.Value, row.Status, row.ConfirmedBy, row.ConfirmedAt) = (r.Value, r.Status.ToString(), r.ConfirmedBy, r.ConfirmedAt);
        }
        if (!db.RuleSetVersions.Any(r => r.Version == version)) db.RuleSetVersions.Add(new RuleSetVersionRow { Version = version, RulesJson = JsonSerializer.Serialize(values), CreatedAt = DateTimeOffset.Now });
        db.SaveChanges();
    }

    public void AddAudit(AuditEvent e)
    {
        using var db = factory.CreateDbContext();
        db.Audit.Add(new AuditEventRow { At = e.At, UserName = e.User, Action = e.Action.Length > 500 ? e.Action[..500] : e.Action });
        db.SaveChanges();
    }

    public List<AuditEvent> ReadAudit(int take)
    {
        using var db = factory.CreateDbContext();
        return [.. db.Audit.AsNoTracking().OrderByDescending(a => a.Id).Take(take).Select(a => new AuditEvent(a.At, a.UserName, a.Action))];
    }

    public bool CanConnect() { using var db = factory.CreateDbContext(); return db.Database.CanConnect(); }

    /// <summary>Guarda el original tal como llegó y calcula su huella mientras lo recibe. Un par MDD y DDF comparte carpeta y huella.</summary>
    public async Task<(string FileId, string Sha256, long Size)> SaveOriginal(string study, IReadOnlyList<OriginalFile> files, CancellationToken ct)
    {
        var id = PlatformStore.NewId();
        var folder = Directory.CreateDirectory(Path.Combine(root, "studies", study, "files", id)).FullName;
        using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        long size = 0;
        try
        {
            var buffer = new byte[1 << 17];
            foreach (var original in files)
            {
                var path = Path.Combine(folder, "original" + original.Extension);
                await using (var content = original.Open())
                await using (var file = new FileStream(path, FileMode.CreateNew))
                {
                    for (int n; (n = await content.ReadAsync(buffer, ct)) > 0; size += n)
                    {
                        hash.AppendData(buffer, 0, n);
                        await file.WriteAsync(buffer.AsMemory(0, n), ct);
                    }
                }
                File.SetAttributes(path, FileAttributes.ReadOnly);
            }
            return (id, Convert.ToHexStringLower(hash.GetHashAndReset()), size);
        }
        catch { DeleteOriginal(study, id); throw; }
    }

    /// <summary>El original guardado, en el mismo orden en que se recibió: el MDD antes que el DDF.</summary>
    public IReadOnlyList<OriginalFile> Originals(string study, string file)
    {
        var folder = new DirectoryInfo(Path.Combine(root, "studies", study, "files", file));
        OriginalFile[] found = folder.Exists ? [.. folder.GetFiles("original.*").Select(f => new OriginalFile(f.Name, f.OpenRead)).OrderByDescending(f => f.Extension, StringComparer.Ordinal)] : [];
        return found.Length > 0 ? found : throw new EngineDataException("El archivo original ya no está en la carpeta de datos. Cárguelo otra vez.");
    }

    /// <summary>Solo para un archivo que no llegó a formar parte del estudio.</summary>
    public void DeleteOriginal(string study, string file)
    {
        var folder = Path.Combine(root, "studies", study, "files", file);
        if (!Directory.Exists(folder)) return;
        foreach (var f in Directory.GetFiles(folder)) File.SetAttributes(f, FileAttributes.Normal);
        Directory.Delete(folder, recursive: true);
    }
}
