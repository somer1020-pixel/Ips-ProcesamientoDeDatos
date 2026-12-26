using System.Security.Cryptography;
using System.Text;

namespace Platform.Domain;

/// <summary>Clave de resultado. Si cambia cualquier componente, el resultado anterior deja de usarse.</summary>
public static class RunKey
{
    public static string Compute(int dataVersion, int mappingVersion, string weightVersion, int ruleSetVersion, int codingVersion, string engineVersion, string request)
    {
        string[] parts = [$"{dataVersion}", $"{mappingVersion}", weightVersion, $"{ruleSetVersion}", $"{codingVersion}", engineVersion, request];
        // La longitud de cada parte evita que dos combinaciones distintas formen el mismo texto.
        var text = string.Concat(parts.Select(p => $"{p.Length}:{p};"));
        return Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(text)));
    }
}
