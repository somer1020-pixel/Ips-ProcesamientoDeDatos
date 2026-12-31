using System.Security.Claims;
using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.Mvc.Filters;
using Platform.Domain;
using Platform.Infrastructure;
using Platform.Infrastructure.Data;

namespace Platform.Web.Support;

/// <summary>Recurso inexistente o ajeno. Siempre 404, sin distinguir uno de otro.</summary>
public sealed class ResourceNotFoundException : Exception;

/// <summary>Datos comunes de la página: persona, estudio actual, permisos y pendientes.</summary>
public sealed class Shell(IHttpContextAccessor accessor, PlatformStore store, JobQueue jobs)
{
    public const string StudyCookie = "pdd-estudio";
    private HttpContext Http => accessor.HttpContext!;

    public UserAccount User => TryUser ?? throw new InvalidOperationException("No hay una sesión iniciada.");
    public UserAccount? TryUser => store.Users.FirstOrDefault(u => u.Active && u.Id == Http.User.FindFirstValue(ClaimTypes.NameIdentifier));
    public bool CanProcess => User.Role is Roles.Admin or Roles.Processing;
    public bool CanDeliver => User.Role is Roles.Admin or Roles.Analyst;
    public bool Real => store.Real;
    public bool IsAdmin => User.Role == Roles.Admin;
    public Study? Study { get; private set; }
    public string? Wave { get; private set; }
    public IReadOnlyList<Study> Studies => store.StudiesFor(User);
    public int ActiveJobs => jobs.For(Studies.Select(s => s.Id)).Count(j => j.Active);

    /// <summary>Estudio de la ruta, el último visitado o el primero que sirva para el módulo pedido.</summary>
    public Study? Current(StudyModule? module = null)
    {
        bool Fits(Study s) => s.Waves.Count > 0 && (module is null || s.Module == module);
        if (Study is not null && Fits(Study)) return Study;
        if (Http.Request.Cookies[StudyCookie] is { } id && store.FindStudy(User, id) is { } last && Fits(last)) return last;
        return Studies.FirstOrDefault(Fits);
    }

    public int PendingMappings => CanProcess ? Studies.Sum(s => store.State(s).PendingMappings) : 0;
    public int PendingChanges => CanProcess ? Studies.Sum(s => store.State(s).PendingChanges) : 0;
    public int PendingReviews => CanDeliver ? Studies.Sum(ReviewsOf) : 0;

    public int ReviewsOf(Study s) => s.LastWave is null ? 0 : Deliverables.ForClient(s).Count(k => store.Deliverable(s, s.LastWave, k.Kind).Status is ReviewStatus.Draft or ReviewStatus.InReview);

    internal void Enter(string id, string? wave)
    {
        Study = store.FindStudy(User, id) ?? throw new ResourceNotFoundException();
        if (wave is not null)
        {
            var compact = wave.Length == 7 && wave[4] == '-' ? wave.Remove(4, 1) : "";
            Wave = Study.Waves.FirstOrDefault(w => w.Wave == compact)?.Wave ?? throw new ResourceNotFoundException();
        }
        Http.Response.Cookies.Append(StudyCookie, id, new CookieOptions { HttpOnly = true, SameSite = SameSiteMode.Lax, Secure = Http.Request.IsHttps, IsEssential = true });
    }
}

/// <summary>Resuelve {id} y {ola} en el servidor antes de cada acción, además de la política por rol.</summary>
public sealed class StudyAccessFilter(Shell shell, PlatformStore store) : IAsyncActionFilter
{
    public async Task OnActionExecutionAsync(ActionExecutingContext context, ActionExecutionDelegate next)
    {
        // Las páginas de ingreso y de error deben responder aunque el motor no esté disponible.
        if (context.HttpContext.User.Identity?.IsAuthenticated == true && context.RouteData.Values["controller"] is not "Account")
        {
            await store.EnsureReady(context.HttpContext.RequestAborted);
            var route = context.RouteData.Values;
            if (route["controller"] is not "Portal" && route.TryGetValue("id", out var id) && id is string study) shell.Enter(study, route["ola"] as string);
        }
        if (!store.Real || shell.Study is not { } current || HttpMethods.IsGet(context.HttpContext.Request.Method))
        {
            await next();
            return;
        }
        // Lo que la acción cambió en el estudio se guarda antes de responder. StudyWorkflow guarda por su cuenta.
        var state = store.State(current);
        var before = SqlStorage.Serialize(state);
        var done = await next();
        if (SqlStorage.Serialize(state) == before) return;
        if (done.Exception is null) store.Save(store.FindStudy(shell.User, current.Id)!, state);
        else store.Reload(current.Id);
    }
}

public sealed record DeliverableKind(string Kind, string Name, string Description, string FileName)
{
    /// <summary>Solo para el equipo: no se revisa ni se publica.</summary>
    public bool Internal { get; init; }
}

public static class Deliverables
{
    private static readonly DeliverableKind[] All =
    [
        new("excel_tables", "Tablas en Excel", "Una hoja por tabla, con índice", "tablas.xlsx"),
        new("excel_client", "Base cliente en Excel", "Una fila por encuesta, con etiquetas. Oculta lo definido en Autorización de datos", "base_cliente.xlsx"),
        new("spss", "Base procesada en SPSS", "Una fila por encuesta, con códigos, etiquetas, comentarios y peso. Solo para el equipo", "base_procesada.sav") { Internal = true },
        new("html", "Dashboard HTML", "Un archivo que funciona sin internet, solo resultados agregados", "dashboard.html"),
        new("pptx", "Presentación PowerPoint", "Láminas con textos automáticos por revisar", "presentacion.pptx"),
    ];

    public static IReadOnlyList<DeliverableKind> For(Study s) => s.Module == StudyModule.CEX ? All : [.. All.Where(k => k.Kind != "html")];
    /// <summary>Los que se revisan y se pueden publicar. La base SPSS tiene respuestas individuales y comentarios: no sale del equipo.</summary>
    public static IReadOnlyList<DeliverableKind> ForClient(Study s) => [.. For(s).Where(k => !k.Internal)];
    public static DeliverableKind? Find(string kind) => All.FirstOrDefault(k => k.Kind == kind);
}

public abstract class PageController : Controller
{
    protected Shell Shell => HttpContext.RequestServices.GetRequiredService<Shell>();
    protected Study Study => Shell.Study!;
    protected string Wave => Shell.Wave!;

    protected void Notify(string message) => TempData["Aviso"] = message;
    protected void Fail(string message) => TempData["Error"] = message;
    protected IActionResult Back(string path) => LocalRedirect(path);
}
