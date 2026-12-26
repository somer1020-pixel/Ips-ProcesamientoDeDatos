using System.Collections.Concurrent;
using System.Threading.Channels;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;
using Platform.Contracts;

namespace Platform.Infrastructure;

public enum JobState { Queued, Running, Done, Failed, Cancelled }

public sealed class JobRecord
{
    public required string Id { get; init; }
    public required string StudyId { get; init; }
    public required string Title { get; init; }
    public required EngineJob Job { get; set; }
    public JobState State { get; set; } = JobState.Queued;
    public int Done { get; set; }
    public int Total { get; set; }
    public int Attempt { get; set; }
    public DateTimeOffset CreatedAt { get; init; } = DateTimeOffset.Now;
    public string? Error { get; set; }
    public string? ResultPath { get; set; }
    public ConcurrentQueue<string> Log { get; } = new();
    internal CancellationTokenSource Cancellation { get; set; } = new();
    public bool Active => State is JobState.Queued or JobState.Running;
    public int Percent => Total > 0 ? 100 * Done / Total : 0;
    public void Write(string text) => Log.Enqueue($"{DateTimeOffset.Now:HH:mm:ss} {text}");
}

/// <summary>Cola en memoria. En la fase 1 la reemplaza Hangfire con SQL Server dentro de Platform.Jobs.</summary>
public sealed class JobQueue
{
    private readonly ConcurrentDictionary<string, JobRecord> _jobs = new();
    private readonly Channel<JobRecord> _pending = Channel.CreateUnbounded<JobRecord>();
    internal ChannelReader<JobRecord> Pending => _pending.Reader;

    public IReadOnlyList<JobRecord> For(IEnumerable<string> studyIds)
    {
        var ids = studyIds.ToHashSet();
        return [.. _jobs.Values.Where(j => ids.Contains(j.StudyId)).OrderByDescending(j => j.CreatedAt).Take(6)];
    }

    public JobRecord? Find(string id) => _jobs.GetValueOrDefault(id);

    public JobRecord Enqueue(JobRecord job)
    {
        _jobs[job.Id] = job;
        job.Write("En cola");
        _pending.Writer.TryWrite(job);
        return job;
    }

    public bool Cancel(JobRecord job)
    {
        lock (job)
        {
            if (!job.Active) return false;
            job.Cancellation.Cancel();
            if (job.State == JobState.Queued) job.State = JobState.Cancelled;
            job.Write("Cancelación pedida");
            return true;
        }
    }

    public bool Retry(JobRecord job)
    {
        lock (job)
        {
            if (job.Active || job.State == JobState.Done) return false;
            job.Cancellation = new CancellationTokenSource();
            (job.State, job.Done, job.Attempt, job.Error) = (JobState.Queued, 0, 0, null);
            job.Write("Reintento manual");
        }
        _pending.Writer.TryWrite(job);
        return true;
    }
}

public sealed class JobWorker(JobQueue queue, EngineProcess engine, ILogger<JobWorker> logger) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        await foreach (var job in queue.Pending.ReadAllAsync(stoppingToken))
        {
            try
            {
                await Process(job, stoppingToken);
            }
            catch (OperationCanceledException) when (stoppingToken.IsCancellationRequested)
            {
                return;
            }
            catch (Exception e)
            {
                logger.LogError(e, "Falló el trabajo {Job}", job.Id);
                (job.State, job.Error) = (JobState.Failed, "Error interno. Revise el registro de la aplicación.");
            }
        }
    }

    private async Task Process(JobRecord job, CancellationToken stopping)
    {
        CancellationTokenSource cancel;
        lock (job)
        {
            if (job.State != JobState.Queued) return;
            job.State = JobState.Running;
            cancel = job.Cancellation;
        }
        using var linked = CancellationTokenSource.CreateLinkedTokenSource(cancel.Token, stopping);
        while (true)
        {
            job.Attempt++;
            job.Write($"Intento {job.Attempt} de {EngineExit.MaxAttempts}");
            try
            {
                var (code, last) = await engine.Run(job.Job, e =>
                {
                    if (e.Type == "progress") (job.Done, job.Total) = (e.Done, e.Total);
                }, linked.Token);
                if (code == EngineExit.Ok && last?.Type == "result")
                {
                    job.ResultPath = last.Path;
                    job.Write($"Terminado. SHA-256 {last.Sha256}");
                    job.State = JobState.Done;
                    return;
                }
                job.Error = last?.Message ?? $"El motor terminó con el código {code}.";
                job.Write(job.Error);
                if (code == EngineExit.DataError || job.Attempt >= EngineExit.MaxAttempts)
                {
                    job.State = JobState.Failed;
                    return;
                }
                await Task.Delay(TimeSpan.FromSeconds(job.Attempt), linked.Token);
            }
            catch (OperationCanceledException) when (!stopping.IsCancellationRequested)
            {
                job.Write("Cancelado");
                job.State = JobState.Cancelled;
                return;
            }
        }
    }
}
