using System.Globalization;
using System.Net;
using System.Security.Claims;
using Microsoft.AspNetCore.Authentication;
using Microsoft.AspNetCore.Authentication.Cookies;
using Microsoft.AspNetCore.DataProtection;
using Microsoft.AspNetCore.Identity;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Options;
using Platform.Infrastructure;
using Platform.Infrastructure.Data;
using Platform.Web.Controllers;
using Platform.Web.Support;

// Los formatos en español los da Format; el idioma del servidor no cambia ninguna cifra.
CultureInfo.DefaultThreadCurrentCulture = CultureInfo.DefaultThreadCurrentUICulture = CultureInfo.CurrentCulture = CultureInfo.InvariantCulture;
var builder = WebApplication.CreateBuilder(args);
var demo = builder.Configuration.GetSection("Demo").Get<DemoOptions>() ?? new DemoOptions();
var connection = builder.Configuration.GetConnectionString("Platform");
var root = Environment.ExpandEnvironmentVariables(builder.Configuration["Storage:Root"] ?? "");
if (demo.Enabled)
{
    if (demo.Password.Length < 8 || demo.Code.Length != 6) throw new InvalidOperationException("La demostración necesita Demo:Password (8 o más) y Demo:Code (6 dígitos).");
    if (builder.Environment.IsProduction()) throw new InvalidOperationException("La demostración usa una contraseña común y no se permite en producción. Quite Demo:Enabled.");
}
else if (string.IsNullOrWhiteSpace(connection) || !Path.IsPathFullyQualified(root))
    throw new InvalidOperationException("Para trabajar con casos reales configure ConnectionStrings:Platform (SQL Server) y Storage:Root (ruta completa de la carpeta de datos, fuera del sitio web).");
else if (Path.GetFullPath(root).StartsWith(Path.GetFullPath(builder.Environment.ContentRootPath), StringComparison.OrdinalIgnoreCase))
    throw new InvalidOperationException("Storage:Root no puede estar dentro de la carpeta del sitio web.");

builder.Services.Configure<DemoOptions>(builder.Configuration.GetSection("Demo"));
builder.Services.AddOptions<EngineOptions>().Bind(builder.Configuration.GetSection("Engine"))
    .PostConfigure(o =>
    {
        EngineHost.Prepare(o);
        if (!demo.Enabled) o.DataRoot = o.WorkFolder = root;
    })
    .Validate(o => o.Key.Length >= 16, "Falta Engine:Key, de 16 o más caracteres.")
    .Validate(o => Uri.TryCreate(o.Url, UriKind.Absolute, out var u) && u.IsLoopback, "Engine:Url debe apuntar a este mismo equipo.").ValidateOnStart();
builder.Services.AddHttpClient<EngineClient>((sp, http) =>
{
    http.BaseAddress = new Uri(sp.GetRequiredService<IOptions<EngineOptions>>().Value.Url.TrimEnd('/') + "/");
    http.Timeout = demo.Enabled ? TimeSpan.FromSeconds(60) : TimeSpan.FromMinutes(10);
}).ConfigurePrimaryHttpMessageHandler(() => new SocketsHttpHandler { UseProxy = false });
if (!demo.Enabled)
{
    Directory.CreateDirectory(root);
    builder.Services.AddDbContextFactory<PlatformDb>(o => o.UseSqlServer(connection, s => s.EnableRetryOnFailure(3)));
    builder.Services.AddSingleton(sp => new SqlStorage(sp.GetRequiredService<IDbContextFactory<PlatformDb>>(), Path.GetFullPath(root)));
    builder.Services.AddSingleton<StudyWorkflow>();
    builder.Services.AddSingleton<AccountDirectory>();
    builder.Services.AddIdentityCore<AppUser>(o =>
    {
        o.User.RequireUniqueEmail = true;
        o.Password.RequiredLength = AccountDirectory.MinimumLength;
        o.Password.RequireNonAlphanumeric = false;
        o.Lockout.MaxFailedAccessAttempts = 5;
        o.Lockout.DefaultLockoutTimeSpan = TimeSpan.FromMinutes(15);
    }).AddEntityFrameworkStores<PlatformDb>().AddDefaultTokenProviders();
    var keys = builder.Services.AddDataProtection().SetApplicationName("ProcesamientoDeDatos").PersistKeysToFileSystem(new DirectoryInfo(Path.Combine(root, "keys")));
    if (OperatingSystem.IsWindows()) keys.ProtectKeysWithDpapi(protectToLocalMachine: true);
}
builder.Services.AddSingleton<PlatformStore>();
builder.Services.AddSingleton<EngineHost>();
builder.Services.AddHostedService(sp => sp.GetRequiredService<EngineHost>());
builder.Services.AddSingleton<EngineProcess>();
builder.Services.AddSingleton<JobQueue>();
builder.Services.AddHostedService<JobWorker>();
builder.Services.AddSingleton<LoginGuard>();
builder.Services.AddHttpContextAccessor();
builder.Services.AddScoped<Shell>();
builder.Services.AddScoped<DeliverableService>();
builder.Services.AddControllersWithViews(o =>
{
    o.Filters.Add<StudyAccessFilter>();
    o.Filters.Add(new AutoValidateAntiforgeryTokenAttribute());
});
builder.Services.AddAntiforgery(o => o.Cookie.Name = "pdd-formulario");

