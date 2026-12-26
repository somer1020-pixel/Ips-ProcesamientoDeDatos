using Platform.Contracts;
using Platform.DimensionsReader;

const string Usage = """
    Lector de Dimensions de ProcesamientoDeDatos

      leer --mdd estudio.mdd --ddf estudio.ddf --salida carpeta     (Windows con Dimensions y licencia)
      leer --falso --salida carpeta                                  (datos sintéticos)
      comparar --referencia dimensions.csv --lectura carpeta         (0 = idénticos, 2 = hay diferencias)

    La referencia es un CSV con ; y columnas variable;codigo;casos. Los casos totales van en la variable #CASOS.
    """;

string? Option(string name)
{
    var i = Array.IndexOf(args, name);
    return i >= 0 && i + 1 < args.Length ? args[i + 1] : null;
}

try
{
    switch (args.FirstOrDefault())
    {
        case "leer" when Option("--salida") is { } output:
            ICaseReader reader;
            if (args.Contains("--falso")) reader = new FakeCaseReader();
            else if (Option("--mdd") is { } mdd && Option("--ddf") is { } ddf)
            {
                if (!OperatingSystem.IsWindows()) throw new PlatformNotSupportedException("MDD/DDF solo se puede leer en Windows con Dimensions. Use --falso para probar.");
                reader = new DimensionsCaseReader(mdd, ddf);
            }
            else break;
            using (reader)
            {
                var manifest = await Extraction.Run(reader, output);
                Console.WriteLine($"{manifest.Cases} casos, {manifest.Variables.Count} variables, {manifest.Files.Count} archivos en {output}");
            }
            return EngineExit.Ok;
        case "comparar" when Option("--referencia") is { } reference && Option("--lectura") is { } folder:
            var differences = Frequencies.Compare(Frequencies.FromCsv(File.ReadAllText(reference)),
                Frequencies.FromCsv(File.ReadAllText(Path.Combine(folder, Extraction.FrequenciesFile))));
            Console.WriteLine(differences.Count == 0 ? "Casos y frecuencias idénticos." : string.Join(Environment.NewLine, differences));
            return differences.Count == 0 ? EngineExit.Ok : EngineExit.DataError;
    }
    Console.WriteLine(Usage);
    return EngineExit.DataError;
}
catch (Exception e)
{
    Console.Error.WriteLine($"Error: {e.Message}");
    return EngineExit.TechnicalError;
}
