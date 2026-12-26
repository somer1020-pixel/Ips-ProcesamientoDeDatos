using System.Collections.Concurrent;
using System.Diagnostics;
using System.Security.Claims;
using System.Security.Cryptography;
using System.Text;
using Microsoft.AspNetCore.Authentication;
using Microsoft.AspNetCore.Authentication.Cookies;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Diagnostics;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Options;
using Platform.Domain;
using Platform.Infrastructure;
using Platform.Web.Support;

namespace Platform.Web.Controllers;

public sealed class DemoOptions
{
    public bool Enabled { get; set; }
    public string Password { get; set; } = "";
    public string Code { get; set; } = "";
}

/// <summary>Bloqueo temporal tras cinco intentos fallidos, por correo. No revela si el correo existe.</summary>
public sealed class LoginGuard
{
    private const int Limit = 5;
    private static readonly TimeSpan Window = TimeSpan.FromMinutes(15);
    private readonly ConcurrentDictionary<string, (int Count, DateTimeOffset Until)> _failures = new(StringComparer.OrdinalIgnoreCase);

    public bool Locked(string email) => _failures.TryGetValue(email, out var f) && f.Count >= Limit && f.Until > DateTimeOffset.UtcNow;

    public void Fail(string email)
    {
        var now = DateTimeOffset.UtcNow;
        if (_failures.Count > 10_000) foreach (var (key, f) in _failures) if (f.Until < now) _failures.TryRemove(key, out _);
        _failures.AddOrUpdate(email, _ => (1, now + Window), (_, f) => f.Until < now ? (1, now + Window) : (f.Count + 1, now + Window));
    }

    public void Clear(string email) => _failures.TryRemove(email, out _);
}

/// <summary>Acceso de demostración con contraseña y código comunes. En la fase 1 lo reemplaza ASP.NET Core Identity con TOTP por persona.</summary>
[AllowAnonymous]
public sealed class AccountController(IOptions<DemoOptions> demo, LoginGuard guard, PlatformStore store, IWebHostEnvironment environment) : Controller
{
    public const string PendingScheme = "Pendiente";

    [HttpGet("/")]
    public IActionResult Home() => User.Identity?.IsAuthenticated == true ? Redirect(User.IsInRole(Roles.Client) ? "/portal" : "/estudios") : Redirect("/ingresar");

    [HttpGet("/ingresar")]
    public IActionResult Login(string? volver) => User.Identity?.IsAuthenticated == true ? Redirect("/") : View("Login", new LoginModel(volver, "", null, environment.IsDevelopment() ? demo.Value.Password : null));

    [HttpPost("/ingresar")]
    public async Task<IActionResult> Login(string? correo, string? clave, string? volver)
    {
        correo = (correo ?? "").Trim();
        var user = PlatformStore.Users.FirstOrDefault(u => u.Email.Equals(correo, StringComparison.OrdinalIgnoreCase));
        var valid = Same(clave, demo.Value.Password);
        if (guard.Locked(correo) || user is null || !valid)
        {
            guard.Fail(correo);
            Response.StatusCode = 401;
            return View("Login", new LoginModel(volver, correo, "No pudimos validar los datos. Revise el correo y la contraseña, o espere 15 minutos si hizo varios intentos.", null));
        }
        await HttpContext.SignInAsync(PendingScheme, new ClaimsPrincipal(new ClaimsIdentity([new Claim(ClaimTypes.NameIdentifier, user.Id)], PendingScheme)));
        return RedirectToAction(nameof(Code), new { volver });
    }

    [HttpGet("/ingresar/codigo")]
    public async Task<IActionResult> Code(string? volver) =>
        await Pending() is null ? Redirect("/ingresar") : View("Code", new LoginModel(volver, "", null, environment.IsDevelopment() ? demo.Value.Code : null));

