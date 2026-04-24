using System;
using System.Collections.Generic;
using System.Threading;
using UnityEngine;

public class UnityMainThread : MonoBehaviour
{
    private static UnityMainThread _instance;
    private readonly Queue<Action> _actions = new();

    void Awake()
    {
        _instance = this;
    }

    void Update()
    {
        while (_actions.Count > 0)
            _actions.Dequeue()?.Invoke();
    }

    public static void Post(Action action)
    {
        _instance._actions.Enqueue(action);
    }

    public static T Send<T>(Func<T> func)
    {
        T result = default;
        Exception caught = null;
        var done = new ManualResetEventSlim(false);
        _instance._actions.Enqueue(() =>
        {
            try { result = func(); }
            catch (Exception e) { caught = e; }
            finally { done.Set(); }
        });
        done.Wait();
        if (caught != null) throw caught;
        return result;
    }
}