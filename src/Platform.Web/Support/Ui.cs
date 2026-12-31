using System.Text.Encodings.Web;
using System.Text.Json;
using Microsoft.AspNetCore.Html;
using Platform.Domain;

namespace Platform.Web.Support;

/// <summary>Piezas pequeñas de interfaz. Todo texto se codifica.</summary>
public static class Ui
{
    private static readonly JsonSerializerOptions Json = new() { PropertyNamingPolicy = JsonNamingPolicy.CamelCase, DefaultIgnoreCondition = System.Text.Json.Serialization.JsonIgnoreCondition.Never };

    // Trazos de Lucide.
    private static readonly Dictionary<string, string> Icons = new()
    {
        ["estudios"] = "M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8zM14 2v6h6M8 13h8M8 17h8",
        ["carga"] = "M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12",
        ["mapeo"] = "M9 11l3 3L22 4M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11",
        ["base"] = "M12 8c5 0 9-1.3 9-3s-4-3-9-3-9 1.3-9 3 4 3 9 3M3 5v14c0 1.7 4 3 9 3s9-1.3 9-3V5M3 12c0 1.7 4 3 9 3s9-1.3 9-3",
        ["registros"] = "M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6M10 11v6M14 11v6",
        ["cambios"] = "M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5M12 7v5l4 2",
        ["ponderacion"] = "m16 16 3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1ZM2 16l3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1ZM7 21h10M12 3v18M3 7h2c2 0 5-1 7-2 2 1 5 2 7 2h2",
        ["abiertas"] = "M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z",
        ["tablas"] = "M3 3h18v18H3zM3 9h18M9 9v12M15 9v12",
        ["autorizacion"] = "M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10M9 12l2 2 4-4",
        ["procesos"] = "M4 5h16M4 10h16M4 15h8M4 20h8M18 14v7M15.5 18.5 18 21l2.5-2.5",
        ["drivers"] = "M3 3v18h18M7 16l4-5 3 3 5-7",
        ["cex"] = "M22 12h-4l-3 9L9 3l-3 9H2",
        ["bht"] = "M5 21V11M12 21V4M19 21v-7",
        ["entregables"] = "M22 12h-6l-2 3h-4l-2-3H2M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z",
        ["admin"] = "M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8M22 21v-2a4 4 0 0 0-3-3.9M16 3.1a4 4 0 0 1 0 7.8",
        ["mas"] = "M12 5v14M5 12h14",
        ["salir"] = "M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9",
    };

    public static IHtmlContent Icon(string name, int size = 17) => new HtmlString(
        $"""<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="{Icons[name]}"></path></svg>""");

    public static IHtmlContent Badge(string kind, string text) => new HtmlString($"""<span class="b {kind}">{HtmlEncoder.Default.Encode(text)}</span>""");

    public static string Data(object spec) => JsonSerializer.Serialize(spec, Json);

    public static IHtmlContent Review(ReviewStatus s) => s switch
    {
        ReviewStatus.Approved => Badge("success", "Aprobado"),
        ReviewStatus.InReview => Badge("info", "En revisión"),
        ReviewStatus.Draft => Badge("neutral", "Borrador"),
        _ => Badge("neutral", "Sin generar"),
    };

    public static IHtmlContent Mapping(MappingStatus s) => s switch
    {
        MappingStatus.Approved => Badge("success", "Aprobada"),
        MappingStatus.Suggested => Badge("warning", "Sugerida"),
        MappingStatus.Rejected => Badge("danger", "Rechazada"),
        _ => Badge("neutral", "Sin concepto"),
    };

    public static IHtmlContent Coding(CodingStatus s) => s switch
    {
        CodingStatus.Reviewed => Badge("success", "Revisada"),
        CodingStatus.Coded => Badge("info", "Codificada"),
        CodingStatus.Suggested => Badge("warning", "Sugerida"),
        _ => Badge("neutral", "Pendiente"),
    };

    public static string Text(Resolution r) => r switch
    {
        Resolution.Equivalent => "Equivalente", Resolution.Recode => "Recodificar", Resolution.New => "Nueva", _ => "Discontinuada",
    };

    /// <summary>Blanco en cero, azul sobre lo esperado y naranja bajo lo esperado; satura en 12 puntos.</summary>
    public static string Diverging(double value)
    {
        var (r, g, b) = value >= 0 ? (51, 70, 184) : (208, 116, 31);
        var k = Math.Min(Math.Abs(value) / 12, 1) * 0.7;
        int Mix(int c) => (int)Math.Round(255 + (c - 255) * k);
        return $"rgb({Mix(r)}, {Mix(g)}, {Mix(b)})";
    }

    public static string DeltaText(Platform.Infrastructure.Delta? d, string? reference, string unit)
    {
        if (d is null) return "Sin periodo anterior para comparar";
        var level = d.Level == 0 ? "sin diferencia significativa" : $"{(d.Difference >= 0 ? "sube" : "baja")}, {d.Level}%";
        return $"{Format.Signed(d.Difference)} {unit} frente a {(reference is null ? "la ola anterior" : Period.KindOf(reference) == "wave" ? Format.Month(reference) : Format.Wave(reference))}: {level}";
    }
}
