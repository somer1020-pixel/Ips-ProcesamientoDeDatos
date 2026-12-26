using System.Net;
using Microsoft.AspNetCore.Authentication.Cookies;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Options;
using Platform.Infrastructure;
using Platform.Web.Controllers;
using Platform.Web.Support;

var builder = WebApplication.CreateBuilder(args);
var demo = builder.Configuration.GetSection("Demo").Get<DemoOptions>() ?? new DemoOptions();
if (!demo.Enabled || demo.Password.Length < 8 || demo.Code.Length != 6)
    throw new InvalidOperationException("Esta versión solo funciona como demostración con datos sintéticos. Configure Demo:Enabled, Demo:Password (8 o más) y Demo:Code (6 dígitos).");

builder.Services.Configure<DemoOptions>(builder.Configuration.GetSection("Demo"));
builder.Services.AddOptions<EngineOptions>().Bind(builder.Configuration.GetSection("Engine"))
    .Validate(o => o.Key.Length >= 16, "Falta Engine:Key, de 16 o más caracteres.")
    .Validate(o => Uri.TryCreate(o.Url, UriKind.Absolute, out var u) && u.IsLoopback, "Engine:Url debe apuntar a este mismo equipo.").ValidateOnStart();
builder.Services.AddHttpClient<EngineClient>((sp, http) =>
{
    http.BaseAddress = new Uri(sp.GetRequiredService<IOptions<EngineOptions>>().Value.Url.TrimEnd('/') + "/");
    http.Timeout = TimeSpan.FromSeconds(60);
}).ConfigurePrimaryHttpMessageHandler(() => new SocketsHttpHandler { UseProxy = false });
builder.Services.AddSingleton<PlatformStore>();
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
app.Use(async (context, next) =>
{
    var h = context.Response.Headers;
    h.ContentSecurityPolicy = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'";
    h.XContentTypeOptions = "nosniff";
    h["Referrer-Policy"] = "same-origin";
    if (context.Request.Path.Value is { } p && !p.StartsWith("/lib") && !p.StartsWith("/css") && !p.StartsWith("/js") && !p.StartsWith("/fonts")) h.CacheControl = "no-cache, no-store";
    await next();
});
if (!app.Environment.IsDevelopment()) { app.UseHsts(); app.UseHttpsRedirection(); }
app.UseExceptionHandler("/error");
app.UseStatusCodePagesWithReExecute("/estado/{0}");
app.UseStaticFiles();
app.UseRouting();
app.UseAuthentication();
app.UseAuthorization();
app.MapControllers();
app.Run();

public partial class Program;
