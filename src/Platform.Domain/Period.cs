namespace Platform.Domain;

/// <summary>
/// Un periodo se identifica con seis caracteres: 202611 es una ola, 2026T4 un trimestre y 3M2611 los tres meses que terminan en 2026-11.
/// Con ese código se guardan su peso, sus entregables y su publicación. El motor usa los mismos (core/waves.py).
/// </summary>
public static class Period
{
    public static readonly IReadOnlyList<(string Kind, string Name)> All =
        [("wave", "Ola"), ("q", "Trimestre fijo"), ("m3", "Trimestre móvil"), ("m6", "Semestre móvil"), ("m12", "Año móvil"), ("ytd", "Acumulado del año (YTD)")];
    private static readonly (string Kind, string Prefix)[] Prefixes = [("m3", "3M"), ("m6", "6M"), ("m12", "1Y"), ("ytd", "YT")];
    private static readonly string[] Months = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];

    /// <summary>Lo que llega por la dirección; si no es un periodo, la ola.</summary>
    public static string Kind(string? value) => All.Any(k => k.Kind == value) ? value! : "wave";

    public static string Code(string wave, string kind) => kind switch
    {
        "wave" => wave,
        "q" => $"{wave[..4]}T{(int.Parse(wave[4..]) + 2) / 3}",
        _ => Prefixes.First(p => p.Kind == kind).Prefix + wave[2..],
    };

    public static string KindOf(string code) => code[4] == 'T' ? "q" : Prefixes.FirstOrDefault(p => code.StartsWith(p.Prefix, StringComparison.Ordinal)).Kind ?? "wave";

    /// <summary>Último mes del periodo.</summary>
    public static string End(string code) => KindOf(code) switch { "wave" => code, "q" => $"{code[..4]}{(code[5] - '0') * 3:00}", _ => "20" + code[2..] };

    private static int Index(string wave) => int.Parse(wave[..4]) * 12 + int.Parse(wave[4..]) - 1;
    private static string Wave(int month) => $"{month / 12}{month % 12 + 1:00}";

    private static (int First, int Last) Range(string code)
    {
        var end = Index(End(code));
        return KindOf(code) switch { "wave" => (end, end), "q" or "m3" => (end - 2, end), "m6" => (end - 5, end), "m12" => (end - 11, end), _ => (end - end % 12, end) };
    }

    public static IReadOnlyList<string> MonthsOf(string code) { var (a, b) = Range(code); return [.. Enumerable.Range(a, b - a + 1).Select(Wave)]; }
    public static bool Contains(string code, string wave) { var (a, b) = Range(code); return Index(wave) >= a && Index(wave) <= b; }

    /// <summary>El periodo con que se compara: el trimestre anterior, los meses anteriores a la ventana o los mismos meses del año pasado.</summary>
    public static string Previous(string code)
    {
        var (first, last) = Range(code);
        var kind = KindOf(code);
        return Code(Wave(last - (kind == "ytd" ? 12 : last - first + 1)), kind);
    }

    /// <summary>«2026-11», «T4 2026», «sep–nov 2026».</summary>
    public static string Name(string code)
    {
        var kind = KindOf(code);
        if (kind == "wave") return $"{code[..4]}-{code[4..]}";
        if (kind == "q") return $"{code[4..]} {code[..4]}";
        var (a, b) = Range(code);
        return $"{Months[a % 12]}{(a / 12 == b / 12 ? "" : $" {a / 12}")}–{Months[b % 12]} {b / 12}";
    }

    /// <summary>«la ola 2026-11», «el trimestre T4 2026».</summary>
    public static string The(string code) => (KindOf(code) switch
    {
        "wave" => "la ola ", "q" => "el trimestre ", "m3" => "el trimestre móvil ", "m6" => "el semestre móvil ", "m12" => "el año móvil ", _ => "el acumulado ",
    }) + Name(code);

    public static string Title(string code) { var text = The(code)[3..]; return char.ToUpperInvariant(text[0]) + text[1..]; }

    /// <summary>Para el nombre de un archivo.</summary>
    public static string Slug(string code) => KindOf(code) switch
    {
        "wave" => Name(code), "q" => $"{code[..4]}-{code[4..]}", "m3" => $"{Name(End(code))}_movil3", "m6" => $"{Name(End(code))}_movil6", "m12" => $"{Name(End(code))}_movil12", _ => $"{Name(End(code))}_YTD",
    };

    /// <summary>Etiqueta corta de un gráfico: «nov 26», «T4 26».</summary>
    public static string Point(string code) => KindOf(code) == "q" ? $"{code[4..]} {code[2..4]}" : $"{Months[int.Parse(End(code)[4..]) - 1]} {End(code)[2..4]}";
}
