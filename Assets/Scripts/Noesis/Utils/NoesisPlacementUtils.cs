using System.Collections.Generic;
using UnityEngine;
using UnityEngine.AI;

public static class NoesisPlacementUtils
{
    public static Vector3 PlaceOnSurface(Transform obj, Transform surface)
    {
        float surfaceTop = AggregateBounds(surface)?.max.y ?? surface.position.y;
        return new Vector3(surface.position.x, surfaceTop, surface.position.z);
    }

    static Bounds? RendererBounds(Transform t)
    {
        Bounds? result = null;
        foreach (var rend in t.GetComponentsInChildren<Renderer>())
            result = result.HasValue ? Encapsulate(result.Value, rend.bounds) : rend.bounds;
        return result;
    }

    // Trouve une position valide : sur le NavMesh (hors murs), sans collision, avec au moins une approche libre autour
    public static Vector3 ResolvePosition(Transform obj, Vector3 desiredPos) {
        Bounds? b = AggregateBounds(obj);
        Vector3 half = b.HasValue ? b.Value.extents : new Vector3(0.3f, 0.4f, 0.3f);
        float standRadius = Mathf.Max(half.x, half.z) + 0.6f;

        foreach (Vector3 candidate in Candidates(desiredPos)) {
            if (!NavMesh.SamplePosition(candidate, out NavMeshHit navHit, 0.8f, NavMesh.AllAreas))
                continue;
            Vector3 pos    = new Vector3(navHit.position.x, navHit.position.y, navHit.position.z);
            Vector3 center = new Vector3(navHit.position.x, navHit.position.y + half.y, navHit.position.z);
            if (FootprintOnNavMesh(pos, half) && IsClear(center, half * 0.9f, obj) && HasApproach(navHit.position, standRadius))
                return pos;
        }

        // Fallback : point NavMesh le plus proche sans vérification de collision
        if (NavMesh.SamplePosition(desiredPos, out NavMeshHit fallback, 2f, NavMesh.AllAreas))
            return new Vector3(fallback.position.x, fallback.position.y, fallback.position.z);

        return desiredPos;
    }

    // Vérifie qu'au moins une des 8 positions autour de l'objet est sur le NavMesh (agent peut s'y tenir)
    static bool HasApproach(Vector3 pos, float standRadius) {
        for (int i = 0; i < 8; i++) {
            float a = i * 45f * Mathf.Deg2Rad;
            Vector3 approach = new Vector3(pos.x + Mathf.Sin(a) * standRadius, pos.y, pos.z + Mathf.Cos(a) * standRadius);
            if (NavMesh.SamplePosition(approach, out _, 0.35f, NavMesh.AllAreas))
                return true;
        }
        return false;
    }

    static bool FootprintOnNavMesh(Vector3 pos, Vector3 half) {
        float[] xs = { -half.x, half.x };
        float[] zs = { -half.z, half.z };
        foreach (float dx in xs)
            foreach (float dz in zs)
                if (!NavMesh.SamplePosition(new Vector3(pos.x + dx, pos.y, pos.z + dz), out _, 0.3f, NavMesh.AllAreas))
                    return false;
        return true;
    }

    static bool IsClear(Vector3 center, Vector3 half, Transform ignore) {
        foreach (var c in Physics.OverlapBox(center, half, Quaternion.identity, ~0, QueryTriggerInteraction.Ignore))
            if (!c.transform.IsChildOf(ignore) && c.GetComponentInParent<NoesisAgent>() == null)
                return false;
        return true;
    }

    static List<Vector3> Candidates(Vector3 center) {
        var list = new List<Vector3> { center };
        float[] rs = { 0.4f, 0.8f, 1.2f };
        int[] degs = { 0, 45, 90, 135, 180, 225, 270, 315 };
        foreach (float r in rs)
            foreach (int d in degs)
                list.Add(center + new Vector3(Mathf.Sin(d * Mathf.Deg2Rad) * r, 0, Mathf.Cos(d * Mathf.Deg2Rad) * r));
        return list;
    }

    static Bounds? AggregateBounds(Transform t)
    {
        // Exclude triggers — they extend beyond physical bounds and corrupt placement math
        Bounds? result = null;
        foreach (var col in t.GetComponentsInChildren<Collider>())
        {
            if (col.isTrigger) continue;
            result = result.HasValue ? Encapsulate(result.Value, col.bounds) : col.bounds;
        }
        if (result.HasValue) return result;

        foreach (var rend in t.GetComponentsInChildren<Renderer>())
        {
            result = result.HasValue ? Encapsulate(result.Value, rend.bounds) : rend.bounds;
        }
        return result;
    }

    static Bounds Encapsulate(Bounds b, Bounds other) { b.Encapsulate(other); return b; }
}
