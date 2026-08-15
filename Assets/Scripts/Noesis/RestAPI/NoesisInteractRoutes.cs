using System.Collections.Generic;
using System.IO;
using System.Net;
using Newtonsoft.Json;

public class NoesisInteractRoutes : INoesisRouteHandler
{
    public void RegisterRoutes(NoesisServer server)
    {
        server.Register("POST", "/interact", HandleInteract);
    }

    private string HandleInteract(HttpListenerContext ctx)
    {
        InteractPayload payload;
        using (var reader = new StreamReader(ctx.Request.InputStream, ctx.Request.ContentEncoding))
            payload = JsonConvert.DeserializeObject<InteractPayload>(reader.ReadToEnd());

        if (payload?.actions == null) return "{\"error\":\"invalid payload\"}";

        var response = UnityMainThread.Send(() =>
        {
            var messages = new List<string>();
            var updatedObjects = new List<ObjectDto>();
            bool allSucceeded = true;

            foreach (var action in payload.actions)
            {
                var obj = NoesisObject.All.Find(o => o.id == action.id);
                if (obj != null)
                {
                    obj.interactableComponents?.ForEach(c => c.onInteract?.Invoke(action.action));
                    messages.Add($"'{action.action}' on '{obj.displayName}': ok");
                    updatedObjects.Add(NoesisServer.ToDto(obj));
                }
                else
                {
                    messages.Add($"object '{action.id}' not found");
                    allSucceeded = false;
                }
            }

            return new ActionResponseDto
            {
                success        = allSucceeded,
                message        = string.Join("; ", messages),
                updatedObjects = updatedObjects.Count > 0 ? updatedObjects : null
            };
        });

        return JsonConvert.SerializeObject(response);
    }
}
