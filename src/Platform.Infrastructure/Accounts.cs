using Microsoft.AspNetCore.Identity;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.DependencyInjection;
using Platform.Domain;
using Platform.Infrastructure.Data;

namespace Platform.Infrastructure;

public enum SignInStep { Rejected, Code, NewPassword, Enroll }

/// <summary>Cuentas individuales con ASP.NET Core Identity: contraseña propia, código TOTP propio y bloqueo por intentos.</summary>
public sealed class AccountDirectory(IServiceScopeFactory scopes, PlatformStore store)
{
    private const string Issuer = "ProcesamientoDeDatos";
    private static readonly PasswordHasher<AppUser> Hasher = new();
    private static readonly AppUser Nobody = new() { FullName = "", Role = "" };
    private static readonly string Dummy = Hasher.HashPassword(Nobody, "sin-cuenta");

    private async Task<T> With<T>(Func<UserManager<AppUser>, PlatformDb, Task<T>> run)
    {
        await using var scope = scopes.CreateAsyncScope();
        return await run(scope.ServiceProvider.GetRequiredService<UserManager<AppUser>>(), scope.ServiceProvider.GetRequiredService<PlatformDb>());
    }

    public Task Refresh() => With(async (_, db) =>
    {
        var clients = await db.Clients.AsNoTracking().ToDictionaryAsync(c => c.Id, c => c.Name);
        var studies = await db.Studies.AsNoTracking().ToDictionaryAsync(s => s.Id, s => s.Name);
        var access = (await db.StudyAccess.AsNoTracking().ToListAsync()).ToLookup(a => a.UserId, a => a.StudyId);
        store.Users = [.. (await db.Users.AsNoTracking().OrderBy(u => u.FullName).ToListAsync()).Select(u => Map(u, u.ClientId is null ? null : clients[u.ClientId], [.. access[u.Id]], studies))];
        return true;
    });

    private static UserAccount Map(AppUser u, string? client, List<string> access, Dictionary<string, string> studies)
    {
        var scope = u.Role == Roles.Admin ? "Todos los clientes" : u.Role == Roles.Client ? $"{client}, solo publicado" : access.Count == 0 ? "Sin estudios asignados" : string.Join(", ", access.Select(a => studies[a]).Order());
        var words = u.FullName.Split(' ', StringSplitOptions.RemoveEmptyEntries);
        var initials = string.Concat(words.Take(2).Select(w => char.ToUpperInvariant(w[0])));
        var factor = !u.Active ? "Desactivada" : u.TwoFactorEnabled ? "Activo" : "Pendiente";
        return new UserAccount(u.Id, u.FullName, initials, u.Email!, u.Role, u.ClientId, access, scope, factor) { Active = u.Active, Stamp = u.SecurityStamp!, LastLogin = u.LastLogin };
    }

    public UserAccount? Find(string? id) => store.Users.FirstOrDefault(u => u.Id == id);
    public bool Empty => store.Users.Count == 0;

    /// <summary>No informa si el correo existe ni si está bloqueado. Una cuenta inexistente tarda lo mismo.</summary>
    public Task<(SignInStep Step, UserAccount? User)> Password(string email, string password) => With<(SignInStep, UserAccount?)>(async (users, _) =>
    {
        var user = await users.FindByEmailAsync(email);
        if (user is null || !user.Active)
        {
            Hasher.VerifyHashedPassword(Nobody, Dummy, password);
            return (SignInStep.Rejected, null);
        }
        var valid = await users.CheckPasswordAsync(user, password);
        if (await users.IsLockedOutAsync(user)) return (SignInStep.Rejected, null);
        if (!valid)
        {
            await users.AccessFailedAsync(user);
            return (SignInStep.Rejected, null);
        }
        return (Next(user), Find(user.Id));
    });

    private static SignInStep Next(AppUser u) => u.MustChangePassword ? SignInStep.NewPassword : u.TwoFactorEnabled ? SignInStep.Code : SignInStep.Enroll;

    public Task<SignInStep> StepOf(string id) => With(async (users, _) => await users.FindByIdAsync(id) is { Active: true } u && !await users.IsLockedOutAsync(u) ? Next(u) : SignInStep.Rejected);

    public Task<string?> ChangePassword(string id, string password) => With<string?>(async (users, _) =>
    {
        var user = (await users.FindByIdAsync(id))!;
        if (!user.MustChangePassword) return "La contraseña ya se cambió.";
        if (await users.CheckPasswordAsync(user, password)) return "Elija una contraseña distinta de la temporal.";
        var result = await users.ResetPasswordAsync(user, await users.GeneratePasswordResetTokenAsync(user), password);
        if (!result.Succeeded) return Explain(result);
        user.MustChangePassword = false;
        await users.UpdateAsync(user);
        await Refresh();
        return null;
    });

    /// <summary>Clave para la aplicación de autenticación. Solo se muestra mientras el segundo factor no esté activo.</summary>
    public Task<(string Key, string Uri)?> Enrollment(string id) => With<(string, string)?>(async (users, _) =>
    {
        var user = (await users.FindByIdAsync(id))!;
        if (Next(user) != SignInStep.Enroll) return null;
        var key = await users.GetAuthenticatorKeyAsync(user);
        if (string.IsNullOrEmpty(key))
        {
            await users.ResetAuthenticatorKeyAsync(user);
            key = await users.GetAuthenticatorKeyAsync(user);
            await Refresh();
        }
        return (key!, $"otpauth://totp/{Issuer}:{Uri.EscapeDataString(user.Email!)}?secret={key}&issuer={Issuer}&digits=6");
    });