    [HttpPost("/ingresar/codigo")]
    public async Task<IActionResult> Code(string? codigo, string? volver)
    {
        if (await Pending() is not { } user) return Redirect("/ingresar");
        if (guard.Locked(user.Email) || !Same(codigo?.Trim(), demo.Value.Code))
        {
            guard.Fail(user.Email);
            if (guard.Locked(user.Email))
            {
                await HttpContext.SignOutAsync(PendingScheme);
                return Redirect("/ingresar");
            }
            Response.StatusCode = 401;
            return View("Code", new LoginModel(volver, "", "El código no es válido.", null));
        }
        guard.Clear(user.Email);
        await HttpContext.SignOutAsync(PendingScheme);
        var claims = new[] { new Claim(ClaimTypes.NameIdentifier, user.Id), new Claim(ClaimTypes.Name, user.Name), new Claim(ClaimTypes.Role, user.Role) };
        await HttpContext.SignInAsync(new ClaimsPrincipal(new ClaimsIdentity(claims, CookieAuthenticationDefaults.AuthenticationScheme)));
        user.LastLogin = DateTimeOffset.Now;
        store.Log(user.Name, "Ingresó");
        return Url.IsLocalUrl(volver) ? LocalRedirect(volver) : Redirect(user.Role == Roles.Client ? "/portal" : "/estudios");
    }

    [HttpPost("/salir")]
    public async Task<IActionResult> Logout()
    {
        await HttpContext.SignOutAsync();
        return Redirect("/ingresar");
    }

    [HttpGet("/sin-permiso")]
    public IActionResult Denied() => Status(403);

    [Route("/estado/{code:int}")]
    public IActionResult Status(int code)
    {
        Response.StatusCode = code;
        var (title, text) = code switch
        {
            403 => ("Su rol no permite usar esta página", "Pida acceso a la persona que administra la plataforma."),
            404 => ("No encontramos lo que busca", "Revise la dirección o vuelva al inicio."),
            400 => ("No pudimos procesar el formulario", "Vuelva a cargar la página e inténtelo otra vez."),
            _ => ("No pudimos completar la solicitud", "Vuelva al inicio e inténtelo otra vez."),
        };
        return View("Message", new MessageModel(title, text, null));
    }

    [Route("/error")]
    public IActionResult Error()
    {
        var error = HttpContext.Features.Get<IExceptionHandlerPathFeature>();
        if (error?.Error is ResourceNotFoundException)
        {
            if (User.Identity?.IsAuthenticated == true) store.Log("Sistema", $"Rechazó acceso de {User.Identity.Name} a un recurso inexistente o ajeno");
            return Status(404);
        }
        var id = Activity.Current?.TraceId.ToString()[..12] ?? HttpContext.TraceIdentifier;
        HttpContext.RequestServices.GetRequiredService<ILogger<AccountController>>().LogError(error?.Error, "Error {Codigo} en {Ruta}", id, error?.Path);
        switch (error?.Error)
        {
            case EngineDataException e:
                Response.StatusCode = 422;
                return View("Message", new MessageModel("No se pudo calcular el resultado", e.Message, id));
            case EngineUnavailableException e:
                Response.StatusCode = 503;
                return View("Message", new MessageModel(e.Message, "Compruebe que el motor esté iniciado y vuelva a cargar la página. Sus decisiones no se pierden.", id));
            default:
                Response.StatusCode = 500;
                return View("Message", new MessageModel("Ocurrió un error inesperado", "Vuelva a intentarlo. Si continúa, informe el código de registro.", id));
        }
    }

    private async Task<UserAccount?> Pending()
    {
        var result = await HttpContext.AuthenticateAsync(PendingScheme);
        return PlatformStore.Users.FirstOrDefault(u => u.Id == result.Principal?.FindFirstValue(ClaimTypes.NameIdentifier));
    }

    private static bool Same(string? a, string b) => CryptographicOperations.FixedTimeEquals(SHA256.HashData(Encoding.UTF8.GetBytes(a ?? "")), SHA256.HashData(Encoding.UTF8.GetBytes(b)));
}

public sealed record LoginModel(string? ReturnUrl, string Email, string? Error, string? Hint);
public sealed record MessageModel(string Title, string Text, string? Code);