var idle = TimeSpan.FromMinutes(builder.Configuration.GetValue("Session:IdleMinutes", 15));
builder.Services.AddAuthentication(CookieAuthenticationDefaults.AuthenticationScheme)
    .AddCookie(o =>
    {
        o.Cookie.Name = "pdd-sesion";
        o.Cookie.SameSite = SameSiteMode.Lax;
        o.LoginPath = "/ingresar";
        o.AccessDeniedPath = "/sin-permiso";
        o.ReturnUrlParameter = "volver";
        o.ExpireTimeSpan = idle;
        o.SlidingExpiration = true;
        // La actualización automática de trabajos no cuenta como actividad de la persona.
        o.Events.OnCheckSlidingExpiration = c => { if (c.Request.Path.StartsWithSegments("/trabajos")) c.ShouldRenew = false; return Task.CompletedTask; };
        // Desactivar una cuenta, restablecerla o cambiar su contraseña cierra sus sesiones.
        o.Events.OnValidatePrincipal = async c =>
        {
            var user = c.HttpContext.RequestServices.GetRequiredService<PlatformStore>().Users.FirstOrDefault(u => u.Id == c.Principal?.FindFirstValue(ClaimTypes.NameIdentifier));
            if (user is { Active: true } && user.Stamp == (c.Principal!.FindFirstValue("sello") ?? "")) return;
            c.RejectPrincipal();
            await c.HttpContext.SignOutAsync();
        };
        o.Events.OnRedirectToLogin = c =>
        {
            if (c.Request.Headers.ContainsKey("HX-Request")) { c.Response.StatusCode = 401; c.Response.Headers["HX-Redirect"] = "/ingresar"; }
            else c.Response.Redirect(c.RedirectUri);
            return Task.CompletedTask;
        };
    })
    .AddCookie(AccountController.PendingScheme, o => { o.Cookie.Name = "pdd-codigo"; o.Cookie.SameSite = SameSiteMode.Strict; o.ExpireTimeSpan = TimeSpan.FromMinutes(5); o.SlidingExpiration = false; });
builder.Services.AddAuthorization();

var app = builder.Build();
if (!demo.Enabled)
{
    if (app.Configuration.GetValue("Database:Migrate", false))
    {
        await using var db = await app.Services.GetRequiredService<IDbContextFactory<PlatformDb>>().CreateDbContextAsync();
        try { await db.Database.MigrateAsync(); }
        catch (Microsoft.Data.SqlClient.SqlException e) { throw new InvalidOperationException("No se pudo abrir la base de datos. Compruebe que SQL Server esté instalado e iniciado, y la conexión de ConnectionStrings:Platform. En Visual Studio, instale el componente «SQL Server Express LocalDB».", e); }
    }
    var accounts = app.Services.GetRequiredService<AccountDirectory>();
    await accounts.Refresh();
    if (args is ["restablecer", var email])
    {
        // Recuperación desde el servidor cuando quien administra pierde su segundo factor.
        var user = app.Services.GetRequiredService<PlatformStore>().Users.FirstOrDefault(u => u.Email.Equals(email, StringComparison.OrdinalIgnoreCase));
        Console.WriteLine(user is null ? "No existe una cuenta con ese correo." : $"Contraseña temporal: {await accounts.Reset(user.Id)}");
        return;
    }
}
app.Use(async (context, next) =>
{
    var h = context.Response.Headers;
    h.ContentSecurityPolicy = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'";
    h.XContentTypeOptions = "nosniff";
    h["Referrer-Policy"] = "same-origin";
    if (context.Request.Path.Value is { } p && !p.StartsWith("/lib") && !p.StartsWith("/css") && !p.StartsWith("/js") && !p.StartsWith("/fonts")) h.CacheControl = "no-cache, no-store";
    await next();
});
if (!app.Environment.IsDevelopment() && !app.Environment.IsEnvironment("Local")) { app.UseHsts(); app.UseHttpsRedirection(); }
app.UseExceptionHandler("/error");
app.UseStatusCodePagesWithReExecute("/estado/{0}");
app.UseStaticFiles();
app.UseRouting();
app.UseAuthentication();
app.UseAuthorization();
app.MapControllers();
app.MapGet("/salud", async (EngineClient engine, IServiceProvider services, CancellationToken ct) =>
{
    try
    {
        await engine.Health(ct);
        return services.GetService<SqlStorage>() is { } sql && !sql.CanConnect() ? Results.StatusCode(503) : Results.Text("ok");
    }
    catch (EngineUnavailableException) { return Results.StatusCode(503); }
});
app.Run();

public partial class Program;