    /// <summary>Comprueba el código y, la primera vez, activa el segundo factor.</summary>
    public Task<UserAccount?> Code(string id, string code) => With<UserAccount?>(async (users, _) =>
    {
        var user = await users.FindByIdAsync(id);
        if (user is null || !user.Active || user.MustChangePassword || await users.IsLockedOutAsync(user)) return null;
        if (!await users.VerifyTwoFactorTokenAsync(user, TokenOptions.DefaultAuthenticatorProvider, code))
        {
            await users.AccessFailedAsync(user);
            return null;
        }
        if (!user.TwoFactorEnabled) await users.SetTwoFactorEnabledAsync(user, true);
        await users.ResetAccessFailedCountAsync(user);
        user.LastLogin = DateTimeOffset.Now;
        await users.UpdateAsync(user);
        await Refresh();
        return Find(id);
    });

    private static string Explain(IdentityResult r) => r.Errors.Any(e => e.Code.StartsWith("Password", StringComparison.Ordinal))
        ? $"La contraseña debe tener al menos {MinimumLength} caracteres y combinar mayúsculas, minúsculas y números."
        : r.Errors.Any(e => e.Code.StartsWith("Duplicate", StringComparison.Ordinal)) ? "Ya existe una cuenta con ese correo." : "Revise el correo y el nombre.";

    public const int MinimumLength = 12;

    /// <summary>Contraseña de un solo uso: se muestra una vez y hay que cambiarla al ingresar.</summary>
    private static string Temporary()
    {
        const string letters = "abcdefghjkmnpqrstuvwxyz", capitals = "ABCDEFGHJKMNPQRSTUVWXYZ", digits = "23456789";
        return string.Join('-', Enumerable.Range(0, 4).Select(_ => System.Security.Cryptography.RandomNumberGenerator.GetString(letters + capitals, 3) + System.Security.Cryptography.RandomNumberGenerator.GetString(digits, 1)))
            + System.Security.Cryptography.RandomNumberGenerator.GetString(capitals, 1) + System.Security.Cryptography.RandomNumberGenerator.GetString(letters, 1);
    }

    /// <summary>La primera cuenta de administración elige su contraseña. Solo funciona con la base sin cuentas.</summary>
    public Task<string?> CreateFirst(string email, string name, string password) => With<string?>(async (users, db) =>
    {
        var error = await db.Database.CreateExecutionStrategy().ExecuteAsync(async () =>
        {
            await using var transaction = await db.Database.BeginTransactionAsync(System.Data.IsolationLevel.Serializable);
            if (await db.Users.AnyAsync()) return "Ya existe una cuenta de administración.";
            var result = await users.CreateAsync(new AppUser { UserName = email, Email = email, FullName = name, Role = Roles.Admin, MustChangePassword = false, LockoutEnabled = true }, password);
            if (!result.Succeeded) return Explain(result);
            await transaction.CommitAsync();
            return null;
        });
        if (error is not null) return error;
        await Refresh();
        return null;
    });

    public Task<(string? Error, string? Password)> Create(string email, string name, string role, string? client) => With<(string?, string?)>(async (users, _) =>
    {
        var password = Temporary();
        var result = await users.CreateAsync(new AppUser { UserName = email, Email = email, FullName = name, Role = role, ClientId = role == Roles.Client ? client : null, LockoutEnabled = true }, password);
        if (!result.Succeeded) return (Explain(result), null);
        await Refresh();
        return (null, password);
    });

    /// <summary>Contraseña temporal y segundo factor nuevos. Cierra las sesiones abiertas.</summary>
    public Task<string> Reset(string id) => With(async (users, _) =>
    {
        var user = (await users.FindByIdAsync(id))!;
        var password = Temporary();
        await users.ResetPasswordAsync(user, await users.GeneratePasswordResetTokenAsync(user), password);
        await users.SetTwoFactorEnabledAsync(user, false);
        await users.ResetAuthenticatorKeyAsync(user);
        await users.SetLockoutEndDateAsync(user, null);
        await users.ResetAccessFailedCountAsync(user);
        user.MustChangePassword = true;
        await users.UpdateSecurityStampAsync(user);
        await Refresh();
        return password;
    });

    public Task SetActive(string id, bool active) => With(async (users, _) =>
    {
        var user = (await users.FindByIdAsync(id))!;
        user.Active = active;
        await users.UpdateSecurityStampAsync(user);
        await Refresh();
        return true;
    });

    public Task SetAccess(string id, IReadOnlyCollection<Study> studies) => With(async (_, db) =>
    {
        var current = await db.StudyAccess.Where(a => a.UserId == id).ToListAsync();
        db.StudyAccess.RemoveRange(current.Where(a => studies.All(s => s.Id != a.StudyId)));
        db.StudyAccess.AddRange(studies.Where(s => current.All(a => a.StudyId != s.Id)).Select(s => new UserStudyAccessRow { UserId = id, StudyId = s.Id, ClientId = s.ClientId }));
        await db.SaveChangesAsync();
        await Refresh();
        return true;
    });
}
