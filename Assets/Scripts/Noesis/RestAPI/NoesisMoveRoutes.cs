using System.IO;
using System.Net;
using Newtonsoft.Json;
using UnityEngine;

public class NoesisMoveRoutes : INoesisRouteHandler
{
    public void RegisterRoutes(NoesisServer server)
    {
        server.Register("POST", "/object/move", HandleMove);
        server.Register("POST", "/object/place-near", HandlePlaceNear);
        server.Register("POST", "/agent/thinking", HandleThinking);
    }

    private string HandleMove(HttpListenerContext ctx)
    {
        MovePayload payload;
        using (var reader = new StreamReader(ctx.Request.InputStream, ctx.Request.ContentEncoding))
            payload = JsonConvert.DeserializeObject<MovePayload>(reader.ReadToEnd());

        if (payload == null) return Error("invalid payload");

        var pending = new PendingMove();

        var startError = UnityMainThread.Send(() =>
        {
            var agentObj = FindByIdOrName(payload.agentId);
            if (agentObj == null) return Error("agent not found");
            if (!agentObj.TryGetComponent<NoesisAgent>(out var agent)) return Error("agent not found");

            var movableObj = FindByIdOrName(payload.objectId);
            if (movableObj == null) return Error("object not found or not movable");
            if (!movableObj.TryGetComponent<NoesisMovable>(out var movable)) return Error("object not found or not movable");
            if (!movable.isMovable) return Error("object is too large to be moved by an agent");

            var target = FindByIdOrName(payload.targetId);
            if (target == null) return Error("target not found");

            agent.MoveObject(movable, target.transform, pending);
            return null;
        });

        if (startError != null) return startError;

        return pending.Signal.Wait(30000)
            ? JsonConvert.SerializeObject(pending.Response)
            : Error("timeout: agent did not complete the move in time");
    }

    private string HandlePlaceNear(HttpListenerContext ctx)
    {
        PlaceNearPayload payload;
        using (var reader = new StreamReader(ctx.Request.InputStream, ctx.Request.ContentEncoding))
            payload = JsonConvert.DeserializeObject<PlaceNearPayload>(reader.ReadToEnd());

        if (payload == null) return Error("invalid payload");

        var pending = new PendingMove();

        var startError = UnityMainThread.Send(() =>
        {
            var agentObj = FindByIdOrName(payload.agentId);
            if (agentObj == null || !agentObj.TryGetComponent<NoesisAgent>(out var agent)) return Error("agent not found");

            var movableObj = FindByIdOrName(payload.objectId);
            if (movableObj == null || !movableObj.TryGetComponent<NoesisMovable>(out var movable)) return Error("object not found or not movable");

            var anchor = FindByIdOrName(payload.anchorId);
            if (anchor == null) return Error("anchor not found");

            Vector3 dir = DirectionToVector(payload.direction, anchor);
            Vector3 worldPos = anchor.transform.position + dir * payload.distance;
            worldPos.y = anchor.transform.position.y;

            Vector3 lookDir = new Vector3(anchor.transform.position.x - worldPos.x, 0f, anchor.transform.position.z - worldPos.z).normalized;
            Quaternion rotation = lookDir != Vector3.zero ? Quaternion.LookRotation(lookDir) : anchor.transform.rotation;

            agent.MoveObjectToPosition(movable, worldPos, rotation, pending);
            return null;
        });

        if (startError != null) return startError;

        return pending.Signal.Wait(30000)
            ? JsonConvert.SerializeObject(pending.Response)
            : Error("timeout: agent did not complete the move in time");
    }

    private static Vector3 DirectionToVector(string direction, NoesisObject anchor)
    {
        Vector3 fwd   = anchor.SemanticForward;
        Vector3 right = new(fwd.z, 0f, -fwd.x);
        return direction switch
        {
            "in front"    =>  fwd,
            "front right" =>  (fwd + right).normalized,
            "right"       =>  right,
            "back right"  => (-fwd + right).normalized,
            "behind"      => -fwd,
            "back left"   => (-fwd - right).normalized,
            "left"        => -right,
            "front left"  =>  (fwd - right).normalized,
            _             =>  fwd
        };
    }

    private string HandleThinking(HttpListenerContext ctx)
    {
        ThinkingPayload payload;
        using (var reader = new StreamReader(ctx.Request.InputStream, ctx.Request.ContentEncoding))
            payload = JsonConvert.DeserializeObject<ThinkingPayload>(reader.ReadToEnd());

        if (payload == null) return Error("invalid payload");

        return UnityMainThread.Send(() =>
        {
            foreach (var obj in NoesisObject.All)
                if (obj.TryGetComponent<NoesisAgent>(out var agent))
                    agent.SetThinking(payload.thinking);
            return "{\"status\":\"ok\"}";
        });
    }

    private static NoesisObject FindByIdOrName(string idOrName)
    {
        var byId = NoesisObject.All.Find(o => o.id == idOrName);
        return byId != null ? byId : NoesisObject.All.Find(o => string.Equals(o.displayName, idOrName, System.StringComparison.OrdinalIgnoreCase));
    }

    private string Error(string msg) => $"{{\"error\":\"{msg}\"}}";

    public class MovePayload
    {
        public string agentId;
        public string objectId;
        public string targetId;
    }

    public class ThinkingPayload
    {
        public bool thinking;
    }
}