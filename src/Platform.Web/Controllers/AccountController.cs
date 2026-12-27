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

/// <summary>Acceso. En la demostración, contraseña y código comunes; con casos reales, cuentas individuales de <see cref="AccountDirectory"/>.</summary>
[AllowAnonymous]
public sealed class AccountController(IOptions<DemoOptions> demo, LoginGuard guard, PlatformStore store, IWebHostEnvironment environment, IServiceProvider services) : Controller
{
    private AccountDirectory? Accounts => services.GetService<AccountDirectory>();
    public const string PendingScheme = "Pendiente";
    private const string Rejected = "No pudimos validar los datos. Revise el correo y la contraseña, o espere 15 minutos si hizo varios intentos.";

    [HttpGet("/")]
    public IActionResult Home() => User.Identity?.IsAuthenticated == true ? Redirect(User.IsInRole(Roles.Client) ? "/portal" : "/estudios") : Redirect("/ingresar");

    [HttpGet("/ingresar")]
    public IActionResult Login(string? volver) => User.Identity?.IsAuthenticated == true ? Redirect("/") : Accounts is { Empty: true } ? Redirect("/configurar")
        : View("Login", new LoginModel(volver, "", null, demo.Value.Enabled && environment.IsDevelopment() ? demo.Value.Password : null));

    /// <summary>Primera cuenta de administración. Solo desde el mismo equipo y mientras no exista ninguna.</summary>
    private bool CanConfigure => Accounts is { Empty: true } && HttpContext.Connection.RemoteIpAddress is { } ip && System.Net.IPAddress.IsLoopback(ip);

    [HttpGet("/configurar")]
    public IActionResult Configure() => Accounts is not { Empty: true } ? Redirect("/ingresar") : CanConfigure ? View("Configure", new ConfigureModel("", "", null)) : View("Message", new MessageModel("Falta crear la cuenta de administración", "Abra esta página en el mismo servidor donde está instalada la aplicación.", null));

    [HttpPost("/configurar")]
    public async Task<IActionResult> Configure(string? nombre, string? correo, string? clave, string? repetir)
    {
        if (!CanConfigure) return Status(404);
        (nombre, correo) = ((nombre ?? "").Trim(), (correo ?? "").Trim());
        var error = nombre.Length is 0 or > 80 ? "Escriba su nombre." : clave != repetir ? "Las contraseñas no coinciden." : await Accounts!.CreateFirst(correo, nombre, clave ?? "");
        if (error is not null) return View("Configure", new ConfigureModel(nombre, correo, error));
        store.Log(nombre, "Creó la primera cuenta de administración");
        TempData["Aviso"] = "Cuenta creada. Ingrese para configurar su segundo factor.";
        return Redirect("/ingresar");
    }

    [HttpGet("/ingresar/nueva-clave")]
    public async Task<IActionResult> NewPassword(string? volver) => await Pending() is { } u && await Accounts!.StepOf(u.Id) == SignInStep.NewPassword ? View("NewPassword", new LoginModel(volver, "", null, null)) : Redirect("/ingresar");

    [HttpPost("/ingresar/nueva-clave")]
    public async Task<IActionResult> NewPassword(string? clave, string? repetir, string? volver)
    {
        if (await Pending() is not { } u || await Accounts!.StepOf(u.Id) != SignInStep.NewPassword) return Redirect("/ingresar");
        var error = clave != repetir ? "Las contraseñas no coinciden." : await Accounts!.ChangePassword(u.Id, clave ?? "");
        return error is null ? await Continue(u.Id, volver) : View("NewPassword", new LoginModel(volver, "", error, null));
    }

    [HttpGet("/ingresar/activar")]
    public async Task<IActionResult> Enroll(string? volver) => await Pending() is { } u && await Accounts!.Enrollment(u.Id) is { } e ? View("Enroll", new EnrollModel(volver, e.Key, Qr(e.Uri), null)) : Redirect("/ingresar");

    private static string Qr(string uri)
    {
        using var data = QRCoder.QRCodeGenerator.GenerateQrCode(uri, QRCoder.QRCodeGenerator.ECCLevel.M);
        return "data:image/png;base64," + Convert.ToBase64String(new QRCoder.PngByteQRCode(data).GetGraphic(6));
    }

    private async Task<IActionResult> Continue(string id, string? volver) => await Accounts!.StepOf(id) switch
    {
        SignInStep.NewPassword => RedirectToAction(nameof(NewPassword), new { volver }),
        SignInStep.Enroll => RedirectToAction(nameof(Enroll), new { volver }),
        SignInStep.Code => RedirectToAction(nameof(Code), new { volver }),
        _ => Redirect("/ingresar"),
    };

