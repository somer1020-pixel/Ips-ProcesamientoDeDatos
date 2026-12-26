using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Platform.Domain;
using Platform.Infrastructure;
using Platform.Web.Support;

namespace Platform.Web.Controllers;

[Authorize(Roles = Roles.Admin), Route("/administracion")]
public sealed class AdminController(PlatformStore store, IServiceProvider services) : PageController
{
    [HttpGet("")]
    public IActionResult Index() => View(store);

    private AccountDirectory Accounts => services.GetService<AccountDirectory>() ?? throw new ResourceNotFoundException();
    private UserAccount Person(string id) => Accounts.Find(id) ?? throw new ResourceNotFoundException();

    [HttpPost("clientes")]
    public IActionResult AddClient(string? nombre)
    {
        nombre = nombre?.Trim();
        if (!store.Real) throw new ResourceNotFoundException();
        if (string.IsNullOrEmpty(nombre) || nombre.Length > 80 || store.Clients.Any(c => c.Name.Equals(nombre, StringComparison.CurrentCultureIgnoreCase))) Fail("Escriba un nombre de cliente que no exista, de hasta 80 caracteres.");
        else { store.AddClient(Shell.User, nombre); Notify($"Cliente «{nombre}» creado."); }
        return Back("/administracion#usuarios");
    }

    [HttpPost("usuarios")]
    public async Task<IActionResult> AddUser(string? nombre, string? correo, string? rol, string? cliente)
    {
        (nombre, correo) = (nombre?.Trim(), correo?.Trim());
        var role = rol is Roles.Admin or Roles.Processing or Roles.Analyst or Roles.Client ? rol : null;
        if (string.IsNullOrEmpty(nombre) || nombre.Length > 80 || correo is null || !new System.ComponentModel.DataAnnotations.EmailAddressAttribute().IsValid(correo) || role is null || role == Roles.Client && store.Clients.All(c => c.Id != cliente))
        {
            Fail("Escriba nombre y correo, y elija un rol. Una cuenta de cliente necesita su cliente.");
            return Back("/administracion#usuarios");
        }
        var (error, password) = await Accounts.Create(correo, nombre, role, cliente);
        if (error is not null) { Fail(error); return Back("/administracion#usuarios"); }
        store.Log(Shell.User.Name, $"Creó la cuenta de {nombre}, {role}");
        return ShowPassword(nombre, password!);
    }

    [HttpPost("usuarios/{persona}/restablecer")]
    public async Task<IActionResult> ResetUser(string persona)
    {
        var p = Person(persona);
        if (p.Id == Shell.User.Id) { Fail("Pida a otra persona que administre que restablezca su cuenta."); return Back("/administracion#usuarios"); }
        var password = await Accounts.Reset(p.Id);
        store.Log(Shell.User.Name, $"Restableció el acceso de {p.Name}");
        return ShowPassword(p.Name, password);
    }

    /// <summary>La contraseña temporal se muestra en esta respuesta y no se guarda ni se registra.</summary>
    private ViewResult ShowPassword(string name, string password) => View("Password", (name, password));

    [HttpPost("usuarios/{persona}/estado")]
    public async Task<IActionResult> SetActive(string persona, bool activa)
    {
        var p = Person(persona);
        if (p.Id == Shell.User.Id) Fail("No puede desactivar su propia cuenta.");
        else
        {
            await Accounts.SetActive(p.Id, activa);
            store.Log(Shell.User.Name, $"{(activa ? "Activó" : "Desactivó")} la cuenta de {p.Name}");
            Notify($"Cuenta de {p.Name} {(activa ? "activada" : "desactivada")}.");
        }
        return Back("/administracion#usuarios");
    }

    [HttpPost("usuarios/{persona}/estudios")]
    public async Task<IActionResult> SetStudies(string persona, List<string> estudios)
    {
        var p = Person(persona);
        if (p.Role is not (Roles.Processing or Roles.Analyst)) throw new ResourceNotFoundException();
        var chosen = store.StudiesFor(Shell.User).Where(s => estudios.Contains(s.Id)).ToList();
        await Accounts.SetAccess(p.Id, chosen);
        store.Log(Shell.User.Name, $"Asignó {chosen.Count} estudios a {p.Name}");
        Notify($"{p.Name} puede trabajar en {chosen.Count} {(chosen.Count == 1 ? "estudio" : "estudios")}.");
        return Back("/administracion#usuarios");
    }

