namespace Laqus.Api.Infra;
public class ReconciliacaoJob : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken ct) { await Task.Delay(1000, ct); }
}
