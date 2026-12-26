using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Platform.Domain;
using Platform.Infrastructure;
using Platform.Web.Support;

namespace Platform.Web.Controllers;

[Authorize(Roles = Roles.Admin), Route("/administracion")]
public sealed class AdminController(PlatformStore store) : PageController
{
    [HttpGet("")]
    public IActionResult Index() => View(store);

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
        var text = "Fecha;Usuario;Acción\r\n" + string.Concat(store.Audit.Select(e => $"{Format.DateTime(e.At)};{Cell(e.User)};{Cell(e.Action)}\r\n"));
        return File([.. System.Text.Encoding.UTF8.Preamble, .. System.Text.Encoding.UTF8.GetBytes(text)], "text/csv; charset=utf-8", "auditoria.csv");
    }
}
