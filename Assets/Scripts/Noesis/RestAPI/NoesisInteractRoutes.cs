using System.IO;
using System.Net;
using Newtonsoft.Json;

public class NoesisInteractRoutes : INoesisRouteHandler
{
    private NoesisServer _server;

    public void RegisterRoutes(NoesisServer server)
    {
        _server = server;
        server.Register("POST", "/interact", HandleInteract);
    }

    private string HandleInteract(HttpListenerContext ctx)
    {
        using var reader = new StreamReader(ctx.Request.InputStream, ctx.Request.ContentEncoding);
        var payload = JsonConvert.DeserializeObject<InteractPayload>(reader.ReadToEnd());

        if (payload?.actions == null) return "{\"error\":\"invalid payload\"}";

        var pending = new PendingAction { Payload = payload };

        _server.PendingInteractions.Enqueue(pending);

        bool finished = pending.SlimSignal.Wait(5000); 

        if (!finished)
        {
            return "{\"error\":\"Unity timeout - action took too long\"}";
        }

        return JsonConvert.SerializeObject(pending.Response);
    }
}
