using System.Data.OleDb;
using System.Runtime.InteropServices;
using System.Runtime.Versioning;
using Platform.Contracts;

namespace Platform.DimensionsReader;

/// <summary>
/// Lee un par MDD/DDF con MDM (estructura) y el proveedor OLE DB (casos).
/// SIN VERIFICAR: se escribió a partir del manual y falta probarlo en un equipo con Dimensions y licencia.
/// Los nombres de vistas y miembros COM se confirman allí antes de aprobar la fase 0.
/// </summary>
[SupportedOSPlatform("windows")]
public sealed class DimensionsCaseReader : ICaseReader
{
    private const int OpenReadOnly = 1; // MDM openConstants.oREAD
    private const int FieldVariable = 0, FieldGrid = 2, FieldArray = 1; // MDM ObjectTypesConstants: confirmar con la versión instalada
    private readonly string _folder;
    private readonly string _mdd;
    private readonly string _connection;
    private IReadOnlyList<VariableInfo>? _variables;

    public DimensionsCaseReader(string mdd, string ddf)
    {
        if (!File.Exists(mdd) || !File.Exists(ddf)) throw new FileNotFoundException("Falta el MDD o el DDF.");
        _folder = Directory.CreateTempSubdirectory("dimensions-").FullName;
        _mdd = Path.Combine(_folder, "estudio.mdd");
        var data = Path.Combine(_folder, "estudio.ddf");
        File.Copy(mdd, _mdd);
        File.Copy(ddf, data);
        _connection = $"Provider=mrOleDB.Provider.2;Data Source=mrDataFileDsc;Location={data};Initial Catalog={_mdd}";
    }

    public IReadOnlyList<VariableInfo> ReadVariables()
    {
        if (_variables is not null) return _variables;
        var type = Type.GetTypeFromProgID("MDM.Document")
            ?? throw new PlatformNotSupportedException("MDM.Document no está registrado. Revise la instalación y si es de 32 o 64 bits.");
        dynamic document = Activator.CreateInstance(type)!;
        try
        {
            document.Open(_mdd, "", OpenReadOnly);
            var found = new List<VariableInfo>();
            foreach (dynamic field in document.Fields) Collect(field, null, found);
            document.Close();
            return _variables = found;
        }
        finally
        {
            Marshal.FinalReleaseComObject(document);
        }
    }

    private static void Collect(dynamic field, string? loop, List<VariableInfo> found)
    {
        int kind = (int)field.ObjectTypeValue;
        if (kind is FieldGrid or FieldArray)
        {
            string name = (string)field.Name;
            foreach (dynamic child in field.Fields) Collect(child, name, found);
            return;
        }
        if (kind != FieldVariable) return;
        var categories = new Dictionary<string, string>();
        // MDM DataTypeConstants: 1 Long, 2 Text, 3 Categorical, 5 Date, 6 Double
        int dataType = (int)field.DataType;
        if (dataType == 3)
            foreach (dynamic category in field.Categories)
                categories[(string)category.Name] = (string)category.Label;
        var variableKind = dataType switch
        {
            3 => (int?)field.EffectiveMaxValue == 1 ? VariableKind.SingleCategorical : VariableKind.MultipleCategorical,
            1 or 6 => VariableKind.Numeric,
            5 => VariableKind.Date,
            _ => VariableKind.Text,
        };
        found.Add(new VariableInfo((string)field.Name, (string)field.Label, variableKind, categories, loop));
    }

    public IEnumerable<CaseRow> ReadCases(CancellationToken cancellation = default)
    {
        var variables = ReadVariables().Where(v => v.Loop is null).ToList();
        foreach (var (_, id, values) in Query("VDATA", null, variables, cancellation)) yield return new CaseRow(id, values);
    }

    public IEnumerable<LoopRow> ReadLoop(string loop, CancellationToken cancellation = default)
    {
        var variables = ReadVariables().Where(v => v.Loop == loop).ToList();
        if (variables.Count == 0) throw new ArgumentException($"No existe el loop «{loop}».", nameof(loop));
        foreach (var (iteration, id, values) in Query($"HDATA.{Quote(loop)}", "LevelID", variables, cancellation))
            yield return new LoopRow(id, iteration, values);
    }

    private IEnumerable<(string Iteration, string Id, Dictionary<string, object?> Values)> Query(string table, string? iteration, List<VariableInfo> variables, CancellationToken cancellation)
    {
        using var connection = new OleDbConnection(_connection);
        connection.Open();
        var id = iteration is null ? "Respondent.Serial" : "^.Respondent.Serial";
        string[] columns = [id, .. iteration is null ? [] : new[] { iteration }, .. variables.Select(v => Quote(v.Name))];
        using var command = new OleDbCommand($"SELECT {string.Join(", ", columns)} FROM {table}", connection) { CommandTimeout = 0 };
        using var reader = command.ExecuteReader();
        var offset = columns.Length - variables.Count;
        while (reader.Read())
        {
            cancellation.ThrowIfCancellationRequested();
            var values = new Dictionary<string, object?>(variables.Count);
            for (var i = 0; i < variables.Count; i++) values[variables[i].Name] = ConvertValue(reader.GetValue(i + offset), variables[i].Kind);
            yield return (iteration is null ? "" : $"{reader.GetValue(1)}", $"{reader.GetValue(0)}", values);
        }
    }

    private static string Quote(string name) => name.Contains(']') ? throw new ArgumentException($"Nombre no admitido: {name}") : $"[{name}]";

    internal static object? ConvertValue(object raw, VariableKind kind)
    {
        if (raw is null or DBNull) return null;
        switch (kind)
        {
            case VariableKind.Numeric: return Convert.ToDouble(raw, System.Globalization.CultureInfo.InvariantCulture);
            case VariableKind.Date: return Convert.ToDateTime(raw, System.Globalization.CultureInfo.InvariantCulture);
            case VariableKind.Text: return $"{raw}";
            default:
                // Las categóricas llegan como «{cat1,cat2}».
                var parts = $"{raw}".Trim('{', '}').Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
                return kind == VariableKind.MultipleCategorical ? parts : parts.FirstOrDefault();
        }
    }

    public void Dispose()
    {
        OleDbConnection.ReleaseObjectPool();
        if (Directory.Exists(_folder)) Directory.Delete(_folder, recursive: true);
    }
}
