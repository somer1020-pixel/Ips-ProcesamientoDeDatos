using System.Globalization;

namespace Platform.Domain;

/// <summary>Formato chileno: 1.204, 60,8%, 25-12-2026 y signo menos tipográfico.</summary>
public static class Format
{
    private static readonly NumberFormatInfo Numbers = new()
    {
        NumberDecimalSeparator = ",", NumberGroupSeparator = ".", NumberGroupSizes = [3], NegativeSign = "−",
    };

    private static readonly string[] Months =
        ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"];

    public static string Number(double value, int digits = 1)
    {
        var rounded = Math.Round(value, digits, MidpointRounding.AwayFromZero);
        return (rounded == 0 ? 0 : rounded).ToString("N" + digits, Numbers);
    }

    public static string Integer(double value) => Number(value, 0);
    public static string Percent(double value, int digits = 1) => Number(value, digits) + "%";
    public static string Signed(double value, int digits = 1) => (Math.Round(value, digits, MidpointRounding.AwayFromZero) > 0 ? "+" : "") + Number(value, digits);
    public static string Date(DateTimeOffset value) => value.ToString("dd-MM-yyyy", CultureInfo.InvariantCulture);
    public static string DateTime(DateTimeOffset value) => value.ToString("dd-MM-yyyy HH:mm", CultureInfo.InvariantCulture);
    public static string Bytes(long value) => value >= 1_000_000 ? Number(value / 1e6) + " MB" : Number(Math.Max(1, value / 1e3), 0) + " kB";
    public static string Month(string wave) => Months[int.Parse(wave.AsSpan(4, 2), CultureInfo.InvariantCulture) - 1];

    /// <summary>202611 → 2026-11, como se muestra y como va en la ruta. Un periodo de varias olas muestra su nombre.</summary>
    public static string Wave(string wave) => wave.Length == 6 ? Period.Name(wave) : wave;

    /// <summary>Convierte 0,30 o 0.30. Devuelve null si no es un número.</summary>
    public static double? Parse(string? text) =>
        double.TryParse(text?.Trim().Replace(',', '.'), NumberStyles.Float, CultureInfo.InvariantCulture, out var v) && double.IsFinite(v) ? v : null;
}
