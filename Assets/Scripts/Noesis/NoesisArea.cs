using System.Collections.Generic;
using UnityEngine;

[RequireComponent(typeof(Collider))]
public class NoesisArea : MonoBehaviour
{
    public static List<NoesisArea> All { get; private set; } = new List<NoesisArea>();

    void OnEnable()
    {
        All.Add(this);
    }

    void OnDisable()
    {
        All.Remove(this);
    }

    void Start()
    {
        var collider = GetComponent<Collider>();
        var hits = Physics.OverlapBox(collider.bounds.center, collider.bounds.extents);
        foreach (var hit in hits)
        {
            var obj = hit.GetComponent<NoesisObject>();
            if (obj != null) obj.currentArea = gameObject.name;
        }
    }

    private void OnTriggerEnter(Collider other)
    {
        var no = other.GetComponent<NoesisObject>();
        if (no != null)
        {
            no.currentArea = gameObject.name;
        }
    }

    private void OnTriggerExit(Collider other)
    {
        var no = other.GetComponent<NoesisObject>();
        if (no != null)
        {
            no.currentArea = null;
        }
    }
}