    [HttpPost("/ingresar")]
    public async Task<IActionResult> Login(string? correo, string? clave, string? volver)
    {
        correo = (correo ?? "").Trim();
        if (Accounts is { } accounts)
        {
            var (step, person) = await accounts.Password(correo, clave ?? "");
            if (step == SignInStep.Rejected)
            {
                Response.StatusCode = 401;
                return View("Login", new LoginModel(volver, correo, Rejected, null));
            }
            await HttpContext.SignInAsync(PendingScheme, new ClaimsPrincipal(new ClaimsIdentity([new Claim(ClaimTypes.NameIdentifier, person!.Id)], PendingScheme)));
            return await Continue(person.Id, volver);
        }
        var user = store.Users.FirstOrDefault(u => u.Email.Equals(correo, StringComparison.OrdinalIgnoreCase));
        var valid = Same(clave, demo.Value.Password);
        if (guard.Locked(correo) || user is null || !valid)
        {
            guard.Fail(correo);
            Response.StatusCode = 401;
            return View("Login", new LoginModel(volver, correo, Rejected, null));
        }
        await HttpContext.SignInAsync(PendingScheme, new ClaimsPrincipal(new ClaimsIdentity([new Claim(ClaimTypes.NameIdentifier, user.Id)], PendingScheme)));
        return RedirectToAction(nameof(Code), new { volver });
    }

    [HttpGet("/ingresar/codigo")]
    public async Task<IActionResult> Code(string? volver) =>
        await Pending() is null ? Redirect("/ingresar") : View("Code", new LoginModel(volver, "", null, demo.Value.Enabled && environment.IsDevelopment() ? demo.Value.Code : null));

    [HttpPost("/ingresar/codigo")]
    public async Task<IActionResult> Code(string? codigo, string? volver)
    {
        if (await Pending() is not { } user) return Redirect("/ingresar");
        if (Accounts is { } accounts)
        {
            var step = await accounts.StepOf(user.Id);
            if (step is not (SignInStep.Code or SignInStep.Enroll)) return await Continue(user.Id, volver);
            if (await accounts.Code(user.Id, (codigo ?? "").Replace(" ", "")) is { } person) return await Enter(person, volver);
            if (await accounts.StepOf(user.Id) == SignInStep.Rejected) { await HttpContext.SignOutAsync(PendingScheme); return Redirect("/ingresar"); }
            Response.StatusCode = 401;
            const string wrong = "El código no es válido. Revise que la hora del teléfono sea automática.";
            return step == SignInStep.Enroll && await accounts.Enrollment(user.Id) is { } e ? View("Enroll", new EnrollModel(volver, e.Key, Qr(e.Uri), wrong)) : View("Code", new LoginModel(volver, "", wrong, null));
        }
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
        user.LastLogin = DateTimeOffset.Now;
        return await Enter(user, volver);
    }

    private async Task<IActionResult> Enter(UserAccount user, string? volver)
    {
        await HttpContext.SignOutAsync(PendingScheme);
        var claims = new[] { new Claim(ClaimTypes.NameIdentifier, user.Id), new Claim(ClaimTypes.Name, user.Name), new Claim(ClaimTypes.Role, user.Role), new Claim("sello", user.Stamp) };
        await HttpContext.SignInAsync(new ClaimsPrincipal(new ClaimsIdentity(claims, CookieAuthenticationDefaults.AuthenticationScheme)));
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
            case Platform.Infrastructure.Data.StaleStateException e:
                Response.StatusCode = 409;
                return View("Message", new MessageModel("El estudio cambió mientras usted trabajaba", e.Message, id));
            case EngineUnavailableException e:
                Response.StatusCode = 503;
                return View("Message", new MessageModel(e.Message, "La primera vez descarga sus componentes y puede tardar unos minutos. Vuelva a cargar la página. Sus decisiones no se pierden.", id)
                {
                    // El detalle solo se muestra en el equipo de quien prueba, nunca en un servidor.
                    Details = environment.IsDevelopment() || environment.IsEnvironment("Local") ? services.GetRequiredService<EngineHost>().Recent : [],
                });
            default:
                Response.StatusCode = 500;
                return View("Message", new MessageModel("Ocurrió un error inesperado", "Vuelva a intentarlo. Si continúa, informe el código de registro.", id));
        }
    }

    private async Task<UserAccount?> Pending()
    {
        var result = await HttpContext.AuthenticateAsync(PendingScheme);
        return store.Users.FirstOrDefault(u => u.Id == result.Principal?.FindFirstValue(ClaimTypes.NameIdentifier));
    }

    private static bool Same(string? a, string b) => CryptographicOperations.FixedTimeEquals(SHA256.HashData(Encoding.UTF8.GetBytes(a ?? "")), SHA256.HashData(Encoding.UTF8.GetBytes(b)));
}

public sealed record LoginModel(string? ReturnUrl, string Email, string? Error, string? Hint);
public sealed record EnrollModel(string? ReturnUrl, string Key, string Qr, string? Error);
public sealed record ConfigureModel(string Name, string Email, string? Error);
public sealed record MessageModel(string Title, string Text, string? Code)
{
    public IReadOnlyList<string> Details { get; init; } = [];
}
