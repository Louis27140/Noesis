using System;
using System.Collections.Generic;
using System.ComponentModel;
using Unity.Collections;
using UnityEngine;
using UnityEngine.Events;

[Serializable]
public class NearbyObject
{
    public string id;
    public string name;
    public float distance;
    public string direction;
}

public enum ObjectType {
    Seating,     // chaise, sofa
    Table,       // bureau, table
    Storage,     // étagère
    Lighting,    // lampe, plafonnier
    Decorative,  // plante, mug, livres
    Structure,   // murs, sol, plafond
    Agent        // robots, entités mobiles
}

[Serializable]
public class NoesisObject : MonoBehaviour
{
    public static List<NoesisObject> All = new();

    public string id = Guid.NewGuid().ToString();
    public ObjectType type;
    public string displayName = "Object";
    public string currentArea;
    public float contextRadius = 5f;
    public bool isStatic = false;

    public bool isInteractable = false;

    [Tooltip("Direction locale du devant sémantique (ex: (0,0,1) = +Z local, (1,0,0) = +X local). Zéro = utilise transform.forward.")]
    public Vector3 localFacing = Vector3.zero;

    public Vector3 SemanticForward {
        get {
            Vector3 local = localFacing == Vector3.zero ? Vector3.forward : localFacing.normalized;
            return Vector3.ProjectOnPlane(transform.TransformDirection(local), Vector3.up).normalized;
        }
    }

    [HideInInspector] public List<NoesisInteractable> interactableComponents = new();

    [HideInInspector] public List<NearbyObject> nearby = new();
    [HideInInspector] public Vector3 lastPosition;

    void OnEnable()
    {
        All.Add(this);
        lastPosition = transform.position;
        
        var renderer = GetComponentInChildren<Renderer>();
        if (renderer != null)
            contextRadius = renderer.bounds.extents.magnitude * 2f;
    }

    void OnDisable() => All.Remove(this);

    void OnDrawGizmosSelected()
    {
        Vector3 origin = transform.position + Vector3.up * 0.05f;
        Vector3 fwd    = SemanticForward;
        bool overridden = localFacing != Vector3.zero;

        Gizmos.color = overridden ? new Color(0f, 0.9f, 1f) : new Color(1f, 1f, 1f, 0.35f);

        float len  = 0.7f;
        float head = 0.18f;
        Vector3 tip   = origin + fwd * len;
        Vector3 right = Vector3.Cross(Vector3.up, fwd).normalized;

        Gizmos.DrawRay(origin, fwd * len);
        Gizmos.DrawLine(tip, tip - head * fwd + head * 0.5f * right);
        Gizmos.DrawLine(tip, tip - head * fwd - head * 0.5f * right);
    }
}