    [HttpPost("reglas/{clave}")]
    public IActionResult Rule(string clave, string accion, string? texto, string? a, string? b, string? c)
    {
        var rule = store.RuleSettings.FirstOrDefault(r => r.Key == clave) ?? throw new ResourceNotFoundException();
        if (accion == "reabrir")
        {
            store.UpdateRule(clave, RuleStatus.Unconfirmed, null, null, Shell.User);
            store.Log(Shell.User.Name, $"Reabrió la regla {rule.Name}");
            return Back("/administracion#reglas");
        }
        if (rule.Editable)
        {
            // Registrar el texto no crea una fórmula: el indicador sigue sin calcular hasta programarlo y compararlo.
            texto = texto?.Trim();
            if (string.IsNullOrEmpty(texto) || texto.Length > 300) { Fail("Escriba la definición, de hasta 300 caracteres."); return Back("/administracion"); }
            store.UpdateRule(clave, RuleStatus.Unconfirmed, texto, null, Shell.User);
            store.Log(Shell.User.Name, $"Registró una definición para {rule.Name}");
            Notify("Definición registrada. El indicador sigue sin calcular hasta programarla y compararla con un resultado de referencia.");
            return Back("/administracion");
        }
        var rules = store.Rules;
        string? value = null;
        string? error = null;
        switch (clave)
        {
            case "min_base":
                if (Format.Parse(a) is >= 1 and <= 1000 and var min && min % 1 == 0 && min < rules.WarnBase) (rules, value) = (rules with { MinBase = (int)min }, $"Menos de {min:0}");
                else error = $"La base mínima debe ser un entero menor que {rules.WarnBase}.";
                break;
            case "warn_base":
                if (Format.Parse(a) is >= 1 and <= 1000 and var warn && warn % 1 == 0 && warn + 1 > rules.MinBase) (rules, value) = (rules with { WarnBase = (int)warn + 1 }, $"{rules.MinBase} a {warn:0}");
                else error = $"El tope de la advertencia debe ser un entero desde {rules.MinBase}.";
                break;
            case "weights":
                if (Format.Parse(a) is > 0 and var low && Format.Parse(b) is > 0 and <= 100 and var high && low < high && Format.Parse(c) is > 0 and < 1 and var tolerance)
                    (rules, value) = (rules with { WeightMin = low, WeightMax = high, Tolerance = tolerance }, $"{Format.Number(low, 2)} a {Format.Number(high, 2)} y {tolerance.ToString("0.##########", System.Globalization.CultureInfo.InvariantCulture).Replace('.', ',')}");
                else error = "Revise los límites: el mínimo debe ser positivo y menor que el máximo.";
                break;
        }
        if (error is not null) Fail(error);
        else
        {
            store.UpdateRule(clave, RuleStatus.Confirmed, value, rules, Shell.User);
            if (clave == "min_base") store.UpdateRule("warn_base", store.RuleSettings.First(r => r.Key == "warn_base").Status, $"{rules.MinBase} a {rules.WarnBase - 1}", null, Shell.User);
            store.Log(Shell.User.Name, $"Confirmó la regla {rule.Name}: {value ?? rule.Value}");
            Notify($"Regla confirmada: {rule.Name}.");
        }
        return Back("/administracion");
    }

    [HttpGet("auditoria.csv")]
    public IActionResult Audit()
    {
        static string Cell(string s) => $"\"{(s.Length > 0 && "=+-@".Contains(s[0]) ? "'" : "")}{s.Replace("\"", "\"\"")}\"";
        var text = "Fecha;Usuario;Acción\r\n" + string.Concat(store.Audit().Select(e => $"{Format.DateTime(e.At)};{Cell(e.User)};{Cell(e.Action)}\r\n"));
        return File([.. System.Text.Encoding.UTF8.Preamble, .. System.Text.Encoding.UTF8.GetBytes(text)], "text/csv; charset=utf-8", "auditoria.csv");
    }
}
