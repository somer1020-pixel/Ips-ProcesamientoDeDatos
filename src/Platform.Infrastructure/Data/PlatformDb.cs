using Microsoft.AspNetCore.Identity;
using Microsoft.AspNetCore.Identity.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Design;

namespace Platform.Infrastructure.Data;

/// <summary>Cuenta de una persona. La contraseña y el segundo factor los administra ASP.NET Core Identity.</summary>
public sealed class AppUser : IdentityUser
{
    public required string FullName { get; set; }
    public required string Role { get; set; }
    public string? ClientId { get; set; }
    public bool Active { get; set; } = true;
    public bool MustChangePassword { get; set; } = true;
    public DateTimeOffset? LastLogin { get; set; }
}

public sealed class ClientRow { public required string Id { get; set; } public required string Name { get; set; } }

public sealed class UserStudyAccessRow { public required string ClientId { get; set; } public required string UserId { get; set; } public required string StudyId { get; set; } }

public sealed class StudyRow
{
    public required string Id { get; set; }
    public required string ClientId { get; set; }
    public required string Name { get; set; }
    public required string Module { get; set; }
    public required string Source { get; set; }
    /// <summary>Versión vigente en el motor: depende del contenido, así que identifica datos y mapeo.</summary>
    public string? DatasetKey { get; set; }
    /// <summary>Mapeo, resoluciones, pesos, plan, libro de códigos y revisión, en JSON.</summary>
    public required string StateJson { get; set; }
    public DateTimeOffset CreatedAt { get; set; }
    public byte[] RowVersion { get; set; } = [];
}

public sealed class WaveRow
{
    public required string ClientId { get; set; }
    public required string StudyId { get; set; }
    public required string Period { get; set; }
    public required string SourceFileId { get; set; }
    public int Cases { get; set; }
    public double EffectiveBase { get; set; }
}

public sealed class SourceFileRow
{
    public required string Id { get; set; }
    public required string ClientId { get; set; }
    public required string StudyId { get; set; }
    public required string Period { get; set; }
    public required string FileName { get; set; }
    public long Size { get; set; }
    public required string Sha256 { get; set; }
    public DateTimeOffset UploadedAt { get; set; }
    public required string UploadedBy { get; set; }
}

public sealed class ResultArtifactRow
{
    public required string Id { get; set; }
    public required string ClientId { get; set; }
    public required string StudyId { get; set; }
    public required string Period { get; set; }
    public required string Kind { get; set; }
    public required string FileName { get; set; }
    public required string MediaType { get; set; }
    public long Size { get; set; }
    public required string Sha256 { get; set; }
    public required string RunKey { get; set; }
    public DateTimeOffset CreatedAt { get; set; }
}

public sealed class PublicationRow
{
    public required string Id { get; set; }
    public required string ClientId { get; set; }
    public required string StudyId { get; set; }
    public required string Period { get; set; }
    public DateTimeOffset PublishedAt { get; set; }
    public required string PublishedBy { get; set; }
    public bool Verbatims { get; set; }
    public double LinkHours { get; set; }
    /// <summary>Consulta congelada: versión de datos, reglas y pesos aprobados.</summary>
    public required string SnapshotJson { get; set; }
    public required string QuotesJson { get; set; }
    /// <summary>Tipo de entregable e identificador del archivo.</summary>
    public required string FilesJson { get; set; }
    public DateTimeOffset? WithdrawnAt { get; set; }
}

public sealed class DownloadLinkRow
{
    /// <summary>SHA-256 del token. El token nunca se guarda.</summary>
    public required string TokenHash { get; set; }
    public required string ClientId { get; set; }
    public required string PublicationId { get; set; }
    public required string Kind { get; set; }
    public required string UserId { get; set; }
    public DateTimeOffset ExpiresAt { get; set; }
}

public sealed class RuleSettingRow
{
    public required string Key { get; set; }
    public required string Value { get; set; }
    public required string Status { get; set; }
    public string? ConfirmedBy { get; set; }
    public DateTimeOffset? ConfirmedAt { get; set; }
}

/// <summary>Cada cambio de los límites numéricos crea una fila.</summary>
public sealed class RuleSetVersionRow { public int Version { get; set; } public required string RulesJson { get; set; } public DateTimeOffset CreatedAt { get; set; } }

