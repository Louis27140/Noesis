using System;
using System.Collections.Concurrent;
using System.Runtime.ExceptionServices;
using System.Threading;
using UnityEngine;

public class UnityMainThread : MonoBehaviour
{
    private static UnityMainThread _instance;
    private static int _mainThreadId;

    private readonly ConcurrentQueue<Action> _actions = new();

    [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.BeforeSceneLoad)]
    private static void Bootstrap()
    {
        _mainThreadId = Thread.CurrentThread.ManagedThreadId;
        if (_instance != null) return;
        new GameObject(nameof(UnityMainThread)).AddComponent<UnityMainThread>();
    }

    void Awake()
    {
        if (_instance != null && _instance != this)
        {
            Destroy(this);
            return;
        }
        _instance = this;
        DontDestroyOnLoad(gameObject);
        QualitySettings.vSyncCount = 0;
        Application.targetFrameRate = 30;
    }

    void Update()
    {
        while (_actions.TryDequeue(out var action))
        {
            try { action?.Invoke(); }
            catch (Exception e) { Debug.LogException(e); }
        }
    }

    public static void Post(Action action)
    {
        if (_instance == null) throw new InvalidOperationException("UnityMainThread instance not initialized.");
        _instance._actions.Enqueue(action);
    }

    public static T Send<T>(Func<T> func)
    {
        if (_instance == null) throw new InvalidOperationException("UnityMainThread instance not initialized.");
        if (Thread.CurrentThread.ManagedThreadId == _mainThreadId)
            throw new InvalidOperationException("UnityMainThread.Send called from the main thread would deadlock — call the function directly instead.");

        T result = default;
        ExceptionDispatchInfo captured = null;
        var done = new ManualResetEventSlim(false);

        _instance._actions.Enqueue(() =>
        {
            try { result = func(); }
            catch (Exception e) { captured = ExceptionDispatchInfo.Capture(e); }
            finally { done.Set(); }
        });

        done.Wait();
        captured?.Throw();
        return result;
    }
}
