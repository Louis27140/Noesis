using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Linq;
using System.Net;
using System.Threading;
using Newtonsoft.Json;
using UnityEngine;

public class NoesisServer : MonoBehaviour
{
    private HttpListener _listener;
    private Thread _listenerThread;

    public ConcurrentDictionary<string, ObjectDto> Snapshots { get; private set; }
    public ConcurrentQueue<PendingAction> PendingInteractions { get; } = new();

    private readonly List<RouteEntry> _routes = new();

    private class RouteEntry
    {
        public string Method;
        public string Path;
        public bool Exact;
        public Func<HttpListenerContext, string> Handler;
    }

    public void Register(string method, string path, Func<HttpListenerContext, string> handler, bool exact = true)
    {
        _routes.Add(new RouteEntry { Method = method.ToUpper(), Path = path, Exact = exact, Handler = handler });
    }

    void Start()
    {
        Snapshots = new ConcurrentDictionary<string, ObjectDto>();

        new NoesisSceneRoutes().RegisterRoutes(this);
        new NoesisInteractRoutes().RegisterRoutes(this);
        new NoesisMoveRoutes().RegisterRoutes(this);

        _listener = new HttpListener();
        _listener.Prefixes.Add("http://*:8080/");
        _listener.Start();
        _listenerThread = new Thread(Listen) { IsBackground = true };
        _listenerThread.Start();
        Debug.Log("[Noesis] Server started on :8080");
    }

    void Update()
    {
        Snapshots = new ConcurrentDictionary<string, ObjectDto>(
            NoesisObject.All.ToDictionary(o => o.id, ToDto));

        if (PendingInteractions.TryDequeue(out var pending))
        {
            var messages = new List<string>();
            var updatedObjects = new List<ObjectDto>();
            bool allSucceeded = true;

            foreach (var action in pending.Payload.actions)
            {
                var obj = NoesisObject.All.Find(o => o.id == action.id);
                if (obj != null)
                {
                    obj.interactableComponents?.ForEach(c => c.onInteract?.Invoke(action.action));
                    messages.Add($"'{action.action}' on '{obj.displayName}': ok");
                    updatedObjects.Add(ToDto(obj));
                }
                else
                {
                    messages.Add($"object '{action.id}' not found");
                    allSucceeded = false;
                }
            }

            pending.Response = new ActionResponseDto
            {
                success        = allSucceeded,
                message        = string.Join("; ", messages),
                updatedObjects = updatedObjects.Count > 0 ? updatedObjects : null
            };
            pending.SlimSignal.Set();
        }
    }

    private void Listen()
    {
        while (_listener.IsListening)
        {
            var ctx = _listener.GetContext();
            var path = ctx.Request.Url.AbsolutePath;
            var method = ctx.Request.HttpMethod.ToUpper();
            string json = null;

            foreach (var route in _routes)
            {
                if (route.Method != method && route.Method != "*") continue;
                if (route.Exact ? path == route.Path : path.StartsWith(route.Path))
                {
                    json = route.Handler(ctx);
                    break;
                }
            }

            json ??= "{\"error\":\"unknown endpoint\"}";

            var bytes = System.Text.Encoding.UTF8.GetBytes(json);
            ctx.Response.ContentType = "application/json";
            ctx.Response.OutputStream.Write(bytes, 0, bytes.Length);
            ctx.Response.Close();
        }
    }

    public static ObjectDto ToDto(NoesisObject obj) => new()
    {
        id = obj.id,
        displayName = obj.displayName,
        type = obj.type.ToString(),
        currentArea = obj.currentArea,
        isInteractable = obj.isInteractable,
        isMovable = obj.TryGetComponent<NoesisMovable>(out var m) && m.isMovable,
        interactableComponents = obj.interactableComponents.ConvertAll(c => new InteractableDto
        {
            interactPrompt = c.interactPrompt,
            currentState = c.currentState
        })
    };

    void OnDestroy()
    {
        _listener?.Stop();
        _listenerThread?.Abort();
    }
}
