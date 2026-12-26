using System.Text.Json;
using Platform.Contracts;
using Platform.DimensionsReader;
using Platform.Domain;
using Platform.Infrastructure;
using Platform.Web.Controllers;
using Xunit;

namespace Platform.Tests;

public class FormatTests
{
    [Theory]
    [InlineData(1204, 0, "1.204")]
    [InlineData(60.75, 1, "60,8")]
    [InlineData(-1.25, 1, "−1,3")]
    [InlineData(-0.04, 1, "0,0")]
    public void UsesChileanFormat(double value, int digits, string expected) => Assert.Equal(expected, Format.Number(value, digits));

    [Fact]
    public void SignsAndDates()
    {
        Assert.Equal("+2,0", Format.Signed(2));
        Assert.Equal("0,0", Format.Signed(0.01));
        Assert.Equal("2026-11", Format.Wave("202611"));
        Assert.Equal("25-12-2026", Format.Date(new DateTimeOffset(2026, 12, 25, 0, 0, 0, TimeSpan.Zero)));
    }

    [Theory]
    [InlineData("0,30", 0.3)]
    [InlineData("0.30", 0.3)]
    [InlineData("", null)]
    [InlineData("abc", null)]
    [InlineData("1e999", null)]
    public void ParsesBothSeparators(string text, double? expected) => Assert.Equal(expected, Format.Parse(text));
}

public class RunKeyTests
{
    private static string Key(int data = 1, int mapping = 1, string weight = "rim_v1", int rules = 1, int coding = 1, string engine = "0.1", string request = "{}") =>
        RunKey.Compute(data, mapping, weight, rules, coding, engine, request);

    [Fact]
    public void AnyComponentChangesTheKey()
    {
        string[] keys = [Key(), Key(data: 2), Key(mapping: 2), Key(weight: "rim_v2"), Key(rules: 2), Key(coding: 2), Key(engine: "0.2"), Key(request: "{\"a\":1}")];
        Assert.Equal(keys.Length, keys.Distinct().Count());
        Assert.Equal(Key(), Key());
        Assert.NotEqual(Key(data: 1, mapping: 11), Key(data: 11, mapping: 1));
    }
}

public class LoginGuardTests
{
    [Fact]
    public void LocksAfterFiveFailures()
    {
        var guard = new LoginGuard();
        for (var i = 0; i < 4; i++) guard.Fail("a@demo.example");
        Assert.False(guard.Locked("a@demo.example"));
        guard.Fail("A@demo.example");
        Assert.True(guard.Locked("a@demo.example"));
        Assert.False(guard.Locked("b@demo.example"));
    }
}

public class EngineContractTests
{
    /// <summary>Compara el contrato de C# con el esquema que publica el motor.</summary>
    [Fact]
    public void JobMatchesEngineSchema()
    {
        var (_, output) = Engine.Run("schema");
        var schema = JsonDocument.Parse(output).RootElement;
        var job = new EngineJob("1", "banner_tables", new EngineDataset("banco", ["202601"], 1), 1, "rim_v1", 1, JsonSerializer.SerializeToElement(new { }), "x");
        var sent = JsonSerializer.SerializeToElement(job, EngineJob.Json);
        Assert.Equal(Names(schema.GetProperty("properties")), Names(sent));
        Assert.Equal(Names(schema.GetProperty("$defs").GetProperty("DatasetRef").GetProperty("properties")), Names(sent.GetProperty("dataset")));
        static string[] Names(JsonElement e) => [.. e.EnumerateObject().Select(p => p.Name).Order()];
    }

    [Fact]
    public void ReadsEventsAndIgnoresOtherText()
    {
        Assert.Equal(3, EngineProcess.Parse("""{"type":"progress","done":3,"total":9}""")!.Done);
        Assert.Null(EngineProcess.Parse("aviso de una biblioteca"));
    }
}

public class ReaderTests : IDisposable
{
    private readonly string _folder = Directory.CreateTempSubdirectory("lector").FullName;
    public void Dispose() => Directory.Delete(_folder, recursive: true);

    [Fact]
    public async Task FakeReadIsReproducibleAndComparesEqual()
    {
        using var a = new FakeCaseReader();
        using var b = new FakeCaseReader();
        await Extraction.Run(a, Path.Combine(_folder, "a"), TestContext.Current.CancellationToken);
        await Extraction.Run(b, Path.Combine(_folder, "b"), TestContext.Current.CancellationToken);
        var (x, y) = (Read("a"), Read("b"));
        Assert.Equal(200, x.Cases);
        Assert.Empty(Frequencies.Compare(x, y));
        Assert.Equal(x.ToCsv(), y.ToCsv());
    }

    [Fact]
    public async Task ComparisonDetectsOneDifferentCase()
    {
        using var reader = new FakeCaseReader();
        await Extraction.Run(reader, Path.Combine(_folder, "a"), TestContext.Current.CancellationToken);
        var (x, y) = (Read("a"), Read("a"));
        var counts = y.Variables.First().Value;
        counts[counts.First().Key]++;
        Assert.Single(Frequencies.Compare(x, y));
        y.Variables.Remove(y.Variables.Last().Key);
        y.Cases--;
        Assert.Equal(3, Frequencies.Compare(x, y).Count);
    }

    private Frequencies Read(string name) => Frequencies.FromCsv(File.ReadAllText(Path.Combine(_folder, name, Extraction.FrequenciesFile)));
}
