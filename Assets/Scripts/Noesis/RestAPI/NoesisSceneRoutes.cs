using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net;
using FuzzySharp;
using Newtonsoft.Json;
using UnityEngine;

public class NoesisSceneRoutes : INoesisRouteHandler
{
    private NoesisServer _server;

    private readonly JsonSerializerSettings _jsonSettings = new()
    {
        NullValueHandling = NullValueHandling.Ignore
    };


    public void RegisterRoutes(NoesisServer server)
    {
        _server = server;
        server.Register("POST", "/scene/resolve",      HandleResolve);
        server.Register("POST", "/scene/resolve-type", HandleResolveByType);
        server.Register("GET",  "/scene/agents/idle",  HandleIdleAgents);
        server.Register("GET",  "/scene/screenshot",   HandleScreenshot);
        server.Register("GET",  "/scene/vocabulary",   HandleSceneVocabulary);
    }

    private string HandleResolve(HttpListenerContext ctx)
    {
        ResolveRequestDto payload;
        using (var reader = new StreamReader(ctx.Request.InputStream, ctx.Request.ContentEncoding))
            payload = JsonConvert.DeserializeObject<ResolveRequestDto>(reader.ReadToEnd());

        if (payload?.names == null) return Error("invalid payload");

        return UnityMainThread.Send(() =>
        {
            var allObjects   = NoesisObject.All;
            var displayNames = allObjects.Select(o => o.displayName ?? "").ToList();

            var results = new List<ResolvedObjectDto>();
            foreach (var query in payload.names)
            {
                var match = Process.ExtractOne(query, displayNames, cutoff: 60);
                results.Add(match != null ? ToResolvedDto(allObjects[match.Index]) : null);
            }

            return JsonConvert.SerializeObject(results, _jsonSettings);
        });
    }

    private string HandleResolveByType(HttpListenerContext ctx)
    {
        ResolveRequestDto payload;
        using (var reader = new StreamReader(ctx.Request.InputStream, ctx.Request.ContentEncoding))
            payload = JsonConvert.DeserializeObject<ResolveRequestDto>(reader.ReadToEnd());

        if (payload?.names == null || payload.names.Count == 0) return Error("invalid payload");

        if (!Enum.TryParse<ObjectType>(payload.names[0], ignoreCase: true, out var matchedType))
            return Error($"unknown type: {payload.names[0]}");

        return UnityMainThread.Send(() =>
        {
            var objects = NoesisObject.All
                .Where(o => o.type == matchedType)
                .Select(ToResolvedDto)
                .ToList();

            return JsonConvert.SerializeObject(objects, _jsonSettings);
        });
    }

    private ResolvedObjectDto ToResolvedDto(NoesisObject obj) => new()
    {
        name               = obj.displayName,
        id                 = obj.id,
        isMovable          = obj.TryGetComponent<NoesisMovable>(out var m) && m.isMovable,
        isInteractable     = obj.isInteractable,
        interactableComponents = obj.interactableComponents?.ConvertAll(c => new InteractableDto
        {
            interactPrompt = c.interactPrompt,
            currentState   = c.currentState
        }),
        currentArea = obj.currentArea
    };



    private string HandleIdleAgents(HttpListenerContext _)
    {
        return UnityMainThread.Send(() =>
        {
            var idleNames = NoesisObject.All
                .Select(o => o.TryGetComponent<NoesisAgent>(out var a) ? a : null)
                .Where(a => a != null && a.State == AgentState.Idle)
                .Select(a => a.displayName)
                .Where(n => !string.IsNullOrEmpty(n))
                .ToList();

            return JsonConvert.SerializeObject(idleNames, _jsonSettings);
        });
    }

    private string HandleSceneVocabulary(HttpListenerContext _)
    {
        var names = _server.Snapshots.Values
            .Select(o => o.displayName)
            .Where(n => !string.IsNullOrEmpty(n))
            .Distinct()
            .ToList();
        return JsonConvert.SerializeObject(names, _jsonSettings);
    }

    private const int ScreenshotWidth = 960;
    private const int ScreenshotHeight = 540;
    private const int ScreenshotJpegQuality = 80;

    private string HandleScreenshot(HttpListenerContext _)
    {
        var base64 = UnityMainThread.Send(() =>
        {
            var src = ScreenCapture.CaptureScreenshotAsTexture();
            var rt = new RenderTexture(ScreenshotWidth, ScreenshotHeight, 0);
            Graphics.Blit(src, rt);
            var dst = new Texture2D(ScreenshotWidth, ScreenshotHeight, TextureFormat.RGB24, false);
            RenderTexture.active = rt;
            dst.ReadPixels(new Rect(0, 0, ScreenshotWidth, ScreenshotHeight), 0, 0);
            dst.Apply();
            RenderTexture.active = null;
            var bytes = dst.EncodeToJPG(ScreenshotJpegQuality);
            UnityEngine.Object.Destroy(src);
            UnityEngine.Object.Destroy(rt);
            UnityEngine.Object.Destroy(dst);
            return Convert.ToBase64String(bytes);
        });
        return JsonConvert.SerializeObject(new { image = base64 });
    }

    private string Error(string msg) => $"{{\"error\":\"{msg}\"}}";
}
