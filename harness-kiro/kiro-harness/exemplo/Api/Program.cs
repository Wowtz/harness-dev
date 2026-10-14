var builder = WebApplication.CreateBuilder(args);
builder.Services.AddMediatR(cfg => cfg.RegisterServicesFromAssembly(typeof(Program).Assembly));
builder.Services.AddDbContext<CustodiaDbContext>();
builder.Services.AddScoped<IOrdemRepositorio, OrdemRepositorio>();
builder.Services.AddScoped<ICustodiaService, CustodiaService>();
builder.Services.AddHostedService<ReconciliacaoJob>();
var app = builder.Build(); app.MapControllers(); app.Run();
