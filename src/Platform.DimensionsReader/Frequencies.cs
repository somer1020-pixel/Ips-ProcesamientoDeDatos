using System.Text;
using Platform.Contracts;

namespace Platform.DimensionsReader;

/// <summary>Casos y frecuencias por variable. En múltiples cuenta cada mención; el nulo se cuenta como «(vacío)».</summary>
public sealed class Frequencies
{
    public const string Empty = "(vacío)";
    private const string CasesKey = "#CASOS";
    public int Cases { get; set; }
    public SortedDictionary<string, SortedDictionary<string, int>> Variables { get; } = new(StringComparer.Ordinal);

    public void Add(IReadOnlyList<VariableInfo> variables, IEnumerable<IReadOnlyDictionary<string, object?>> rows)
    {
        foreach (var v in variables) Variables[Key(v)] = new SortedDictionary<string, int>(StringComparer.Ordinal);
        foreach (var row in rows)
            foreach (var v in variables)
            {
                var counts = Variables[Key(v)];
                var value = row.GetValueOrDefault(v.Name);
                string[] codes = value switch { string[] { Length: 0 } or null => [Empty], string[] many => many, _ => [Extraction.Text(value)!] };
                foreach (var code in codes) counts[code] = counts.GetValueOrDefault(code) + 1;
            }
    }

    private static string Key(VariableInfo v) => v.Loop is null ? v.Name : $"{v.Loop}.{v.Name}";

    public string ToCsv()
    {
        var text = new StringBuilder("variable;codigo;casos\r\n").Append($"{CasesKey};;{Cases}\r\n");
        foreach (var (name, counts) in Variables)
            foreach (var (code, count) in counts) text.Append($"{Quote(name)};{Quote(code)};{count}\r\n");
        return text.ToString();
    }

    public static Frequencies FromCsv(string text)
    {
        var result = new Frequencies();
        foreach (var fields in ParseCsv(text).Skip(1))
        {
            if (fields.Count != 3 || !int.TryParse(fields[2], out var count)) throw new FormatException($"Fila no válida: {string.Join(';', fields)}");
            if (fields[0] == CasesKey) { result.Cases = count; continue; }
            if (!result.Variables.TryGetValue(fields[0], out var counts)) result.Variables[fields[0]] = counts = new(StringComparer.Ordinal);
            counts[fields[1]] = count;
        }
        return result;
    }

    /// <summary>Lista vacía significa que casos y frecuencias son idénticos.</summary>
    public static List<string> Compare(Frequencies reference, Frequencies candidate)
    {
        var differences = new List<string>();
        if (reference.Cases != candidate.Cases) differences.Add($"Casos: {reference.Cases} en la referencia y {candidate.Cases} en la lectura.");
        foreach (var name in reference.Variables.Keys.Union(candidate.Variables.Keys).Order(StringComparer.Ordinal))
        {
            if (!reference.Variables.TryGetValue(name, out var a)) { differences.Add($"{name}: no está en la referencia."); continue; }
            if (!candidate.Variables.TryGetValue(name, out var b)) { differences.Add($"{name}: falta en la lectura."); continue; }
            foreach (var code in a.Keys.Union(b.Keys).Order(StringComparer.Ordinal))
                if (a.GetValueOrDefault(code) != b.GetValueOrDefault(code))
                    differences.Add($"{name} «{code}»: {a.GetValueOrDefault(code)} en la referencia y {b.GetValueOrDefault(code)} en la lectura.");
        }
        return differences;
    }

    private static string Quote(string s) => s.AsSpan().IndexOfAny(";\"\r\n") >= 0 ? $"\"{s.Replace("\"", "\"\"")}\"" : s;

    private static IEnumerable<List<string>> ParseCsv(string text)
    {
        var (row, field, quoted) = (new List<string>(), new StringBuilder(), false);
        text = text.TrimStart('\uFEFF');
        for (var i = 0; i < text.Length; i++)
        {
            var c = text[i];
            if (quoted)
            {
                if (c != '"') field.Append(c);
                else if (i + 1 < text.Length && text[i + 1] == '"') { field.Append('"'); i++; }
                else quoted = false;
            }
            else if (c == '"') quoted = true;
            else if (c == ';') { row.Add(field.ToString()); field.Clear(); }
            else if (c == '\n')
            {
                row.Add(field.ToString()); field.Clear();
                if (row.Count > 1 || row[0].Length > 0) yield return row;
                row = [];
            }
            else if (c != '\r') field.Append(c);
        }
        if (field.Length > 0 || row.Count > 0) { row.Add(field.ToString()); yield return row; }
    }
}