public sealed class AuditEventRow { public long Id { get; set; } public DateTimeOffset At { get; set; } public required string UserName { get; set; } public required string Action { get; set; } }

public sealed class PlatformDb(DbContextOptions<PlatformDb> options) : IdentityUserContext<AppUser>(options)
{
    public DbSet<ClientRow> Clients => Set<ClientRow>();
    public DbSet<UserStudyAccessRow> StudyAccess => Set<UserStudyAccessRow>();
    public DbSet<StudyRow> Studies => Set<StudyRow>();
    public DbSet<WaveRow> Waves => Set<WaveRow>();
    public DbSet<SourceFileRow> SourceFiles => Set<SourceFileRow>();
    public DbSet<ResultArtifactRow> Artifacts => Set<ResultArtifactRow>();
    public DbSet<PublicationRow> Publications => Set<PublicationRow>();
    public DbSet<DownloadLinkRow> Links => Set<DownloadLinkRow>();
    public DbSet<RuleSettingRow> Rules => Set<RuleSettingRow>();
    public DbSet<RuleSetVersionRow> RuleSetVersions => Set<RuleSetVersionRow>();
    public DbSet<AuditEventRow> Audit => Set<AuditEventRow>();

    protected override void OnModelCreating(ModelBuilder b)
    {
        base.OnModelCreating(b);
        const int id = 16;
        b.Entity<AppUser>(e =>
        {
            e.Property(x => x.FullName).HasMaxLength(80);
            e.Property(x => x.Role).HasMaxLength(20);
            e.Property(x => x.ClientId).HasMaxLength(id);
            e.HasOne<ClientRow>().WithMany().HasForeignKey(x => x.ClientId).OnDelete(DeleteBehavior.Restrict);
            e.HasIndex(x => x.ClientId);
        });
        b.Entity<ClientRow>(e => { e.ToTable("Client"); e.Property(x => x.Id).HasMaxLength(id); e.Property(x => x.Name).HasMaxLength(80); e.HasIndex(x => x.Name).IsUnique(); });
        b.Entity<StudyRow>(e =>
        {
            e.ToTable("Study");
            e.Property(x => x.Id).HasMaxLength(id);
            e.Property(x => x.ClientId).HasMaxLength(id);
            e.Property(x => x.Name).HasMaxLength(80);
            e.Property(x => x.Module).HasMaxLength(3);
            e.Property(x => x.Source).HasMaxLength(10);
            e.Property(x => x.DatasetKey).HasMaxLength(40);
            e.Property(x => x.RowVersion).IsRowVersion();
            e.HasOne<ClientRow>().WithMany().HasForeignKey(x => x.ClientId).OnDelete(DeleteBehavior.Restrict);
            e.HasIndex(x => new { x.ClientId, x.Id });
        });
        b.Entity<UserStudyAccessRow>(e =>
        {
            e.ToTable("UserStudyAccess");
            e.HasKey(x => new { x.UserId, x.StudyId });
            e.Property(x => x.ClientId).HasMaxLength(id);
            e.Property(x => x.StudyId).HasMaxLength(id);
            e.HasOne<AppUser>().WithMany().HasForeignKey(x => x.UserId).OnDelete(DeleteBehavior.Cascade);
            e.HasOne<StudyRow>().WithMany().HasForeignKey(x => x.StudyId).OnDelete(DeleteBehavior.Cascade);
            e.HasIndex(x => new { x.ClientId, x.StudyId });
        });
        b.Entity<WaveRow>(e =>
        {
            e.ToTable("Wave");
            e.HasKey(x => new { x.StudyId, x.Period });
            e.Property(x => x.ClientId).HasMaxLength(id);
            e.Property(x => x.StudyId).HasMaxLength(id);
            e.Property(x => x.Period).HasMaxLength(6);
            e.Property(x => x.SourceFileId).HasMaxLength(id);
            e.HasOne<StudyRow>().WithMany().HasForeignKey(x => x.StudyId).OnDelete(DeleteBehavior.Restrict);
            e.HasOne<SourceFileRow>().WithMany().HasForeignKey(x => x.SourceFileId).OnDelete(DeleteBehavior.Restrict);
            e.HasIndex(x => new { x.ClientId, x.StudyId, x.Period });
        });
        b.Entity<SourceFileRow>(e =>
        {
            e.ToTable("SourceFile");
            e.Property(x => x.Id).HasMaxLength(id);
            e.Property(x => x.ClientId).HasMaxLength(id);
            e.Property(x => x.StudyId).HasMaxLength(id);
            e.Property(x => x.Period).HasMaxLength(6);
            e.Property(x => x.FileName).HasMaxLength(260);
            e.Property(x => x.Sha256).HasMaxLength(64);
            e.Property(x => x.UploadedBy).HasMaxLength(80);
            e.HasOne<StudyRow>().WithMany().HasForeignKey(x => x.StudyId).OnDelete(DeleteBehavior.Restrict);
            e.HasIndex(x => new { x.ClientId, x.StudyId, x.Sha256 });
        });
        b.Entity<ResultArtifactRow>(e =>
        {
            e.ToTable("ResultArtifact");
            e.Property(x => x.Id).HasMaxLength(id);
            e.Property(x => x.ClientId).HasMaxLength(id);
            e.Property(x => x.StudyId).HasMaxLength(id);
            e.Property(x => x.Period).HasMaxLength(6);
            e.Property(x => x.Kind).HasMaxLength(30);
            e.Property(x => x.FileName).HasMaxLength(80);
            e.Property(x => x.MediaType).HasMaxLength(120);
            e.Property(x => x.Sha256).HasMaxLength(64);
            e.Property(x => x.RunKey).HasMaxLength(64);
            e.HasOne<StudyRow>().WithMany().HasForeignKey(x => x.StudyId).OnDelete(DeleteBehavior.Restrict);
            e.HasIndex(x => new { x.ClientId, x.StudyId, x.Period, x.Kind });
        });
        b.Entity<PublicationRow>(e =>
        {
            e.ToTable("Publication");
            e.Property(x => x.Id).HasMaxLength(id);
            e.Property(x => x.ClientId).HasMaxLength(id);
            e.Property(x => x.StudyId).HasMaxLength(id);
            e.Property(x => x.Period).HasMaxLength(6);
            e.Property(x => x.PublishedBy).HasMaxLength(80);
            e.HasOne<StudyRow>().WithMany().HasForeignKey(x => x.StudyId).OnDelete(DeleteBehavior.Restrict);
            e.HasIndex(x => new { x.ClientId, x.StudyId, x.Period });
        });
        b.Entity<DownloadLinkRow>(e =>
        {
            e.ToTable("DownloadLink");
            e.HasKey(x => x.TokenHash);
            e.Property(x => x.TokenHash).HasMaxLength(64);
            e.Property(x => x.ClientId).HasMaxLength(id);
            e.Property(x => x.PublicationId).HasMaxLength(id);
            e.Property(x => x.Kind).HasMaxLength(30);
            e.Property(x => x.UserId).HasMaxLength(450);
            e.HasOne<PublicationRow>().WithMany().HasForeignKey(x => x.PublicationId).OnDelete(DeleteBehavior.Cascade);
            e.HasIndex(x => new { x.ClientId, x.ExpiresAt });
        });
        b.Entity<RuleSettingRow>(e => { e.ToTable("RuleSetting"); e.HasKey(x => x.Key); e.Property(x => x.Key).HasMaxLength(30); e.Property(x => x.Value).HasMaxLength(300); e.Property(x => x.Status).HasMaxLength(20); e.Property(x => x.ConfirmedBy).HasMaxLength(80); });
        b.Entity<RuleSetVersionRow>(e => { e.ToTable("RuleSetVersion"); e.HasKey(x => x.Version); e.Property(x => x.Version).ValueGeneratedNever(); });
        b.Entity<AuditEventRow>(e =>
        {
            // La base rechaza modificar o borrar un evento, aunque la aplicación tuviera un error.
            e.ToTable("AuditEvent", t => t.HasTrigger("TR_AuditEvent_SoloInsertar"));
            e.Property(x => x.UserName).HasMaxLength(80);
            e.Property(x => x.Action).HasMaxLength(500);
            e.HasIndex(x => x.At);
        });
    }
}

/// <summary>Solo para generar migraciones y el script SQL: no abre ninguna conexión.</summary>
public sealed class PlatformDbDesign : IDesignTimeDbContextFactory<PlatformDb>
{
    public PlatformDb CreateDbContext(string[] args) =>
        new(new DbContextOptionsBuilder<PlatformDb>().UseSqlServer("Server=(localdb)\\MSSQLLocalDB;Database=ProcesamientoDeDatos").Options);
}
